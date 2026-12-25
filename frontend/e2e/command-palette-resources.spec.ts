import { expect, test, type Locator, type Page } from "@playwright/test";

import {
  createDataTable,
  deleteCredential,
  deleteDataTable,
  expectOk,
  prepareAuthenticatedPage,
} from "./support";

test.beforeEach(async ({ page }) => {
  await prepareAuthenticatedPage(page);
});

/** Opens Ctrl+K, types the query and returns the row whose name is `name`. */
async function findInPalette(page: Page, query: string, name: string): Promise<Locator> {
  await expect(page.getByRole("button", { name: /release tour/ })).toBeVisible();
  const search = page.getByRole("textbox", { name: "Command palette search" });
  // A palette that is still fading out holds the focus and would swallow the shortcut.
  await expect(search).toHaveCount(0);
  await page.keyboard.press("Control+k");
  await search.fill(query);
  const row = page.getByRole("option").filter({ has: page.getByText(name, { exact: true }) });
  await expect(row).toBeVisible();
  return row;
}

async function createCredential(page: Page, name: string): Promise<string> {
  const response = await page.request.post("/api/credentials", {
    data: { name, type: "bearer", config: { bearer_token: "e2e-palette-token" } },
  });
  await expectOk(response);
  return ((await response.json()) as { id: string }).id;
}

test("opens data tables by name, also from one straight to another", async ({ page, context }) => {
  const stamp = Date.now();
  const columns = [{ name: "title", type: "string", order: 0 }];
  const first = await createDataTable(page, `Converter ${stamp}`, columns);
  const second = await createDataTable(page, `Customers ${stamp}`, columns);

  try {
    await page.goto("/evals");
    await (await findInPalette(page, `converter ${stamp} table`, first.name)).click();
    await expect(page.getByRole("heading", { name: first.name, exact: true })).toBeVisible();
    await expect(page).toHaveURL(new RegExp(`tab=datatable(/|%2F)${first.id}`));

    await page.getByRole("button", { name: "Add Row" }).click();
    await findInPalette(page, `customers ${stamp}`, second.name);
    await page.keyboard.press("Enter");
    await expect(page.getByRole("heading", { name: second.name, exact: true })).toBeVisible();
    // The row that was being added belongs to the first table.
    await expect(page.getByRole("button", { name: "Add Row" })).toBeVisible();

    const row = await findInPalette(page, `converter ${stamp}`, first.name);
    const [newTab] = await Promise.all([
      context.waitForEvent("page"),
      row.click({ modifiers: ["ControlOrMeta"] }),
    ]);
    await expect(newTab.getByRole("heading", { name: first.name, exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: second.name, exact: true })).toBeVisible();
    await newTab.close();
  } finally {
    await deleteDataTable(page, first.id);
    await deleteDataTable(page, second.id);
  }
});

test("opens the picked dashboard and not the one used last", async ({ page }) => {
  const stamp = Date.now();
  const ids: string[] = [];
  for (const name of [`Sales ${stamp}`, `Support ${stamp}`]) {
    const response = await page.request.post("/api/dashboards", { data: { name } });
    await expectOk(response);
    ids.push(((await response.json()) as { id: string }).id);
  }
  const [salesId, supportId] = ids;
  const selector = page.getByRole("combobox", { name: "Select dashboard" });

  try {
    await page.goto(`/?tab=dashboard&dashboard=${supportId}`);
    await expect(selector).toHaveValue(`Support ${stamp}`);

    await page.goto("/");
    await (await findInPalette(page, `sales ${stamp}`, `Sales ${stamp}`)).click();
    await expect(page).toHaveURL(new RegExp(`dashboard=${salesId}`));
    await expect(selector).toHaveValue(`Sales ${stamp}`);

    await (await findInPalette(page, `support ${stamp} dashboard`, `Support ${stamp}`)).click();
    await expect(page).toHaveURL(new RegExp(`dashboard=${supportId}`));
    await expect(selector).toHaveValue(`Support ${stamp}`);
  } finally {
    for (const id of ids) {
      await expectOk(await page.request.delete(`/api/dashboards/${id}`));
    }
  }
});

test("opens a credential's form, and again after it was closed", async ({ page }) => {
  const name = `e2e-palette-${Date.now()}`;
  const credentialId = await createCredential(page, name);

  try {
    await page.goto("/");
    for (let round = 0; round < 2; round += 1) {
      await (await findInPalette(page, name, name)).click();
      await expect(page.getByLabel("Name")).toHaveValue(name);
      // The id leaves the address, so a reload or Back does not open the form again.
      await expect(page).toHaveURL(/\?tab=credentials$/);
      await page.getByRole("button", { name: "Cancel", exact: true }).click();
      await expect(page.getByLabel("Name")).toBeHidden();
    }
  } finally {
    await deleteCredential(page, credentialId);
  }
});

test("points at a shared credential, which has no form to open", async ({ page }) => {
  const id = "33333333-3333-4333-8333-333333333333";
  await page.route("**/api/credentials", (route) =>
    route.fulfill({
      json: [
        {
          id,
          name: "Team mailbox",
          type: "openai",
          masked_value: "sk-...",
          header_key: null,
          created_at: new Date().toISOString(),
          is_shared: true,
          shared_by: "owner@heym.example.com",
        },
      ],
    }),
  );

  await page.goto("/");
  await (await findInPalette(page, "openai credential", "Team mailbox")).click();
  const card = page.getByTestId(`credential-card-${id}`);
  await expect(card).toBeInViewport();
  await expect(card).toHaveClass(/outline-primary/);
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("still opens the tab first when its name is typed", async ({ page }) => {
  const name = `Credentials backup ${Date.now()}`;
  const credentialId = await createCredential(page, name);

  try {
    await page.goto("/docs/getting-started/introduction");
    await findInPalette(page, "credentials", name);
    await expect(page.getByRole("option").first()).toContainText("Go to tab");
  } finally {
    await deleteCredential(page, credentialId);
  }
});
