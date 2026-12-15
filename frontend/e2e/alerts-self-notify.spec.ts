import { expect, test, type Locator, type Page } from "@playwright/test";

import {
  createWorkflow,
  deleteWorkflow,
  expectOk,
  prepareAuthenticatedPage,
  selectSearchableOption,
} from "./support";

interface CreatedAlert {
  id: string;
  name: string;
}

async function createAlert(
  page: Page,
  payload: {
    name: string;
    workflowId: string;
    notifyWorkflowId: string;
  },
): Promise<CreatedAlert> {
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
  return (await response.json()) as CreatedAlert;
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

test("clears notify workflow and blocks Next when Scope is switched to it", async ({ page }) => {
  const suffix = Date.now();
  const watchedWorkflow = await createWorkflow(page, `Invoice Sync ${suffix}`);
  const notifyWorkflow = await createWorkflow(page, `Slack Notifier ${suffix}`);
  const alert = await createAlert(page, {
    name: `Invoice Sync Error Alert ${suffix}`,
    workflowId: watchedWorkflow.id,
    notifyWorkflowId: notifyWorkflow.id,
  });

  try {
    await page.goto("/?tab=alerts");
    await expect(
      page.getByRole("main").getByRole("heading", { name: "Alerts", exact: true, level: 1 }),
    ).toBeVisible({
      timeout: 20_000,
    });
    const card = alertCard(page, alert.name);
    await expect(card).toBeVisible();

    await card.getByRole("button", { name: "Edit alert" }).click();
    const dialog = page.getByRole("dialog", { name: /Edit alert/ });
    await expect(dialog).toBeVisible();

    // Edit opens on Review (step 4); walk back to Scope (step 1).
    await dialog.getByRole("button", { name: "Back", exact: true }).click();
    await dialog.getByRole("button", { name: "Back", exact: true }).click();
    await dialog.getByRole("button", { name: "Back", exact: true }).click();
    await expect(dialog.getByRole("heading", { name: "Edit alert — Scope" })).toBeVisible();

    await selectSearchableOption(
      page,
      dialog.locator("#alert-workflow").locator(".."),
      notifyWorkflow.name,
    );

    // Advance through Condition (step 2) to Response (step 3).
    await dialog.getByRole("button", { name: "Next", exact: true }).click();
    await dialog.getByRole("button", { name: "Next", exact: true }).click();
    await expect(dialog.getByRole("heading", { name: "Edit alert — Response" })).toBeVisible();

    const existingModeButton = dialog.getByRole("button", { name: /Pick an existing workflow/ });
    await expect(existingModeButton).toHaveClass(/border-primary/);

    const notifyCombobox = dialog.locator("#alert-notify-workflow");
    await expect(notifyCombobox).toHaveValue("");
    await expect(notifyCombobox).toHaveAttribute("placeholder", "Choose a workflow...");
    await expect(
      dialog.getByText("Choose a workflow to notify, or pick another option above."),
    ).toBeVisible();
    await expect(dialog.getByRole("button", { name: "Next", exact: true })).toBeDisabled();

    // Picking a different workflow re-enables Next and hides the inline hint.
    await selectSearchableOption(page, notifyCombobox.locator(".."), watchedWorkflow.name);
    await expect(
      dialog.getByText("Choose a workflow to notify, or pick another option above."),
    ).toBeHidden();
    await expect(dialog.getByRole("button", { name: "Next", exact: true })).toBeEnabled();
  } finally {
    await deleteAlert(page, alert.id);
    await deleteWorkflow(page, watchedWorkflow.id);
    await deleteWorkflow(page, notifyWorkflow.id);
  }
});

test("keeps Pause/Resume working and disables Save when editing a self-notifying alert", async ({
  page,
}) => {
  const suffix = Date.now();
  const workflow = await createWorkflow(page, `Self Alert Workflow ${suffix}`);
  const alert = await createAlert(page, {
    name: `Self Notifying Alert ${suffix}`,
    workflowId: workflow.id,
    notifyWorkflowId: workflow.id,
  });

  try {
    await page.goto("/?tab=alerts");
    await expect(
      page.getByRole("main").getByRole("heading", { name: "Alerts", exact: true, level: 1 }),
    ).toBeVisible({
      timeout: 20_000,
    });
    const card = alertCard(page, alert.name);
    await expect(card).toBeVisible();
    await expect(card.getByText("OK", { exact: true })).toBeVisible();

    await card.getByRole("button", { name: "Pause" }).click();
    await expect(card.getByText("Paused", { exact: true })).toBeVisible();

    await card.getByRole("button", { name: "Resume" }).click();
    await expect(card.getByText("OK", { exact: true })).toBeVisible();

    await card.getByRole("button", { name: "Edit alert" }).click();
    const dialog = page.getByRole("dialog", { name: /Edit alert/ });
    await expect(dialog.getByRole("heading", { name: "Edit alert — Review" })).toBeVisible();
    await expect(
      dialog.getByText("Choose a notification workflow on Response, or pick another option."),
    ).toBeVisible();
    await expect(dialog.getByRole("button", { name: "Save changes", exact: true })).toBeDisabled();

    await dialog.getByRole("button", { name: "Back", exact: true }).click();
    await expect(dialog.getByRole("heading", { name: "Edit alert — Response" })).toBeVisible();
    await expect(dialog.getByRole("button", { name: /Pick an existing workflow/ })).toHaveClass(
      /border-primary/,
    );
    await expect(dialog.locator("#alert-notify-workflow")).toHaveValue("");
    await expect(dialog.getByRole("button", { name: "Next", exact: true })).toBeDisabled();
  } finally {
    await deleteAlert(page, alert.id);
    await deleteWorkflow(page, workflow.id);
  }
});
