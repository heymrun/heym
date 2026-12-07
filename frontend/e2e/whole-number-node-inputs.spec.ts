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
          gristLimit: 0,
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

    // 2. Grist Node: Saved 0 limit opens as empty "" without error, rejects 2.9, restores empty on blur
    await page.locator('.vue-flow__node[data-id="grist-node"]').click();
    const gristLimit = page.locator("#grist-limit");
    await expect(gristLimit).toBeVisible();
    await expect(gristLimit).toHaveValue("");
    await expect(
      panel.locator("text=Limit must be empty or a whole number of 1 or more"),
    ).toHaveCount(0);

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
    expect(grist?.data.gristLimit).toBe(0);

    const dt = body.nodes.find((n) => n.id === "datatable-node");
    expect(dt?.data.dataTableLimit).toBe(0);
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});

test("Typing into Max Tool Iterations enables Save immediately and single-click saves without manual blur", async ({
  page,
}) => {
  const workflow = await createWorkflow(
    page,
    `Single Click Save Test ${Date.now()}`,
    [
      {
        id: "agent-node",
        type: "agent",
        position: { x: 100, y: 150 },
        data: {
          label: "Agent Node",
          maxToolIterations: 30,
        },
      },
    ],
  );

  try {
    await page.goto(`/workflows/${workflow.id}`);
    await page.getByRole("button", { name: "Properties", exact: true }).click();
    await page.locator('.vue-flow__node[data-id="agent-node"]').click();

    const agentIterations = page.locator("#agent-max-tool-iterations");
    await expect(agentIterations).toBeVisible();
    await expect(agentIterations).toHaveValue("30");

    // Click input, select all, and type 5
    await agentIterations.click();
    await agentIterations.selectText();
    await agentIterations.pressSequentially("5");
    await expect(agentIterations).toHaveValue("5");

    // Assert Save button is immediately enabled without blurring the input
    const saveButton = page.getByRole("button", { name: "Save", exact: true });
    await expect(saveButton).toBeEnabled();

    // Single click on Save button directly (no manual blur)
    const saved = page.waitForResponse(
      (response) =>
        response.request().method() === "PUT" &&
        new URL(response.url()).pathname === `/api/workflows/${workflow.id}`,
    );
    await saveButton.click();
    await saved;

    // Verify stored value in database via API is 5
    const stored = await page.request.get(`/api/workflows/${workflow.id}`);
    expect(stored.ok()).toBeTruthy();
    const body = (await stored.json()) as {
      nodes: { id: string; data: Record<string, unknown> }[];
    };
    const agent = body.nodes.find((n) => n.id === "agent-node");
    expect(agent?.data.maxToolIterations).toBe(5);
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});

test("Pressing Ctrl+Enter while Max Tool Iterations is focused saves and executes the workflow with the typed value", async ({
  page,
}) => {
  const workflow = await createWorkflow(
    page,
    `Ctrl+Enter Run Test ${Date.now()}`,
    [
      {
        id: "agent-node",
        type: "agent",
        position: { x: 100, y: 150 },
        data: {
          label: "Agent Node",
          maxToolIterations: 30,
        },
      },
    ],
  );

  try {
    await page.goto(`/workflows/${workflow.id}`);
    await page.getByRole("button", { name: "Properties", exact: true }).click();
    await page.locator('.vue-flow__node[data-id="agent-node"]').click();

    const agentIterations = page.locator("#agent-max-tool-iterations");
    await expect(agentIterations).toBeVisible();
    await expect(agentIterations).toHaveValue("30");

    // Click input, select all, and type 5
    await agentIterations.click();
    await agentIterations.selectText();
    await agentIterations.pressSequentially("5");
    await expect(agentIterations).toHaveValue("5");

    // Input remains focused
    await expect(agentIterations).toBeFocused();

    // With field still focused, press Control+Enter
    const savePromise = page.waitForResponse(
      (response) =>
        response.request().method() === "PUT" &&
        new URL(response.url()).pathname === `/api/workflows/${workflow.id}`,
    );
    const executePromise = page.waitForResponse(
      (response) =>
        response.request().method() === "POST" &&
        new URL(response.url()).pathname === `/api/workflows/${workflow.id}/execute/stream`,
    );

    await page.keyboard.press("Control+Enter");
    await savePromise;
    await executePromise;

    // Verify stored workflow in database has maxToolIterations: 5
    const stored = await page.request.get(`/api/workflows/${workflow.id}`);
    expect(stored.ok()).toBeTruthy();
    const body = (await stored.json()) as {
      nodes: { id: string; data: Record<string, unknown> }[];
    };
    const agent = body.nodes.find((n) => n.id === "agent-node");
    expect(agent?.data.maxToolIterations).toBe(5);
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});

test("Focusing whole-number inputs and pressing Tab without typing leaves Save disabled", async ({
  page,
}) => {
  const workflow = await createWorkflow(
    page,
    `Tab Blur No Change Test ${Date.now()}`,
    [
      {
        id: "agent-node",
        type: "agent",
        position: { x: 100, y: 150 },
        data: {
          label: "Agent Node",
          model: "gpt-4o",
          retryEnabled: true,
        },
      },
      {
        id: "grist-node",
        type: "grist",
        position: { x: 300, y: 150 },
        data: {
          label: "Grist Node",
          gristOperation: "getRecords",
          gristLimit: 0,
        },
      },
      {
        id: "datatable-node",
        type: "dataTable",
        position: { x: 500, y: 150 },
        data: {
          label: "DataTable Node",
          dataTableOperation: "getAll",
        },
      },
      {
        id: "mcp-node",
        type: "mcpCall",
        position: { x: 700, y: 150 },
        data: {
          label: "MCP Call Node",
          connection: {
            transport: "stdio",
          },
        },
      },
      {
        id: "drive-list-node",
        type: "drive",
        position: { x: 100, y: 350 },
        data: {
          label: "Drive List Node",
          driveOperation: "getAll",
        },
      },
      {
        id: "drive-ttl-node",
        type: "drive",
        position: { x: 300, y: 350 },
        data: {
          label: "Drive TTL Node",
          driveOperation: "setTtl",
          driveTtlHours: 24,
        },
      },
      {
        id: "drive-max-downloads-node",
        type: "drive",
        position: { x: 500, y: 350 },
        data: {
          label: "Drive Max Downloads Node",
          driveOperation: "setMaxDownloads",
          driveMaxDownloads: 5,
        },
      },
    ],
  );

  try {
    await page.goto(`/workflows/${workflow.id}`);
    await expect(page.locator(".vue-flow__node")).toHaveCount(7);

    const saveButton = page.getByTestId("save-workflow-button");
    await expect(saveButton).toBeDisabled();

    await page.getByRole("button", { name: "Properties", exact: true }).click();

    // 1. Agent node: Max Tool Iterations (key unset) and retry settings (retryMaxAttempts & retryWaitSeconds unset)
    await page.locator('.vue-flow__node[data-id="agent-node"]').click();
    const agentIterations = page.locator("#agent-max-tool-iterations");
    await expect(agentIterations).toBeVisible();
    await agentIterations.focus();
    await page.keyboard.press("Tab");
    await expect(saveButton).toBeDisabled();

    const retryAttempts = page.locator("#retry-max-attempts");
    await expect(retryAttempts).toBeVisible();
    await retryAttempts.focus();
    await page.keyboard.press("Tab");
    await expect(saveButton).toBeDisabled();

    const retryWait = page.locator("#retry-wait-seconds");
    await expect(retryWait).toBeVisible();
    await retryWait.focus();
    await page.keyboard.press("Tab");
    await expect(saveButton).toBeDisabled();

    // 2. Grist node: Grist Limit (saved as 0, opens empty)
    await page.locator('.vue-flow__node[data-id="grist-node"]').click();
    const gristLimit = page.locator("#grist-limit");
    await expect(gristLimit).toBeVisible();
    await gristLimit.focus();
    await page.keyboard.press("Tab");
    await expect(saveButton).toBeDisabled();

    // 3. DataTable node: Limit (key unset)
    await page.locator('.vue-flow__node[data-id="datatable-node"]').click();
    const dtLimit = page.locator("#datatable-limit");
    await expect(dtLimit).toBeVisible();
    await dtLimit.focus();
    await page.keyboard.press("Tab");
    await expect(saveButton).toBeDisabled();

    // 4. MCP Call node: Connection timeout (connection.timeoutSeconds unset)
    await page.locator('.vue-flow__node[data-id="mcp-node"]').click();
    const mcpTimeout = page.locator("#mcp-call-timeout");
    await expect(mcpTimeout).toBeVisible();
    await mcpTimeout.focus();
    await page.keyboard.press("Tab");
    await expect(saveButton).toBeDisabled();

    // 5. Drive nodes: Limit (unset), TTL (saved 24), Max Downloads (saved 5)
    await page.locator('.vue-flow__node[data-id="drive-list-node"]').click();
    const driveLimit = page.locator("#drive-limit");
    await expect(driveLimit).toBeVisible();
    await driveLimit.focus();
    await page.keyboard.press("Tab");
    await expect(saveButton).toBeDisabled();

    await page.locator('.vue-flow__node[data-id="drive-ttl-node"]').click();
    const driveTtl = page.locator("#drive-ttl-hours");
    await expect(driveTtl).toBeVisible();
    await driveTtl.focus();
    await page.keyboard.press("Tab");
    await expect(saveButton).toBeDisabled();

    await page.locator('.vue-flow__node[data-id="drive-max-downloads-node"]').click();
    const driveMaxDownloads = page.locator("#drive-max-downloads");
    await expect(driveMaxDownloads).toBeVisible();
    await driveMaxDownloads.focus();
    await page.keyboard.press("Tab");
    await expect(saveButton).toBeDisabled();
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});

test("Drive whole-number inputs reject decimals and out-of-range values while preserving valid integers", async ({
  page,
}) => {
  const workflow = await createWorkflow(
    page,
    `Drive Whole Number Inputs Test ${Date.now()}`,
    [
      {
        id: "drive-list-node",
        type: "drive",
        position: { x: 100, y: 150 },
        data: {
          label: "Drive List",
          driveOperation: "getAll",
        },
      },
      {
        id: "drive-ttl-node",
        type: "drive",
        position: { x: 300, y: 150 },
        data: {
          label: "Drive TTL",
          driveOperation: "setTtl",
          driveTtlHours: 12,
        },
      },
      {
        id: "drive-max-downloads-node",
        type: "drive",
        position: { x: 500, y: 150 },
        data: {
          label: "Drive Max Downloads",
          driveOperation: "setMaxDownloads",
          driveMaxDownloads: 3,
        },
      },
    ],
  );

  try {
    await page.goto(`/workflows/${workflow.id}`);
    await expect(page.locator(".vue-flow__node")).toHaveCount(3);
    await page.getByRole("button", { name: "Properties", exact: true }).click();
    const panel = page.locator(".properties-panel");

    // 1. Drive Limit (getAll): rejects 2.9, restores empty on blur, accepts 0 typed key by key
    await page.locator('.vue-flow__node[data-id="drive-list-node"]').click();
    const driveLimit = page.locator("#drive-limit");
    await expect(driveLimit).toBeVisible();
    await expect(driveLimit).toHaveValue("");

    await driveLimit.click();
    await driveLimit.pressSequentially("2.9");
    await expect(
      panel.locator("text=Limit must be empty or a whole number of 0 or more"),
    ).toBeVisible();

    await driveLimit.blur();
    await expect(driveLimit).toHaveValue("");
    await expect(
      panel.locator("text=Limit must be empty or a whole number of 0 or more"),
    ).toHaveCount(0);

    await driveLimit.click();
    await driveLimit.pressSequentially("0");
    await expect(driveLimit).toHaveValue("0");
    await expect(
      panel.locator("text=Limit must be empty or a whole number of 0 or more"),
    ).toHaveCount(0);

    // 2. Drive TTL (Hours) (setTtl): rejects 2.9 and 0, restores 12 on blur, accepts 24 typed key by key
    await page.locator('.vue-flow__node[data-id="drive-ttl-node"]').click();
    const driveTtl = page.locator("#drive-ttl-hours");
    await expect(driveTtl).toBeVisible();
    await expect(driveTtl).toHaveValue("12");

    await driveTtl.click();
    await driveTtl.selectText();
    await driveTtl.pressSequentially("2.9");
    await expect(
      panel.locator("text=TTL (Hours) must be a whole number of 1 or more"),
    ).toBeVisible();

    await driveTtl.blur();
    await expect(driveTtl).toHaveValue("12");
    await expect(
      panel.locator("text=TTL (Hours) must be a whole number of 1 or more"),
    ).toHaveCount(0);

    await driveTtl.click();
    await driveTtl.selectText();
    await driveTtl.pressSequentially("0");
    await expect(
      panel.locator("text=TTL (Hours) must be a whole number of 1 or more"),
    ).toBeVisible();

    await driveTtl.blur();
    await expect(driveTtl).toHaveValue("12");

    await driveTtl.click();
    await driveTtl.selectText();
    await driveTtl.pressSequentially("24");
    await expect(driveTtl).toHaveValue("24");
    await expect(
      panel.locator("text=TTL (Hours) must be a whole number of 1 or more"),
    ).toHaveCount(0);

    // 3. Drive Max Downloads (setMaxDownloads): rejects 2.9 and 0, restores 3 on blur, accepts 5 typed key by key
    await page.locator('.vue-flow__node[data-id="drive-max-downloads-node"]').click();
    const driveMaxDownloads = page.locator("#drive-max-downloads");
    await expect(driveMaxDownloads).toBeVisible();
    await expect(driveMaxDownloads).toHaveValue("3");

    await driveMaxDownloads.click();
    await driveMaxDownloads.selectText();
    await driveMaxDownloads.pressSequentially("2.9");
    await expect(
      panel.locator("text=Max Downloads must be a whole number of 1 or more"),
    ).toBeVisible();

    await driveMaxDownloads.blur();
    await expect(driveMaxDownloads).toHaveValue("3");
    await expect(
      panel.locator("text=Max Downloads must be a whole number of 1 or more"),
    ).toHaveCount(0);

    await driveMaxDownloads.click();
    await driveMaxDownloads.selectText();
    await driveMaxDownloads.pressSequentially("0");
    await expect(
      panel.locator("text=Max Downloads must be a whole number of 1 or more"),
    ).toBeVisible();

    await driveMaxDownloads.blur();
    await expect(driveMaxDownloads).toHaveValue("3");

    await driveMaxDownloads.click();
    await driveMaxDownloads.selectText();
    await driveMaxDownloads.pressSequentially("5");
    await expect(driveMaxDownloads).toHaveValue("5");
    await expect(
      panel.locator("text=Max Downloads must be a whole number of 1 or more"),
    ).toHaveCount(0);

    const saved = page.waitForResponse(
      (response) =>
        response.request().method() === "PUT" &&
        new URL(response.url()).pathname === `/api/workflows/${workflow.id}`,
    );
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await saved;

    const stored = await page.request.get(`/api/workflows/${workflow.id}`);
    expect(stored.ok()).toBeTruthy();
    const body = (await stored.json()) as {
      nodes: { id: string; data: Record<string, unknown> }[];
    };

    const driveList = body.nodes.find((n) => n.id === "drive-list-node");
    expect(driveList?.data.driveLimit).toBe(0);

    const driveTtlStored = body.nodes.find((n) => n.id === "drive-ttl-node");
    expect(driveTtlStored?.data.driveTtlHours).toBe(24);

    const driveMaxStored = body.nodes.find((n) => n.id === "drive-max-downloads-node");
    expect(driveMaxStored?.data.driveMaxDownloads).toBe(5);
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});

test("Untouched empty Drive Set TTL and Set Max Downloads fields show no error until the user types", async ({
  page,
}) => {
  const workflow = await createWorkflow(
    page,
    `Drive Empty Whole Number Inputs Test ${Date.now()}`,
    [
      {
        id: "drive-ttl-empty-node",
        type: "drive",
        position: { x: 100, y: 150 },
        data: {
          label: "Drive TTL Empty",
          driveOperation: "setTtl",
        },
      },
      {
        id: "drive-max-empty-node",
        type: "drive",
        position: { x: 350, y: 150 },
        data: {
          label: "Drive Max Empty",
          driveOperation: "setMaxDownloads",
        },
      },
    ],
  );

  try {
    await page.goto(`/workflows/${workflow.id}`);
    await expect(page.locator(".vue-flow__node")).toHaveCount(2);

    const saveButton = page.getByTestId("save-workflow-button");
    await expect(saveButton).toBeDisabled();

    await page.getByRole("button", { name: "Properties", exact: true }).click();

    // 1. Set TTL with driveTtlHours unset: no error on open or focus + Tab; error appears only after typing
    await page.locator('.vue-flow__node[data-id="drive-ttl-empty-node"]').click();
    const driveTtl = page.locator("#drive-ttl-hours");
    await expect(driveTtl).toBeVisible();
    await expect(driveTtl).toHaveValue("");
    await expect(page.getByTestId("drive-ttl-hours-error")).toHaveCount(0);

    await driveTtl.focus();
    await page.keyboard.press("Tab");
    await expect(saveButton).toBeDisabled();
    await expect(page.getByTestId("drive-ttl-hours-error")).toHaveCount(0);

    await driveTtl.click();
    await driveTtl.pressSequentially("0");
    await expect(page.getByTestId("drive-ttl-hours-error")).toContainText(
      "TTL (Hours) must be a whole number of 1 or more",
    );

    await driveTtl.blur();
    await expect(driveTtl).toHaveValue("");
    await expect(page.getByTestId("drive-ttl-hours-error")).toHaveCount(0);

    // 2. Set Max Downloads with driveMaxDownloads unset: no error on open or focus + Tab; error appears only after typing
    await page.locator('.vue-flow__node[data-id="drive-max-empty-node"]').click();
    const driveMaxDownloads = page.locator("#drive-max-downloads");
    await expect(driveMaxDownloads).toBeVisible();
    await expect(driveMaxDownloads).toHaveValue("");
    await expect(page.getByTestId("drive-max-downloads-error")).toHaveCount(0);

    await driveMaxDownloads.focus();
    await page.keyboard.press("Tab");
    await expect(saveButton).toBeDisabled();
    await expect(page.getByTestId("drive-max-downloads-error")).toHaveCount(0);

    await driveMaxDownloads.click();
    await driveMaxDownloads.pressSequentially("0");
    await expect(page.getByTestId("drive-max-downloads-error")).toContainText(
      "Max Downloads must be a whole number of 1 or more",
    );
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});

test("ClickHouse Limit validates whole numbers >= 0, preserves 0, and keeps focus+Tab clean", async ({
  page,
}) => {
  const workflow = await createWorkflow(
    page,
    `ClickHouse Limit Test ${Date.now()}`,
    [
      {
        id: "ch-valid",
        type: "clickhouse",
        position: { x: 100, y: 150 },
        data: {
          label: "ClickHouse Valid",
          clickhouseOperation: "getAll",
          clickhouseLimit: "100",
        },
      },
      {
        id: "ch-legacy-neg",
        type: "clickhouse",
        position: { x: 350, y: 150 },
        data: {
          label: "ClickHouse Legacy Neg",
          clickhouseOperation: "find",
          clickhouseLimit: "-5",
        },
      },
    ],
  );

  try {
    await page.goto(`/workflows/${workflow.id}`);
    await expect(page.locator(".vue-flow__node")).toHaveCount(2);

    const saveButton = page.getByTestId("save-workflow-button");
    await expect(saveButton).toBeDisabled();
    await page.getByRole("button", { name: "Properties", exact: true }).click();

    const panel = page.locator(".properties-panel");

    // 1. Saved legacy negative value opens unchanged with inline error, without enabling Save
    await page.locator('.vue-flow__node[data-id="ch-legacy-neg"]').click();
    const limitInput = page.locator("#clickhouse-limit");
    await expect(limitInput).toBeVisible();
    await expect(limitInput).toHaveValue("-5");
    await expect(
      panel.locator("text=Limit must be empty or a whole number of 0 or more"),
    ).toBeVisible();
    await expect(saveButton).toBeDisabled();

    // Focus + Tab does not mark workflow unsaved
    await limitInput.focus();
    await page.keyboard.press("Tab");
    await expect(saveButton).toBeDisabled();

    // 2. Valid node: rejects -5 and 2.9, reverts on blur, accepts 0 and keeps it visible
    await page.locator('.vue-flow__node[data-id="ch-valid"]').click();
    await expect(limitInput).toHaveValue("100");
    await expect(saveButton).toBeDisabled();

    await limitInput.focus();
    await page.keyboard.press("Tab");
    await expect(saveButton).toBeDisabled();

    for (const invalid of ["-5", "2.9"]) {
      await limitInput.click();
      await limitInput.selectText();
      await limitInput.pressSequentially(invalid);
      await expect(
        panel.locator("text=Limit must be empty or a whole number of 0 or more"),
      ).toBeVisible();
      await limitInput.blur();
      await expect(limitInput).toHaveValue("100");
    }

    await limitInput.fill("");
    await limitInput.pressSequentially("0");
    await expect(limitInput).toHaveValue("0");
    await expect(
      panel.locator("text=Limit must be empty or a whole number of 0 or more"),
    ).toHaveCount(0);
    await expect(saveButton).toBeEnabled();
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});

test("Redis, RabbitMQ, Wait, S3, and Playwright whole-number inputs validate key-by-key, preserve legacy values, and keep AI step drafts with their step", async ({
  page,
}) => {
  const workflow = await createWorkflow(
    page,
    `Five Panels Whole Number Inputs ${Date.now()}`,
    [
      {
        id: "redis-node",
        type: "redis",
        position: { x: 100, y: 100 },
        data: { label: "Redis Node", redisOperation: "set", redisTtl: 0 },
      },
      {
        id: "rabbitmq-node",
        type: "rabbitmq",
        position: { x: 300, y: 100 },
        data: { label: "RabbitMQ Node", rabbitmqOperation: "send", rabbitmqDelayMs: 0 },
      },
      {
        id: "wait-node",
        type: "wait",
        position: { x: 500, y: 100 },
        data: { label: "Wait Node", duration: 2000 },
      },
      {
        id: "s3-node",
        type: "s3",
        position: { x: 700, y: 100 },
        data: { label: "S3 Node", s3Operation: "listObjects", s3MaxKeys: "5000" },
      },
      {
        id: "playwright-legacy",
        type: "playwright",
        position: { x: 100, y: 300 },
        data: {
          label: "Playwright Legacy",
          playwrightMode: "steps",
          playwrightAuthEnabled: true,
          playwrightAuthCheckTimeout: 0,
          playwrightTimeout: 3000060000,
          playwrightSteps: [{ action: "aiStep", aiStepTimeout: 3000060000 }],
        },
      },
      {
        id: "playwright-steps",
        type: "playwright",
        position: { x: 350, y: 300 },
        data: {
          label: "Playwright Steps",
          playwrightMode: "steps",
          playwrightTimeout: 30000,
          playwrightSteps: [
            { action: "aiStep", aiStepTimeout: 45000 },
            { action: "aiStep", aiStepTimeout: 30000 },
          ],
        },
      },
    ],
  );

  try {
    await page.goto(`/workflows/${workflow.id}`);
    await expect(page.locator(".vue-flow__node")).toHaveCount(6);

    const saveButton = page.getByTestId("save-workflow-button");
    await expect(saveButton).toBeDisabled();
    await page.getByRole("button", { name: "Properties", exact: true }).click();
    const panel = page.locator(".properties-panel");

    // 1. Saved legacy values open unchanged with inline errors and Save still disabled
    await page.locator('.vue-flow__node[data-id="s3-node"]').click();
    const s3MaxKeys = page.locator("#s3-max-keys");
    await expect(s3MaxKeys).toHaveValue("5000");
    await expect(panel.locator("text=Max Keys must be a whole number from 1 to 1000")).toBeVisible();
    await expect(saveButton).toBeDisabled();

    await page.locator('.vue-flow__node[data-id="playwright-legacy"]').click();
    await expect(page.locator("#playwright-auth-check-timeout")).toHaveValue("0");
    await expect(
      panel.locator("text=Auth check timeout must be a whole number of 1 or more"),
    ).toBeVisible();
    await expect(page.locator("#playwright-timeout")).toHaveValue("3000060000");
    await expect(
      panel.locator("text=Timeout must be a whole number from 5000 to 120000"),
    ).toBeVisible();
    await expect(page.locator("#playwright-playwrightSteps-0-ai-step-timeout")).toHaveValue(
      "3000060000",
    );
    await expect(
      panel.locator("text=Timeout must be a whole number from 5000 to 300000"),
    ).toBeVisible();
    await expect(saveButton).toBeDisabled();

    // 2. Redis & RabbitMQ: saved 0 stays visible; 1e3, 12.9, -1 rejected and reverted on blur
    await page.locator('.vue-flow__node[data-id="redis-node"]').click();
    const redisTtl = page.locator("#redis-ttl");
    await expect(redisTtl).toHaveValue("0");
    for (const invalid of ["1e3", "12.9", "-1"]) {
      await redisTtl.click();
      await redisTtl.selectText();
      await redisTtl.pressSequentially(invalid);
      await expect(
        panel.locator("text=TTL (seconds) must be empty or a whole number of 0 or more"),
      ).toBeVisible();
      await redisTtl.blur();
      await expect(redisTtl).toHaveValue("0");
    }

    await page.locator('.vue-flow__node[data-id="rabbitmq-node"]').click();
    const rabbitmqDelay = page.locator("#rabbitmq-delay-ms");
    await expect(rabbitmqDelay).toHaveValue("0");
    for (const invalid of ["1e3", "12.9", "-1"]) {
      await rabbitmqDelay.click();
      await rabbitmqDelay.selectText();
      await rabbitmqDelay.pressSequentially(invalid);
      await expect(
        panel.locator("text=Delay (ms) must be empty or a whole number of 0 or more"),
      ).toBeVisible();
      await rabbitmqDelay.blur();
      await expect(rabbitmqDelay).toHaveValue("0");
    }

    // 3. Wait: Backspace edit 2000 -> 3000 key-by-key, and 0 / out of range rejected
    await page.locator('.vue-flow__node[data-id="wait-node"]').click();
    const waitDuration = page.locator("#wait-duration");
    await expect(waitDuration).toHaveValue("2000");
    await waitDuration.click();
    for (let i = 0; i < 4; i += 1) {
      await waitDuration.press("Backspace");
    }
    await waitDuration.pressSequentially("3000");
    await expect(waitDuration).toHaveValue("3000");
    await expect(
      panel.locator("text=Duration (ms) must be a whole number from 1 to 900000"),
    ).toHaveCount(0);
    await waitDuration.blur();

    await waitDuration.click();
    await waitDuration.selectText();
    await waitDuration.pressSequentially("0");
    await expect(
      panel.locator("text=Duration (ms) must be a whole number from 1 to 900000"),
    ).toBeVisible();
    await waitDuration.blur();
    await expect(waitDuration).toHaveValue("3000");

    // 4. Playwright AI step: Backspace edit 45000 -> 60000, Undo/Redo updates field, then move step 2 up
    await page.locator('.vue-flow__node[data-id="playwright-steps"]').click();
    const step0Timeout = page.locator("#playwright-playwrightSteps-0-ai-step-timeout");
    const step1Timeout = page.locator("#playwright-playwrightSteps-1-ai-step-timeout");
    await expect(step0Timeout).toHaveValue("45000");
    await expect(step1Timeout).toHaveValue("30000");

    await step0Timeout.click();
    for (let i = 0; i < 5; i += 1) {
      await step0Timeout.press("Backspace");
    }
    await step0Timeout.pressSequentially("60000");
    await expect(step0Timeout).toHaveValue("60000");

    // Blur input (keeping node selected), Undo restores 45000, Redo restores the redone value (6000)
    await step0Timeout.blur();
    await page.keyboard.press("ControlOrMeta+z");
    await expect(step0Timeout).toHaveValue("45000");
    await page.keyboard.press("ControlOrMeta+Shift+z");
    await expect(step0Timeout).toHaveValue("6000");

    // Set back to 60000, then move step 2 up above step 1
    await step0Timeout.fill("60000");
    await expect(step0Timeout).toHaveValue("60000");
    await page.getByRole("button", { name: "Move step up" }).nth(1).click();
    await expect(step0Timeout).toHaveValue("30000");
    await expect(step1Timeout).toHaveValue("60000");
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});
