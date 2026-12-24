import { expect, test, type Locator, type Page } from "@playwright/test";

import { mockVersionCheck, prepareAuthenticatedPage } from "./support";

const NEWCOMER_ID = "00000000-0000-4000-8000-00000000abcd";

function listedWorkflow(name: string, isOwner: boolean): Record<string, unknown> {
  return {
    id: "00000000-0000-4000-8000-00000000beef",
    name,
    description: null,
    folder_id: null,
    is_owner: isOwner,
    created_at: "2026-12-24T09:00:00Z",
    updated_at: "2026-12-24T09:00:00Z",
  };
}

/** Signs in as somebody whose workflow list is the returned array, which a test may change. */
async function becomeNewcomer(page: Page): Promise<Record<string, unknown>[]> {
  const workflows: Record<string, unknown>[] = [];
  await page.route("**/api/auth/me", async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...(await response.json()), id: NEWCOMER_ID } });
  });
  await page.route("**/api/workflows", async (route) => {
    if (route.request().method() === "GET") await route.fulfill({ json: workflows });
    else await route.fallback();
  });
  return workflows;
}

function tourOf(page: Page): Locator {
  return page.getByRole("dialog").filter({ has: page.getByRole("button", { name: "Skip" }) });
}

test("leads a newcomer step by step to the first workflow", async ({ page }) => {
  await prepareAuthenticatedPage(page);
  await becomeNewcomer(page);
  await page.goto("/");

  const tour = tourOf(page);
  const heading = tour.getByRole("heading", { level: 2 });
  await expect(heading).toHaveText("Welcome to Heym");
  await expect(tour.getByRole("button", { name: "Back" })).toBeHidden();

  const steps = await tour.getByRole("button", { name: /^Step \d+:/ }).all();
  for (const [index, step] of steps.entries()) {
    const title = (await step.getAttribute("aria-label"))!.replace(/^Step \d+: /, "");
    await expect(heading).toHaveText(title);
    await expect(tour.locator("svg.scene")).toHaveCount(1);
    if (index < steps.length - 1) await tour.getByRole("button", { name: "Next" }).click();
  }

  await tour.getByRole("button", { name: "Back" }).click();
  await expect(tour.getByRole("button", { name: "Next" })).toBeVisible();
  await tour.getByRole("button", { name: "Next" }).click();
  await tour.getByRole("button", { name: "Create your first workflow" }).click();
  await expect(tour).toBeHidden();
  await expect(page.getByRole("dialog", { name: "Create New Workflow" })).toBeVisible();
});

test("opens the templates from the last step", async ({ page }) => {
  await prepareAuthenticatedPage(page);
  await becomeNewcomer(page);
  await page.goto("/");

  const tour = tourOf(page);
  await tour.getByRole("button", { name: /^Step \d+:/ }).last().click();
  await tour.getByRole("button", { name: "Browse templates" }).click();
  await expect(tour).toBeHidden();
  await expect(page).toHaveURL(/tab=templates/);
});

test("comes back each time the home page opens", async ({ page }) => {
  await prepareAuthenticatedPage(page);
  await becomeNewcomer(page);
  await page.goto("/");

  const tour = tourOf(page);
  await tour.getByRole("button", { name: "Skip" }).click();
  await expect(tour).toBeHidden();

  await page.reload();
  await expect(tour).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(tour).toBeHidden();

  await page.locator('[data-tab-id="templates"]').click();
  await expect(page).toHaveURL(/tab=templates/);
  await page.locator('[data-tab-id="workflows"]').click();
  await expect(tour).toBeVisible();
});

test("stays away once somebody has created a workflow", async ({ page }) => {
  // The release tour opens by itself for everybody but newcomers, so it tells who counts as one.
  await prepareAuthenticatedPage(page, { allowReleaseTour: true });
  const workflows = await becomeNewcomer(page);
  const tour = tourOf(page);
  const releaseTour = page.getByRole("dialog", { name: /New in Heym/ });

  workflows.push(listedWorkflow("Shared with me", false));
  await page.goto("/");
  await expect(tour).toBeVisible();

  workflows.push(listedWorkflow("My first workflow", true));
  await page.reload();
  await expect(releaseTour).toBeVisible();
  await expect(tour).toHaveCount(0);

  // Deleting it does not make a newcomer again.
  workflows.length = 0;
  await page.reload();
  await expect(releaseTour).toBeVisible();
  await expect(tour).toHaveCount(0);
});

test("is the only introduction on the home page of a newcomer", async ({ page }) => {
  // Neither the intro video nor the release tour has been seen here.
  await mockVersionCheck(page);
  await becomeNewcomer(page);
  await page.goto("/");

  const tour = tourOf(page);
  await expect(tour).toBeVisible();
  await tour.getByRole("button", { name: "Skip" }).click();
  // The release tour opens by itself after 900 ms where it may.
  await page.waitForTimeout(1_200);
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("can be used with the keyboard alone", async ({ page }) => {
  await prepareAuthenticatedPage(page);
  await becomeNewcomer(page);
  await page.goto("/");

  const tour = tourOf(page);
  const heading = tour.getByRole("heading", { level: 2 });
  await expect(heading).toHaveText("Welcome to Heym");
  await page.keyboard.press("ArrowRight");
  await expect(heading).toHaveText("Build on a canvas");
  await page.keyboard.press("ArrowLeft");
  await expect(heading).toHaveText("Welcome to Heym");

  // The shortcuts of the page behind stay off, and Tab stays inside the tour.
  await page.keyboard.press("ControlOrMeta+k");
  await page.keyboard.press("Shift+Tab");
  await expect(tour.getByRole("button", { name: "Next" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(heading).toHaveText("Build on a canvas");
  await expect(page.getByRole("dialog")).toHaveCount(1);
});
