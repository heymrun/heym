import { expect, test } from "@playwright/test";

import {
  createWorkflow,
  deleteWorkflow,
  prepareAuthenticatedPage,
} from "./support";

test.beforeEach(async ({ page }) => {
  await prepareAuthenticatedPage(page);
});

test("Integer node inputs reject decimal values and preserve valid integers in Agent, DataTable, and Grist editors", async ({
  page,
}) => {
  const workflow = await createWorkflow(
    page,
    `Whole Number Inputs Test ${Date.now()}`,
    [
      {
        id: "agent-node",
        type: "agent",
        position: { x: 100, y: 150 },
        data: {
          label: "Agent Node",
          model: "gpt-4o",
        },
      },
      {
        id: "datatable-node",
        type: "dataTable",
        position: { x: 300, y: 150 },
        data: {
          label: "DataTable Node",
          dataTableOperation: "getAll",
        },
      },
      {
        id: "grist-node",
        type: "grist",
        position: { x: 500, y: 150 },
        data: {
          label: "Grist Node",
          gristOperation: "getRecords",
        },
      },
    ],
  );

  try {
    await page.goto(`/workflows/${workflow.id}`);
    await expect(page.locator(".vue-flow__node")).toHaveCount(3);
    await page.getByRole("button", { name: "Properties", exact: true }).click();
    const panel = page.locator(".properties-panel");

    // 1. Agent Node: Max Tool Iterations rejects 2.9, Backspace then 5, and saves 5
    await page.locator('.vue-flow__node[data-id="agent-node"]').click();
    const agentIterations = page.locator("#agent-max-tool-iterations");
    await expect(agentIterations).toBeVisible();
    await expect(agentIterations).toHaveValue("30");

    await agentIterations.click();
    await agentIterations.selectText();
    await agentIterations.pressSequentially("2.9");
    await expect(
      panel.locator("text=Max tool iterations must be a whole number of 1 or more"),
    ).toBeVisible();

    // Type Backspace then 5: decimal 2.5 remains invalid and is rejected
    await agentIterations.press("Backspace");
    await agentIterations.pressSequentially("5");
    await expect(
      panel.locator("text=Max tool iterations must be a whole number of 1 or more"),
    ).toBeVisible();

    // Blur restores the last valid value (30)
    await agentIterations.blur();
    await expect(agentIterations).toHaveValue("30");
    await expect(
      panel.locator("text=Max tool iterations must be a whole number of 1 or more"),
    ).toHaveCount(0);

    // Clear and type valid 5 key-by-key
    await agentIterations.fill("");
    await agentIterations.pressSequentially("5");
    await expect(agentIterations).toHaveValue("5");
    await expect(
      panel.locator("text=Max tool iterations must be a whole number of 1 or more"),
    ).toHaveCount(0);

    // 2. Grist Node: Limit rejects 2.9, restores empty on blur
    await page.locator('.vue-flow__node[data-id="grist-node"]').click();
    const gristLimit = page.locator("#grist-limit");
    await expect(gristLimit).toBeVisible();
    await expect(gristLimit).toHaveValue("");

    await gristLimit.click();
    await gristLimit.pressSequentially("2.9");
    await expect(
      panel.locator("text=Limit must be empty or a whole number of 1 or more"),
    ).toBeVisible();

    await gristLimit.blur();
    await expect(gristLimit).toHaveValue("");
    await expect(
      panel.locator("text=Limit must be empty or a whole number of 1 or more"),
    ).toHaveCount(0);

    // 3. DataTable Node: Limit rejects 2.9, accepts empty and 0
    await page.locator('.vue-flow__node[data-id="datatable-node"]').click();
    const dtLimit = page.locator("#datatable-limit");
    await expect(dtLimit).toBeVisible();
    await expect(dtLimit).toHaveValue("");

    await dtLimit.click();
    await dtLimit.pressSequentially("2.9");
    await expect(
      panel.locator("text=Limit must be empty or a whole number of 0 or more"),
    ).toBeVisible();

    await dtLimit.blur();
    await expect(dtLimit).toHaveValue("");
    await expect(
      panel.locator("text=Limit must be empty or a whole number of 0 or more"),
    ).toHaveCount(0);

    // Test empty input stays valid
    await dtLimit.click();
    await dtLimit.fill("");
    await expect(dtLimit).toHaveValue("");
    await expect(
      panel.locator("text=Limit must be empty or a whole number of 0 or more"),
    ).toHaveCount(0);

    // Test 0 input is valid
    await dtLimit.pressSequentially("0");
    await expect(dtLimit).toHaveValue("0");
    await expect(
      panel.locator("text=Limit must be empty or a whole number of 0 or more"),
    ).toHaveCount(0);

    // Save workflow
    const saved = page.waitForResponse(
      (response) =>
        response.request().method() === "PUT" &&
        new URL(response.url()).pathname === `/api/workflows/${workflow.id}`,
    );
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await saved;

    // Verify stored data in database via API
    const stored = await page.request.get(`/api/workflows/${workflow.id}`);
    expect(stored.ok()).toBeTruthy();
    const body = (await stored.json()) as {
      nodes: { id: string; data: Record<string, unknown> }[];
    };

    const agent = body.nodes.find((n) => n.id === "agent-node");
    expect(agent?.data.maxToolIterations).toBe(5);

    const grist = body.nodes.find((n) => n.id === "grist-node");
    expect(grist?.data.gristLimit === "" || grist?.data.gristLimit === undefined).toBeTruthy();

    const dt = body.nodes.find((n) => n.id === "datatable-node");
    expect(dt?.data.dataTableLimit).toBe(0);
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});
