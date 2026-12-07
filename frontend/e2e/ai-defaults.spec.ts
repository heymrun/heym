import { expect, test } from "@playwright/test";

import { prepareAuthenticatedPage } from "./support";

test.beforeEach(async ({ page }) => {
  await prepareAuthenticatedPage(page);
});

test("clears an existing AI default preference when saving No preference", async ({ page }) => {
  const createResp = await page.request.post("/api/credentials", {
    data: {
      name: "E2E AI Defaults OpenAI",
      type: "openai",
      config: { api_key: "sk-e2e-ai-defaults-test" },
    },
  });
  expect(createResp.ok()).toBe(true);
  const credential = (await createResp.json()) as { id: string };

  try {
    const setResp = await page.request.put("/api/auth/me", {
      data: {
        preferred_credential_id: credential.id,
        preferred_model: "gpt-4o",
      },
    });
    expect(setResp.ok()).toBe(true);

    await page.route(`**/api/credentials/${credential.id}/models`, async (route) => {
      await route.fulfill({
        json: [{ id: "gpt-4o", name: "GPT-4o" }],
      });
    });

    await page.goto("/");

    await page.getByTitle("Settings").click();
    await page.getByRole("button", { name: "AI Defaults" }).click();
    await expect(page.getByText("Preferred LLM credential")).toBeVisible();

    const credentialCombobox = page.locator(
      'input[placeholder="No preference"], input[placeholder="Search credentials…"]',
    );
    await expect(credentialCombobox).toHaveValue("E2E AI Defaults OpenAI");

    await credentialCombobox.click();
    await page.getByRole("option", { name: "No preference" }).click();
    await expect(credentialCombobox).toHaveValue("No preference");

    await page.getByRole("button", { name: "Save AI Defaults" }).click();
    await expect(page.getByText("Preferred LLM credential")).toBeHidden();

    const meResp = await page.request.get("/api/auth/me");
    expect(meResp.ok()).toBe(true);
    const me = (await meResp.json()) as {
      preferred_credential_id: string | null;
      preferred_model: string | null;
    };
    expect(me.preferred_credential_id).toBeNull();
    expect(me.preferred_model).toBeNull();

    await page.getByTitle("Settings").click();
    await page.getByRole("button", { name: "AI Defaults" }).click();
    await expect(
      page.locator('input[placeholder="No preference"], input[placeholder="Search credentials…"]'),
    ).toHaveValue("No preference");
  } finally {
    await page.request.put("/api/auth/me", {
      data: { preferred_credential_id: null, preferred_model: null },
    });
    await page.request.delete(`/api/credentials/${credential.id}`);
  }
});

test("starts at No preference and clears a stale preferred credential", async ({ page }) => {
  const createResp = await page.request.post("/api/credentials", {
    data: {
      name: "E2E Stale AI Defaults OpenAI",
      type: "openai",
      config: { api_key: "sk-e2e-stale-test" },
    },
  });
  expect(createResp.ok()).toBe(true);
  const credential = (await createResp.json()) as { id: string };

  try {
    const setResp = await page.request.put("/api/auth/me", {
      data: {
        preferred_credential_id: credential.id,
        preferred_model: "gpt-4o",
      },
    });
    expect(setResp.ok()).toBe(true);

    // Return an LLM credential list without the stored id to simulate a stale preference.
    await page.route("**/api/credentials/llm", async (route) => {
      await route.fulfill({ json: [] });
    });

    await page.goto("/");

    await page.getByTitle("Settings").click();
    await page.getByRole("button", { name: "AI Defaults" }).click();
    await expect(page.getByText("Preferred LLM credential")).toBeVisible();
    await expect(
      page.getByText("Your previously preferred credential is no longer available."),
    ).toBeVisible();
    await expect(
      page.locator('input[placeholder="No preference"], input[placeholder="Search credentials…"]'),
    ).toHaveValue("No preference");

    await page.getByRole("button", { name: "Save AI Defaults" }).click();
    await expect(page.getByText("Preferred LLM credential")).toBeHidden();

    const meResp = await page.request.get("/api/auth/me");
    expect(meResp.ok()).toBe(true);
    const me = (await meResp.json()) as {
      preferred_credential_id: string | null;
      preferred_model: string | null;
    };
    expect(me.preferred_credential_id).toBeNull();
    expect(me.preferred_model).toBeNull();
  } finally {
    await page.request.put("/api/auth/me", {
      data: { preferred_credential_id: null, preferred_model: null },
    });
    await page.request.delete(`/api/credentials/${credential.id}`);
  }
});
