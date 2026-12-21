import { expect, test, type Page } from "@playwright/test";

import { createWorkflow, deleteWorkflow, prepareAuthenticatedPage } from "./support";

const CREDENTIAL_ID = "00000000-0000-4000-8000-00000000e2e1";
const MODEL_ID = "gpt-e2e";

/** A chain whose last node, far from the first, fails on purpose. */
async function failedRun(page: Page): Promise<string> {
  const steps = Array.from({ length: 12 }, (_, index) => ({
    id: `s${index}`, type: "set", position: { x: 300 * (index + 1), y: 180 * index },
    data: { label: `step${index}`, mappings: [{ key: "value", value: `${index}` }] },
  }));
  const last = steps[steps.length - 1];
  const workflow = await createWorkflow(page, `Execution Log Fix ${Date.now()}`, [
    ...steps,
    { id: "stop", type: "throwError", position: { x: 3900, y: 2400 }, data: { label: "stop", errorMessage: "Broken here" } },
  ], [
    ...steps.slice(1).map((step, index) => ({ id: `e${index}`, source: `s${index}`, target: step.id })),
    { id: "last", source: last.id, target: "stop" },
  ]);
  await page.goto(`/workflows/${workflow.id}`);
  await expect(page.locator(".vue-flow__node")).toHaveCount(13);
  await page.keyboard.press("ControlOrMeta+Enter");
  await expect(page.getByTestId("execution-log-go-to-node")).toBeVisible({ timeout: 30_000 });
  return workflow.id;
}

test.beforeEach(async ({ page }) => {
  await prepareAuthenticatedPage(page);
});

test("Go to Node centers and zooms the canvas on the failed node", async ({ page }, testInfo) => {
  const id = await failedRun(page);
  const node = page.locator('.vue-flow__node[data-id="stop"]');
  const zoom = (): Promise<number> =>
    page.locator(".vue-flow__transformationpane").first().evaluate((pane) => new DOMMatrix(getComputedStyle(pane).transform).a);
  /** How far the node's middle is from the middle of the visible canvas, in px. */
  const distance = async (): Promise<number> => {
    const [pane, box] = [await page.locator(".vue-flow").first().boundingBox(), await node.boundingBox()];
    if (!pane || !box) return Number.POSITIVE_INFINITY;
    return Math.hypot(box.x + box.width / 2 - pane.x - pane.width / 2, box.y + box.height / 2 - pane.y - pane.height / 2);
  };
  try {
    const before = await zoom();
    await page.getByTestId("execution-log-go-to-node").click();

    await expect.poll(zoom).toBeGreaterThan(Math.max(1, before));
    await expect.poll(distance).toBeLessThan(12);
    await expect(node).toHaveClass(/selected/);
    // Nothing that opens with the selection moves the canvas away again.
    await page.waitForTimeout(900);
    expect(await distance()).toBeLessThan(12);
    expect(await zoom()).toBeGreaterThan(1);
    await page.screenshot({ path: testInfo.outputPath("go-to-node.png") });

    // Asking for the same node again, after looking at the whole workflow, brings it back.
    await page.locator(".vue-flow__controls-fitview").click();
    await expect.poll(zoom).toBeLessThan(1);
    await page.getByTestId("execution-log-go-to-node").click();
    await expect.poll(distance).toBeLessThan(12);
  } finally {
    await deleteWorkflow(page, id);
  }
});

test("AI Fix opens the assistant in Agent mode with the node and its error", async ({ page }) => {
  await page.route("**/api/credentials/llm", (route) =>
    route.fulfill({ json: [{ id: CREDENTIAL_ID, name: "E2E LLM", type: "openai", masked_value: null, header_key: null, created_at: "2026-01-01T00:00:00Z" }] }),
  );
  await page.route(`**/api/credentials/${CREDENTIAL_ID}/models`, (route) =>
    route.fulfill({ json: [{ id: MODEL_ID, name: MODEL_ID, is_reasoning: false, supports_batch: false }] }),
  );
  const requests: Record<string, unknown>[] = [];
  await page.route("**/api/ai/workflow-assistant", (route) => {
    requests.push(route.request().postDataJSON() as Record<string, unknown>);
    const text = '```heym-patch\n{"changes": [{"op": "update_node", "id": "stop", "set": {"errorMessage": "Fixed"}}]}\n```';
    return route.fulfill({
      headers: { "content-type": "text/event-stream" },
      body: `data: ${JSON.stringify({ type: "content", text })}\n\ndata: ${JSON.stringify({ type: "done" })}\n\n`,
    });
  });
  const id = await failedRun(page);
  try {
    // The model is chosen once the panel has loaded its credentials.
    await page.getByTitle("AI Assistant", { exact: true }).click();
    await expect(page.getByPlaceholder("What do you want to automate...")).toBeEnabled();
    await page.getByTestId("execution-log-ai-fix").click();

    await expect(page.getByText("1 change applied")).toBeVisible();
    expect(requests).toHaveLength(1);
    expect(requests[0].ask_mode ?? false).toBe(false);
    expect(String(requests[0].message)).toContain("Node: stop (throwError)");
    expect(String(requests[0].message)).toContain("Broken here");
    await expect(page.locator(".mode-toggle").getByRole("button", { name: "Agent", exact: true })).toHaveClass(/active/);
  } finally {
    await deleteWorkflow(page, id);
  }
});
