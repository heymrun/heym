import { expect, test, type Page } from "@playwright/test";

import { heymClientHeaders } from "../src/constants/httpIdentity";
import { createWorkflow, deleteWorkflow, prepareAuthenticatedPage } from "./support";

interface StreamCompleteEvent {
  type: string;
  status: string;
  execution_history_id?: string;
  outputs: Record<string, unknown>;
  node_results: Array<{
    node_id: string;
    status: string;
    output: Record<string, unknown>;
  }>;
}

async function waitForStreamComplete(page: Page, workflowId: string): Promise<{
  event: StreamCompleteEvent;
  headers: Record<string, string>;
  postData: Record<string, unknown> | null;
}> {
  const response = await page.waitForResponse(
    (candidate) =>
      candidate.request().method() === "POST" &&
      new URL(candidate.url()).pathname === `/api/workflows/${workflowId}/execute/stream`,
  );
  expect(response.ok()).toBe(true);
  const rawPost = response.request().postData();
  const postData = rawPost ? (JSON.parse(rawPost) as Record<string, unknown>) : null;
  const headers = response.request().headers();
  const body = await response.text();
  const events = body
    .split("\n")
    .filter((line) => line.startsWith("data: "))
    .map((line) => JSON.parse(line.slice(6)) as StreamCompleteEvent);
  const complete = events.find((item) => item.type === "execution_complete");
  expect(complete).toBeDefined();
  return { event: complete!, headers, postData };
}

/**
 * Click a point of the canvas pane that no overlay covers (collab avatars, controls, the
 * Execution Highlights panel, nodes). A fixed offset such as (20, 20) lands on the collab
 * avatar, and Playwright then retries the click until the test timeout.
 */
async function clickEmptyCanvas(page: Page): Promise<void> {
  const box = await page.locator(".vue-flow__pane").boundingBox();
  expect(box).not.toBeNull();
  const { x, y, width, height } = box!;
  for (const fy of [0.92, 0.5, 0.08]) {
    for (const fx of [0.5, 0.3, 0.7, 0.92, 0.08]) {
      const px = x + width * fx;
      const py = y + height * fy;
      const isPane = await page.evaluate(
        ([cx, cy]) =>
          document.elementFromPoint(cx, cy)?.classList.contains("vue-flow__pane") === true,
        [px, py],
      );
      if (isPane) {
        await page.mouse.click(px, py);
        return;
      }
    }
  }
  throw new Error("No point of the canvas pane is free of overlays");
}

test.beforeEach(async ({ page }) => {
  await prepareAuthenticatedPage(page);
});

test("pressing P on empty canvas pins all nodes with data and unpins them on second press", async ({
  page,
}) => {
  const workflow = await createWorkflow(
    page,
    `Bulk Pin ${Date.now()}`,
    [
      {
        id: "n1",
        type: "set",
        position: { x: 40, y: 120 },
        data: { label: "first", mappings: [{ key: "val", value: "alpha" }] },
      },
      {
        id: "n2",
        type: "output",
        position: { x: 320, y: 120 },
        data: { label: "out", message: "$first.val" },
      },
    ],
    [{ id: "e1", source: "n1", target: "n2" }],
  );

  try {
    await page.goto(`/workflows/${workflow.id}`);
    await expect(page.locator(".vue-flow__node")).toHaveCount(2);

    const runPromise = waitForStreamComplete(page, workflow.id);
    await page.keyboard.press("Control+Enter");
    const { event } = await runPromise;
    expect(event.status).toBe("success");

    // Click empty canvas pane to ensure no node is selected.
    await clickEmptyCanvas(page);
    await expect(page.locator(".vue-flow__node.selected")).toHaveCount(0);

    await page.keyboard.press("p");
    await expect(page.locator('.vue-flow__node[data-id="n1"] svg.lucide-pin')).toHaveCount(1);
    await expect(page.locator('.vue-flow__node[data-id="n2"] svg.lucide-pin')).toHaveCount(1);

    await page.keyboard.press("p");
    await expect(page.locator('.vue-flow__node[data-id="n1"] svg.lucide-pin')).toHaveCount(0);
    await expect(page.locator('.vue-flow__node[data-id="n2"] svg.lucide-pin')).toHaveCount(0);
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});

test("brought history shows bottom-center Re-run bar and failed-node dropdown for Re-run with Data", async ({
  page,
}) => {
  const workflow = await createWorkflow(
    page,
    `History Rerun ${Date.now()}`,
    [
      {
        id: "in1",
        type: "textInput",
        position: { x: 20, y: 120 },
        data: { label: "start", inputFields: [{ key: "text" }] },
      },
      {
        id: "ok1",
        type: "set",
        position: { x: 260, y: 120 },
        data: { label: "prepare", mappings: [{ key: "upper", value: "$start.text.toUpperCase()" }] },
      },
      {
        id: "fail1",
        type: "throwError",
        position: { x: 520, y: 120 },
        data: { label: "boom", errorMessage: "expected failure" },
      },
    ],
    [
      { id: "e1", source: "in1", target: "ok1" },
      { id: "e2", source: "ok1", target: "fail1" },
    ],
  );

  try {
    // Seed a real failed execution in history. Without X-Heym-Client the session cookie does
    // not count for /execute and a JWT workflow answers 401.
    const execResp = await page.request.post(`/api/workflows/${workflow.id}/execute`, {
      data: { inputs: { text: "hello" } },
      headers: { ...heymClientHeaders, "x-simple-response": "false" },
    });
    expect(execResp.ok()).toBe(true);
    const execJson = (await execResp.json()) as { execution_history_id?: string };
    expect(execJson.execution_history_id).toBeTruthy();

    // Open the execution directly via Bring to Canvas deep link.
    await page.goto(`/workflows/${workflow.id}/${execJson.execution_history_id}`);

    const bar = page.getByTestId("history-rerun-bar");
    await expect(bar).toBeVisible();
    await expect(page.getByTestId("history-rerun-button")).toBeVisible();
    await expect(page.getByTestId("history-rerun-with-data-button")).toBeVisible();

    // Clicking Re-run with Data opens the failed-node dropdown.
    await page.getByTestId("history-rerun-with-data-button").click();
    await expect(page.getByTestId("history-rerun-error-menu")).toBeVisible();

    // Choose "Re-run failed nodes": sends ephemeral pins for successful nodes only.
    const rerunPromise = waitForStreamComplete(page, workflow.id);
    await page.getByTestId("history-rerun-failed-yes").click();
    const { headers, postData } = await rerunPromise;

    expect(headers["x-heym-execute-envelope"]).toBe("1");
    expect(postData?.pinned_outputs).toBeTruthy();
    const pinnedOutputs = postData?.pinned_outputs as Record<string, unknown>;
    expect(pinnedOutputs).toHaveProperty("in1");
    expect(pinnedOutputs).toHaveProperty("ok1");
    expect(pinnedOutputs).not.toHaveProperty("fail1");

    // Verify stored workflow was NOT polluted with persisted pinnedData.
    const storedResp = await page.request.get(`/api/workflows/${workflow.id}`);
    expect(storedResp.ok()).toBe(true);
    const storedWorkflow = (await storedResp.json()) as {
      nodes: Array<{ id: string; data: { pinnedData?: unknown } }>;
    };
    for (const node of storedWorkflow.nodes) {
      expect(node.data.pinnedData ?? null).toBeNull();
    }
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});
