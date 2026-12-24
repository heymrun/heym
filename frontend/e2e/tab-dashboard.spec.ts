import { expect, test } from "@playwright/test";

import { heymClientHeaders } from "../src/constants/httpIdentity";
import { E2E_ADMIN } from "./auth-fixtures";
import {
  clearDashboardWidgets,
  createDashboardWidget,
  createWorkflow,
  deleteDashboardWidget,
  deleteWorkflow,
  expectOk,
  prepareAuthenticatedPage,
  waitForHistoryEntry,
} from "./support";

// These tests share one account's dashboard and assert on its global empty
// state, so they must not run concurrently with each other under --fully-parallel.
test.describe.configure({ mode: "serial" });

test.beforeEach(async ({ page }) => {
  await prepareAuthenticatedPage(page);
});

test("creates a widget via the Add widget dialog and opens the editor", async ({ page }) => {
  await clearDashboardWidgets(page);

  await page.goto("/?tab=dashboard");
  await expect(page.getByText("No widgets yet.")).toBeVisible();

  // Open the Add widget dialog from the header action (the empty state also
  // exposes an "Add widget" button, so scope to the header).
  await page.getByTestId("dashboard-header").getByRole("button", { name: "Add widget" }).click();
  await expect(page.getByRole("heading", { name: "Add widget" })).toBeVisible();

  // Submitting creates the widget (+ backing workflow) and opens the editor.
  const widgetResponsePromise = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      /^\/api\/dashboards\/[0-9a-f-]+\/widgets$/.test(new URL(response.url()).pathname),
  );
  await page.getByRole("button", { name: "Create & edit" }).click();
  const widget = (await (await widgetResponsePromise).json()) as {
    id: string;
    workflow_id: string;
  };

  try {
    await expect(page).toHaveURL(/\/workflows\/[0-9a-f-]+$/);
  } finally {
    await deleteDashboardWidget(page, widget.id);
    await deleteWorkflow(page, widget.workflow_id);
  }
});

test("renders a seeded widget, toggles edit mode, and refreshes", async ({ page }) => {
  await clearDashboardWidgets(page);
  const widgetTitle = `E2E Widget ${Date.now()}`;
  const widget = await createDashboardWidget(page, widgetTitle);

  try {
    await page.goto("/?tab=dashboard");

    // The seeded widget renders with its title on the grid.
    await expect(page.getByText(widgetTitle)).toBeVisible();

    // Edit mode toggles the action's accessible name and visible label.
    const editButton = page.getByRole("button", { name: "Edit dashboard" });
    await expect(editButton).toBeVisible();
    await editButton.click();
    await expect(page.getByRole("button", { name: "Finish editing dashboard" })).toBeVisible();

    // The refresh action is always available.
    await page.getByRole("button", { name: "Finish editing dashboard" }).click();
    await expect(page.getByRole("button", { name: "Refresh dashboard" })).toBeVisible();
  } finally {
    await deleteDashboardWidget(page, widget.id);
    await deleteWorkflow(page, widget.workflow_id);
  }
});

test("keeps the dashboard header within a mobile viewport", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/?tab=dashboard");

  const header = page.getByTestId("dashboard-header");
  await expect(header.getByTestId("dashboard-select")).toBeVisible();
  await expect(header.getByRole("button", { name: "Refresh dashboard" })).toBeVisible();
  await expect(header.getByRole("button", { name: "Add widget" })).toBeVisible();

  const hasHorizontalOverflow = await header.evaluate(
    (element) => element.scrollWidth > element.clientWidth,
  );
  expect(hasHorizontalOverflow).toBe(false);
});

test("narrows a HITL widget to one workflow's reviews from Settings", async ({ page }) => {
  await clearDashboardWidgets(page);
  const stamp = Date.now();
  const reviewAgent = (label: string): Record<string, unknown> => ({
    id: `agent-${stamp}`,
    type: "agent",
    position: { x: 0, y: 0 },
    data: { label, hitlEnabled: true },
  });
  const invoices = await createWorkflow(page, `E2E Invoices ${stamp}`, [reviewAgent("Approver")]);
  const hiring = await createWorkflow(page, `E2E Hiring ${stamp}`, [reviewAgent("Screener")]);
  const widget = await createDashboardWidget(page, `E2E Reviews ${stamp}`, "hitl");
  // A waiting review keeps its workflow from being deleted, so cleanup cancels these runs first.
  const waitingRuns: { workflowId: string; executionId: string }[] = [];

  try {
    for (const [workflow, draft] of [
      [invoices, "Pay invoice 42"],
      [hiring, "Invite candidate 7"],
    ] as const) {
      const seeded = await page.request.post(`/api/workflows/${workflow.id}/pending-review`, {
        data: { summary: draft, draft_text: draft },
      });
      await expectOk(seeded);
      const { execution_history_id: executionId } = (await seeded.json()) as {
        execution_history_id: string;
      };
      waitingRuns.push({ workflowId: workflow.id, executionId });
    }

    await page.goto("/?tab=dashboard");
    await expect(page.getByText(`E2E Reviews ${stamp}`)).toBeVisible();

    await page.getByRole("button", { name: "Settings", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Widget settings" })).toBeVisible();
    await page
      .getByTestId("hitl-filter-workflow")
      .locator("select")
      .selectOption({ label: invoices.name });
    // The workflow has one review step, so it is picked with it.
    await expect(page.getByTestId("hitl-filter-step").locator("select")).toHaveValue(
      `agent-${stamp}`,
    );
    const openWorkflow = page.getByRole("link", { name: "Open workflow in a new tab" });
    await expect(openWorkflow).toHaveAttribute("href", `/workflows/${invoices.id}`);
    await expect(openWorkflow).toHaveAttribute("target", "_blank");

    const saved = page.waitForResponse(
      (response) =>
        response.request().method() === "PATCH" &&
        new URL(response.url()).pathname === `/api/dashboards/widgets/${widget.id}`,
    );
    await page.getByRole("button", { name: "Save", exact: true }).click();
    expect((await saved).ok()).toBeTruthy();

    // The card names the review's workflow as "<name> · <step>"; the quick workflow list on
    // the page names both workflows too, so match the card's button only.
    const reviewOf = (name: string): RegExp => new RegExp(`^${name} ·`);
    await expect(page.getByText("1/1 pending")).toBeVisible();
    await expect(page.getByRole("button", { name: reviewOf(invoices.name) })).toBeVisible();
    await expect(page.getByRole("button", { name: reviewOf(hiring.name) })).toHaveCount(0);
  } finally {
    await deleteDashboardWidget(page, widget.id);
    for (const run of waitingRuns) {
      await page.request.post(
        `/api/workflows/${run.workflowId}/executions/${run.executionId}/cancel`,
      );
    }
    await deleteWorkflow(page, invoices.id);
    await deleteWorkflow(page, hiring.id);
  }
});

test("answers one of two steps' questions in a HITL widget and leaves the other to its person", async ({ page }) => {
  await clearDashboardWidgets(page);
  const stamp = Date.now();
  const asking = (data: Record<string, unknown>): Record<string, unknown>[] => [
    { id: "ask", type: "approval", position: { x: 0, y: 0 }, data: { label: "ask", ...data } },
  ];
  const supplier = await createWorkflow(page, `E2E Supplier ${stamp}`, asking({
    message: "Who delivers order 42?",
    approvalKind: "choice",
    approvalOptions: [{ label: "Northwind", value: "north" }, { label: "Contoso", value: "contoso" }],
  }));
  const refund = await createWorkflow(page, `E2E Refund ${stamp}`, asking({
    message: "Refund 640 EUR?",
    approvalDeciders: E2E_ADMIN.email,
  }));
  const widget = await createDashboardWidget(page, `E2E Questions ${stamp}`, "hitl");

  try {
    await expectOk(await page.request.patch(`/api/dashboards/widgets/${widget.id}`, {
      data: { hitl_sources: [{ workflow_id: supplier.id }, { workflow_id: refund.id }] },
    }));
    for (const workflow of [supplier, refund]) {
      await expectOk(await page.request.post(`/api/workflows/${workflow.id}/execute`, {
        data: {},
        headers: heymClientHeaders,
      }));
    }

    await page.goto("/?tab=dashboard");
    await expect(page.getByText("1/2 pending")).toBeVisible();
    await expect(page.getByText("Who delivers order 42?")).toBeVisible();
    await page.getByRole("button", { name: "Contoso" }).click();

    await expect(page.getByText("1/1 pending")).toBeVisible();
    await expect(page.getByText("Refund 640 EUR?")).toBeVisible();
    await expect(page.getByText("Instance Admin decides this.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Approve" })).toHaveCount(0);

    const runId = await waitForHistoryEntry(page, supplier.id);
    await expect.poll(async () => {
      const run = await page.request.get(`/api/workflows/${supplier.id}/history/${runId}`);
      return ((await run.json()) as { outputs: { ask?: { choice?: unknown } } }).outputs.ask?.choice;
    }).toEqual({ label: "Contoso", value: "contoso" });

    // Settings say that the widget has more sources than the form can show.
    await page.getByRole("button", { name: "Settings", exact: true }).click();
    await expect(page.getByTestId("hitl-filter-several")).toBeVisible();
    const waiting = await waitForHistoryEntry(page, refund.id);
    await expectOk(
      await page.request.post(`/api/workflows/${refund.id}/executions/${waiting}/cancel`),
    );
  } finally {
    await deleteDashboardWidget(page, widget.id);
    await deleteWorkflow(page, supplier.id);
    await deleteWorkflow(page, refund.id);
  }
});

test("offers Revert previous after an AI fine-tune and restores the widget", async ({ page }) => {
  await clearDashboardWidgets(page);
  const widgetTitle = `E2E Revert ${Date.now()}`;
  const widget = (await createDashboardWidget(page, widgetTitle)) as unknown as Record<
    string,
    unknown
  > & { id: string; workflow_id: string };
  const credentialId = "00000000-0000-4000-8000-0000000e2e01";
  const revertBodies: unknown[] = [];

  // The fine-tune itself is mocked: it needs a model. The snapshot it names is what the card
  // sends back to Heym's revert endpoint, which is mocked too so the test owns the answer.
  await page.route("**/api/credentials/llm", (route) =>
    route.fulfill({
      json: [
        {
          id: credentialId,
          name: "E2E model",
          type: "openai",
          masked_value: null,
          header_key: null,
          created_at: "2026-11-14T00:00:00Z",
        },
      ],
    }),
  );
  await page.route(`**/api/credentials/${credentialId}/models`, (route) =>
    route.fulfill({
      json: [{ id: "e2e-model", name: "e2e-model", is_reasoning: false, supports_batch: false }],
    }),
  );
  await page.route(`**/api/dashboards/widgets/${widget.id}/ai-refine`, (route) =>
    route.fulfill({
      json: {
        ...widget,
        chart_type: "line",
        updated_at: new Date().toISOString(),
        previous_version_number: 3,
      },
    }),
  );
  await page.route(`**/api/dashboards/widgets/${widget.id}/revert`, (route) => {
    revertBodies.push(route.request().postDataJSON());
    return route.fulfill({ json: { ...widget, updated_at: new Date().toISOString() } });
  });

  // Both actions refresh the chart. Its cache write must finish before teardown deletes the widget.
  const waitForChart = async (): Promise<void> => {
    const response = await page.waitForResponse(
      (res) => new URL(res.url()).pathname === `/api/dashboards/widgets/${widget.id}/data`,
    );
    expect(response.status()).toBe(200);
  };

  try {
    await Promise.all([waitForChart(), page.goto("/?tab=dashboard")]);
    await expect(page.getByText(widgetTitle)).toBeVisible();
    const revertButton = page.getByRole("button", { name: "Revert previous" });
    await expect(revertButton).toHaveCount(0);

    await page.getByRole("button", { name: "Fine-tune with AI" }).click();
    await expect(page.getByRole("heading", { name: "Fine-tune widget with AI" })).toBeVisible();
    await page.getByPlaceholder(/horizontal bar chart/).fill("Make it a line chart");
    const apply = page.getByRole("button", { name: "Apply" });
    await expect(apply).toBeEnabled();
    await Promise.all([waitForChart(), apply.click()]);

    await expect(revertButton).toBeVisible();
    await Promise.all([waitForChart(), revertButton.click()]);
    await expect(page.getByText(`Reverted ${widgetTitle}.`)).toBeVisible();
    expect(revertBodies).toEqual([{ version_number: 3 }]);
    await expect(revertButton).toHaveCount(0);
  } finally {
    await deleteDashboardWidget(page, widget.id);
    await deleteWorkflow(page, widget.workflow_id);
  }
});

test("AI widget dialog recovers from 422 errors and close-and-reopen", async ({ page }) => {
  await clearDashboardWidgets(page);
  const widgetTitle = `E2E AI Error Widget ${Date.now()}`;
  const widget = await createDashboardWidget(page, widgetTitle);
  const credentialId = "11111111-1111-1111-1111-111111111111";

  await page.route("**/api/credentials/llm", (route) =>
    route.fulfill({
      json: [
        {
          id: credentialId,
          name: "E2E OpenAI",
          type: "openai",
          owner_id: "00000000-0000-0000-0000-000000000001",
          owner_email: null,
          is_owner: true,
          shared_with_count: 0,
          public_fields: {},
          masked_value: null,
          header_key: null,
          created_at: "2026-11-14T00:00:00Z",
        },
      ],
    }),
  );
  await page.route(`**/api/credentials/${credentialId}/models`, (route) =>
    route.fulfill({
      json: [{ id: "e2e-model", name: "e2e-model", is_reasoning: false, supports_batch: false }],
    }),
  );

  let releaseInFlightGenerate!: () => void;
  let generateCallCount = 0;
  await page.route("**/api/dashboards/*/widgets/ai-generate", async (route) => {
    generateCallCount += 1;
    if (generateCallCount === 1) {
      await route.fulfill({
        status: 422,
        json: { detail: "Try again or pick another model" },
      });
      return;
    }
    await new Promise<void>((resolve) => {
      releaseInFlightGenerate = resolve;
    });
    await route.fulfill({
      status: 422,
      json: { detail: "Delayed failure from closed dialog" },
    });
  });

  await page.route(`**/api/dashboards/widgets/${widget.id}/ai-refine`, (route) =>
    route.fulfill({
      status: 422,
      json: { detail: "Try again or pick another model" },
    }),
  );

  try {
    await page.goto("/?tab=dashboard");
    await expect(page.getByText(widgetTitle)).toBeVisible();

    // 1. 422 on Fine-tune (Apply) leaves dialog open, button enabled, and error visible.
    await page.getByRole("button", { name: "Fine-tune with AI" }).click();
    await expect(page.getByRole("heading", { name: "Fine-tune widget with AI" })).toBeVisible();
    await page.getByPlaceholder(/horizontal bar chart/).fill("Make it a line chart");
    const applyButton = page.getByRole("button", { name: "Apply" });
    await expect(applyButton).toBeEnabled();
    await applyButton.click();

    await expect(page.getByText("Try again or pick another model")).toBeVisible();
    await expect(page.getByRole("heading", { name: "Fine-tune widget with AI" })).toBeVisible();
    await expect(applyButton).toBeEnabled();
    await page.getByRole("button", { name: "Cancel" }).click();

    // 2. 422 on Generate leaves dialog open, button enabled, and error visible.
    await page.getByRole("button", { name: "Generate widget with AI" }).click();
    await expect(page.getByRole("heading", { name: "Generate widget with AI" })).toBeVisible();
    await page.getByPlaceholder(/Workflow success rate/).fill("Show daily runs");
    const generateButton = page.getByRole("button", { name: "Generate", exact: true });
    await expect(generateButton).toBeEnabled();
    await generateButton.click();

    await expect(page.getByText("Try again or pick another model")).toBeVisible();
    await expect(page.getByRole("heading", { name: "Generate widget with AI" })).toBeVisible();
    await expect(generateButton).toBeEnabled();

    // 3. Closing during an in-flight request and reopening gives an enabled button right away.
    await generateButton.click();
    await expect(generateButton).toBeDisabled();
    await page.getByRole("button", { name: "Cancel" }).click();

    await page.getByRole("button", { name: "Generate widget with AI" }).click();
    await page.getByPlaceholder(/Workflow success rate/).fill("New prompt");
    await expect(page.getByRole("button", { name: "Generate", exact: true })).toBeEnabled();
    await expect(page.getByText("Delayed failure from closed dialog")).toHaveCount(0);

    releaseInFlightGenerate();
    await expect(page.getByText("Delayed failure from closed dialog")).toHaveCount(0);
  } finally {
    await deleteDashboardWidget(page, widget.id);
    await deleteWorkflow(page, widget.workflow_id);
  }
});

test("clears a widget description in Settings and syncs its hidden workflow", async ({ page }) => {
  await clearDashboardWidgets(page);
  const widgetTitle = `E2E Clear Desc ${Date.now()}`;
  const descriptionText = "Tracks daily gross revenue";
  const widget = await createDashboardWidget(page, widgetTitle);

  try {
    const seedResponse = await page.request.patch(`/api/dashboards/widgets/${widget.id}`, {
      data: { description: descriptionText },
    });
    await expectOk(seedResponse);

    await page.goto("/?tab=dashboard");
    await expect(page.getByText(widgetTitle)).toBeVisible();

    await page.getByRole("button", { name: "Settings", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Widget settings" })).toBeVisible();
    const descriptionInput = page.getByPlaceholder(
      "Shown on the canvas; not displayed on the dashboard grid.",
    );
    await expect(descriptionInput).toHaveValue(descriptionText);

    await descriptionInput.fill("");
    const patchPromise = page.waitForResponse(
      (response) =>
        response.request().method() === "PATCH" &&
        new URL(response.url()).pathname === `/api/dashboards/widgets/${widget.id}`,
    );
    await page.getByRole("button", { name: "Save", exact: true }).click();
    const patchResponse = await patchPromise;
    expect(patchResponse.ok()).toBeTruthy();
    expect(patchResponse.request().postDataJSON()).toMatchObject({
      title: widgetTitle,
      description: null,
    });
    await expect(page.getByRole("heading", { name: "Widget settings" })).toBeHidden();

    await page.reload();
    await expect(page.getByText(widgetTitle)).toBeVisible();
    await page.getByRole("button", { name: "Settings", exact: true }).click();
    await expect(descriptionInput).toHaveValue("");

    const workflowResponse = await page.request.get(`/api/workflows/${widget.workflow_id}`);
    await expectOk(workflowResponse);
    const backingWorkflow = (await workflowResponse.json()) as { description: string | null };
    expect(backingWorkflow.description).toBeNull();
  } finally {
    await deleteDashboardWidget(page, widget.id);
    await deleteWorkflow(page, widget.workflow_id);
  }
});
