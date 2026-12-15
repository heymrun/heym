import { expect, test, type Locator, type Page } from "@playwright/test";

import {
  createWorkflow,
  deleteWorkflow,
  expectOk,
  prepareAuthenticatedPage,
} from "./support";

interface AlertResponse {
  id: string;
  name: string;
  enabled: boolean;
  workflow_id: string | null;
  notify_workflow_id: string | null;
}

interface ShareResponse {
  user_id: string;
}

async function createAlert(
  page: Page,
  payload: {
    name: string;
    workflowId: string;
    notifyWorkflowId: string | null;
  },
): Promise<AlertResponse> {
  const response = await page.request.post("/api/alerts", {
    data: {
      name: payload.name,
      description: "Created by Playwright",
      alert_type: "error_threshold",
      scope: "workflow",
      workflow_id: payload.workflowId,
      config: { threshold_count: 1, window_minutes: 60 },
      notify_workflow_id: payload.notifyWorkflowId,
      renotify_mode: "on_recovery",
      cooldown_minutes: null,
    },
  });
  await expectOk(response);
  return (await response.json()) as AlertResponse;
}

async function deleteAlert(page: Page, alertId: string): Promise<void> {
  const response = await page.request.delete(`/api/alerts/${alertId}`);
  expect([204, 404]).toContain(response.status());
}

function alertCard(page: Page, alertName: string): Locator {
  return page
    .getByRole("heading", { name: alertName, exact: true })
    .locator("xpath=ancestor::div[contains(@class, 'rounded-xl')][1]");
}

test.beforeEach(async ({ page }) => {
  await prepareAuthenticatedPage(page);
});

test("allows renaming an alert after access to its shared notify workflow is removed", async ({
  page,
  browser,
  baseURL,
}) => {
  const suffix = Date.now();
  const sharedNotifyWorkflow = await createWorkflow(page, `Shared Notify ${suffix}`);
  const userBEmail = `alert-owner-${suffix}@example.com`;
  const userBContext = await browser.newContext({
    baseURL,
    storageState: { cookies: [], origins: [] },
  });

  let alertId: string | null = null;
  let userBWatchedId: string | null = null;
  let userBPage: Page | null = null;

  try {
    const ownerPage = await userBContext.newPage();
    userBPage = ownerPage;
    await prepareAuthenticatedPage(ownerPage);
    await expectOk(
      await ownerPage.request.post("/api/auth/register", {
        data: { email: userBEmail, password: "Password123!", name: "Alert Owner" },
      }),
    );
    // /api/auth/register responds before FastAPI's get_db teardown commits the new user row.
    await expect
      .poll(async () => (await ownerPage.request.get("/api/auth/me")).status())
      .toBe(200);

    const userBWatched = await createWorkflow(ownerPage, `User B Watched ${suffix}`);
    userBWatchedId = userBWatched.id;

    const shareResponse = await page.request.post(
      `/api/workflows/${sharedNotifyWorkflow.id}/shares`,
      { data: { email: userBEmail, permission: "read" } },
    );
    await expectOk(shareResponse);
    const share = (await shareResponse.json()) as ShareResponse;

    const alert = await createAlert(ownerPage, {
      name: `Revoked Notify Alert ${suffix}`,
      workflowId: userBWatched.id,
      notifyWorkflowId: sharedNotifyWorkflow.id,
    });
    alertId = alert.id;

    const unshareResponse = await page.request.delete(
      `/api/workflows/${sharedNotifyWorkflow.id}/shares/${share.user_id}`,
    );
    await expectOk(unshareResponse);

    await ownerPage.goto("/?tab=alerts");
    await expect(
      ownerPage.getByRole("main").getByRole("heading", { name: "Alerts", exact: true, level: 1 }),
    ).toBeVisible({ timeout: 20_000 });

    const originalCard = alertCard(ownerPage, alert.name);
    await expect(originalCard).toBeVisible();

    await originalCard.getByRole("button", { name: "Edit alert" }).click();
    const dialog = ownerPage.getByRole("dialog", { name: /Edit alert/ });
    await expect(dialog.getByRole("heading", { name: "Edit alert — Review" })).toBeVisible();

    const renamed = `Renamed Notify Alert ${suffix}`;
    await dialog.locator("#alert-name").fill(renamed);
    await dialog.getByRole("button", { name: "Save changes", exact: true }).click();

    await expect(dialog).toBeHidden();
    await expect(alertCard(ownerPage, renamed)).toBeVisible();

    const updatedResponse = await ownerPage.request.get(`/api/alerts/${alert.id}`);
    await expectOk(updatedResponse);
    const updated = (await updatedResponse.json()) as AlertResponse;
    expect(updated.name).toBe(renamed);
    expect(updated.notify_workflow_id).toBe(sharedNotifyWorkflow.id);
  } finally {
    if (userBPage && alertId) await deleteAlert(userBPage, alertId);
    if (userBPage && userBWatchedId) await deleteWorkflow(userBPage, userBWatchedId);
    await userBContext.close();
    await deleteWorkflow(page, sharedNotifyWorkflow.id);
  }
});

test("shows the API error detail when saving an alert fails", async ({ page }) => {
  const suffix = Date.now();
  const watchedWorkflow = await createWorkflow(page, `Save Error Workflow ${suffix}`);
  const alert = await createAlert(page, {
    name: `Save Error Alert ${suffix}`,
    workflowId: watchedWorkflow.id,
    notifyWorkflowId: null,
  });

  try {
    await page.goto("/?tab=alerts");
    await expect(
      page.getByRole("main").getByRole("heading", { name: "Alerts", exact: true, level: 1 }),
    ).toBeVisible({ timeout: 20_000 });

    await page.route(`**/api/alerts/${alert.id}`, async (route) => {
      if (route.request().method() === "PATCH") {
        await route.fulfill({
          status: 404,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Workflow not found" }),
        });
        return;
      }
      await route.continue();
    });

    await alertCard(page, alert.name).getByRole("button", { name: "Edit alert" }).click();
    const dialog = page.getByRole("dialog", { name: /Edit alert/ });
    await expect(dialog.getByRole("heading", { name: "Edit alert — Review" })).toBeVisible();

    await dialog.locator("#alert-name").fill(`Should Fail ${suffix}`);
    await dialog.getByRole("button", { name: "Save changes", exact: true }).click();

    await expect(dialog.getByText("Workflow not found", { exact: true })).toBeVisible();
    await expect(dialog.getByText(/Request failed with status code/)).toHaveCount(0);
  } finally {
    await deleteAlert(page, alert.id);
    await deleteWorkflow(page, watchedWorkflow.id);
  }
});
