import { once } from "node:events";
import { createServer, type ServerResponse } from "node:http";

import { expect, test, type Page, type Route } from "@playwright/test";

import type { ExecutionLogForAssistant } from "../src/lib/executionLog";

import { createWorkflow, deleteWorkflow, prepareAuthenticatedPage } from "./support";

/**
 * The workflow really runs on the canvas. Most tests stub the assistant endpoint.
 * The streaming test stubs only the model and controls when each chunk arrives.
 */

const CREDENTIAL_ID = "00000000-0000-4000-8000-00000000e2e1";
const MODEL_ID = "gpt-e2e";
const PROMPT = "Build a workflow that echoes the text back";

const ECHO_WORKFLOW = {
  nodes: [
    {
      id: "request",
      type: "textInput",
      position: { x: 0, y: 0 },
      data: { label: "request", inputFields: [{ key: "text" }] },
    },
    {
      id: "echo",
      type: "output",
      position: { x: 300, y: 0 },
      data: { label: "echo", message: "$request.text" },
    },
  ],
  edges: [{ id: "e1", source: "request", target: "echo" }],
};

const BUILD_REPLY = [
  "Here is an echo workflow.",
  "```json",
  JSON.stringify(ECHO_WORKFLOW),
  "```",
  "```heym-yolo",
  JSON.stringify({
    action: "run",
    inputs: { text: "hello from yolo" },
    expect: "The echo node returns the text",
  }),
  "```",
].join("\n");

const DONE_REPLY = [
  "The run returned the text unchanged.",
  "```heym-yolo",
  JSON.stringify({ action: "done", summary: "Attempt 1 echoed the input." }),
  "```",
].join("\n");

function sse(text: string): string {
  return (
    `data: ${JSON.stringify({ type: "content", text })}\n\n` +
    `data: ${JSON.stringify({ type: "done" })}\n\n`
  );
}

async function mockAssistantCredentials(page: Page, credentialId: string): Promise<void> {
  await page.route("**/api/credentials/llm", async (route) => {
    await route.fulfill({
      json: [
        {
          id: credentialId,
          name: "E2E LLM",
          type: "openai",
          masked_value: null,
          header_key: null,
          created_at: "2026-01-01T00:00:00Z",
        },
      ],
    });
  });
  // Only the placeholder needs a mocked list. Exercise model discovery on the test server.
  await page.route(`**/api/credentials/${CREDENTIAL_ID}/models`, async (route) => {
    await route.fulfill({
      json: [{ id: MODEL_ID, name: MODEL_ID, is_reasoning: false, supports_batch: false }],
    });
  });
}

async function mockAssistantTurns(
  page: Page,
  replies: string[],
): Promise<Record<string, unknown>[]> {
  const requests: Record<string, unknown>[] = [];
  await page.route("**/api/ai/workflow-assistant", async (route: Route) => {
    requests.push(route.request().postDataJSON() as Record<string, unknown>);
    const reply = replies[Math.min(requests.length - 1, replies.length - 1)];
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream" },
      body: sse(reply),
    });
  });
  return requests;
}

async function openAssistant(
  page: Page,
  workflowId: string,
  credentialId = CREDENTIAL_ID,
): Promise<void> {
  await mockAssistantCredentials(page, credentialId);
  await page.goto(`/workflows/${workflowId}`);
  await page.getByTitle("AI Assistant", { exact: true }).click();
  await expect(page.getByTestId("ai-assistant-title-toggle")).toBeVisible();
  await expect(page.getByPlaceholder("What do you want to automate...")).toBeEnabled();
}

async function sendPrompt(page: Page, prompt = PROMPT): Promise<void> {
  const input = page.getByPlaceholder("What do you want to automate...");
  await input.fill(prompt);
  await input.press("Enter");
}

test.beforeEach(async ({ page }) => {
  await prepareAuthenticatedPage(page);
});

function modelChunk(content: string, finish = false): string {
  const chunk = {
    id: "roll",
    model: MODEL_ID,
    object: "chat.completion.chunk",
    created: 0,
    choices: [{ index: 0, delta: { content }, finish_reason: finish ? "stop" : null }],
  };
  return `data: ${JSON.stringify(chunk)}\n\n${finish ? "data: [DONE]\n\n" : ""}`;
}

test("YOLO streams the result of five runs before the model finishes", async ({ page }) => {
  const turns: ServerResponse[] = [];
  const model = createServer((request, response) => {
    request.resume();
    // Parallel editors share the test user and can discover this credential mid-turn.
    if (request.method === "GET" && request.url === "/v1/models") {
      response.writeHead(200, { "Content-Type": "application/json" });
      response.end(JSON.stringify({ data: [{ id: MODEL_ID }] }));
      return;
    }
    if (request.method !== "POST" || request.url !== "/v1/chat/completions") {
      response.writeHead(404).end();
      return;
    }
    response.writeHead(200, { "Content-Type": "text/event-stream" });
    turns.push(response);
  });
  const workflow = await createWorkflow(page, `YOLO Dice ${Date.now()}`, [
    {
      id: "roll",
      type: "set",
      position: { x: 0, y: 0 },
      data: { label: "rollDice", mappings: [{ key: "dice", value: "$randomInt(1, 6)" }] },
    },
    {
      id: "result",
      type: "output",
      position: { x: 300, y: 0 },
      data: { label: "result", message: "$rollDice.dice" },
    },
  ], [{ id: "roll-result", source: "roll", target: "result" }]);
  let credentialId: string | undefined;
  try {
    model.listen(0, "127.0.0.1");
    await once(model, "listening");
    const address = model.address();
    if (!address || typeof address === "string") throw new Error("Missing test model port");
    const credential = await page.request.post("/api/credentials", {
      data: {
        type: "custom",
        name: `Dice model ${Date.now()}`,
        config: { base_url: `http://127.0.0.1:${address.port}`, api_key: "test-dice" },
      },
    });
    expect(credential.ok()).toBe(true);
    credentialId = ((await credential.json()) as { id: string }).id;
    await openAssistant(page, workflow.id, credentialId);
    await page.getByTestId("ai-assistant-yolo-checkbox").check();
    const input = page.getByPlaceholder("What do you want to automate...");
    await sendPrompt(page, "Roll five times and tell me the results");

    const answer = page.locator(".ai-message.assistant .message-content").last();
    const rolls: number[] = [];
    for (let i = 0; i < 5; i++) {
      await expect.poll(() => turns.length).toBe(i + 1);
      const text = i === 0 ? "Rolling." : `Roll ${i} was ${rolls[i - 1]}.`;
      turns[i].write(modelChunk(text));
      await expect(answer).toHaveText(text);
      await expect(page.getByTestId("ai-assistant-yolo-report")).toHaveCount(i);
      const report = page.waitForRequest("**/api/ai/workflow-assistant");
      turns[i].end(modelChunk('\n```heym-yolo\n{"action":"run"}\n```', true));
      const { execution_log } = (await report).postDataJSON() as { execution_log: ExecutionLogForAssistant };
      const dice = Number(execution_log.node_results[0].output.dice);
      expect(dice).toBeGreaterThanOrEqual(1);
      expect(dice).toBeLessThanOrEqual(6);
      rolls.push(dice);
    }

    await expect.poll(() => turns.length).toBe(6);
    const verified = page.getByText("Verified in 5 attempts");
    turns[5].write(modelChunk("Five rolls: "));
    await expect(answer).toHaveText("Five rolls:");
    await expect(answer).toBeVisible();
    await expect(input).toBeDisabled();
    turns[5].write(modelChunk(rolls.join(", ") + "\n```heym-yo"));
    await expect(answer).toHaveText(`Five rolls: ${rolls.join(", ")}`);
    await expect(verified).toBeHidden();
    turns[5].end(modelChunk('lo\n{"action":"done","summary":"Five rolls"}\n```', true));
    await expect(verified).toBeVisible();
    await expect(answer).toHaveText(`Five rolls: ${rolls.join(", ")}`);
    await expect(input).toBeEnabled();

    // Stopping a follow-up preserves its visible text and discards the unfinished command.
    await sendPrompt(page, "Roll again");
    await expect.poll(() => turns.length).toBe(7);
    turns[6].write(modelChunk("Rolling again.\n```heym-yo"));
    await expect(answer).toHaveText("Rolling again.");
    await page.locator(".ai-panel").getByTitle("Stop", { exact: true }).click();
    await expect(page.getByText("Stopped", { exact: true })).toBeVisible();
    await expect(answer).toHaveText("Rolling again.");
    await expect(page.getByTestId("ai-assistant-yolo-report")).toHaveCount(5);
  } finally {
    model.close();
    model.closeAllConnections();
    await deleteWorkflow(page, workflow.id);
    if (credentialId) await page.request.delete(`/api/credentials/${credentialId}`);
  }
});

test("YOLO mode builds, runs and verifies a workflow on the canvas", async ({ page }) => {
  const requests = await mockAssistantTurns(page, [BUILD_REPLY, DONE_REPLY]);
  const workflow = await createWorkflow(page, `YOLO Echo ${Date.now()}`);

  try {
    await openAssistant(page, workflow.id);
    const checkbox = page.getByTestId("ai-assistant-yolo-checkbox");
    await expect(checkbox).not.toBeChecked();
    const yoloInfo = page.getByTestId("ai-assistant-yolo-info");
    await expect(yoloInfo).toBeVisible();
    await yoloInfo.hover();
    await expect(page.getByRole("tooltip")).toContainText("Runs the workflow after each change");

    // Scoped to the panel's mode toggle: the node palette also has an "Agent" button.
    const modeToggle = page.locator(".mode-toggle");
    await modeToggle.getByRole("button", { name: "Ask", exact: true }).click();
    await expect(checkbox).toBeHidden();
    await modeToggle.getByRole("button", { name: "Agent", exact: true }).click();

    await checkbox.check();
    await sendPrompt(page);

    await expect(page.getByTestId("ai-assistant-yolo-inputs")).toBeVisible();
    await expect(page.getByTestId("ai-assistant-yolo-input-text")).toHaveValue("hello from yolo");
    await page.getByTestId("ai-assistant-yolo-inputs-run").click();

    const steps = page.getByTestId("ai-assistant-yolo-steps").first();
    await expect(steps.getByText("Running workflow · attempt 1/5")).toBeVisible({
      timeout: 60_000,
    });
    await expect(steps.getByText("Executing echo")).toBeVisible({ timeout: 60_000 });
    await expect(page.getByTestId("ai-assistant-yolo-report")).toContainText(
      "Attempt 1 result sent · success",
    );
    await expect(page.getByText("Verified in 1 attempt")).toBeVisible({ timeout: 60_000 });

    expect(requests).toHaveLength(2);
    expect(requests[0].yolo_mode).toBe(true);
    expect(requests[1].yolo_mode).toBe(true);
    expect(String(requests[1].message)).toContain("[YOLO run report] Attempt 1 of 5");
    const executionLog = requests[1].execution_log as { node_results?: unknown[] } | null;
    expect(executionLog?.node_results?.length ?? 0).toBeGreaterThan(0);
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});

test("Stop on the test inputs card ends the YOLO loop without a run", async ({ page }) => {
  const requests = await mockAssistantTurns(page, [BUILD_REPLY]);
  const workflow = await createWorkflow(page, `YOLO Stop ${Date.now()}`);

  try {
    await openAssistant(page, workflow.id);
    await page.getByTestId("ai-assistant-yolo-checkbox").check();
    await sendPrompt(page);

    await expect(page.getByTestId("ai-assistant-yolo-inputs")).toBeVisible();
    await page.getByTestId("ai-assistant-yolo-inputs-stop").click();

    const steps = page.getByTestId("ai-assistant-yolo-steps");
    await expect(steps.getByText("Stopped", { exact: true })).toBeVisible();
    await expect(page.getByTestId("ai-assistant-yolo-inputs-run")).toBeHidden();
    await expect(page.getByPlaceholder("What do you want to automate...")).toBeEnabled();
    expect(requests).toHaveLength(1);
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});

test("copies what a message shows, for both sides of the conversation", async ({
  page,
  context,
}) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await mockAssistantTurns(page, [BUILD_REPLY]);
  const workflow = await createWorkflow(page, `Assistant Copy ${Date.now()}`);
  const clipboard = (): Promise<string> =>
    page.evaluate(() => navigator.clipboard.readText());

  try {
    await openAssistant(page, workflow.id);
    await sendPrompt(page);

    const userBubble = page.locator(".ai-message.user").first();
    await userBubble.hover();
    await userBubble.getByRole("button", { name: "Copy message" }).click();
    await expect.poll(clipboard).toBe(PROMPT);

    const assistantBubble = page.locator(".ai-message.assistant").first();
    await expect(assistantBubble).toContainText("Here is an echo workflow.");
    await assistantBubble.hover();
    await assistantBubble.getByRole("button", { name: "Copy message" }).click();
    await expect.poll(clipboard).toContain("Here is an echo workflow.");
    const copied = await clipboard();
    expect(copied).toContain('"nodes"');
    expect(copied).not.toContain("heym-yolo");
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});

test("drags the message box taller, within its limits", async ({ page }) => {
  const workflow = await createWorkflow(page, `Assistant Resize ${Date.now()}`);

  try {
    await openAssistant(page, workflow.id);
    const input = page.getByPlaceholder("What do you want to automate...");
    const handle = page.getByTestId("ai-assistant-input-resize");
    const inputHeight = (): Promise<number> =>
      input.evaluate((element) => (element as HTMLElement).offsetHeight);
    const initial = await inputHeight();
    const viewport = page.viewportSize();
    if (!viewport) throw new Error("the page has no viewport");

    async function dragHandleTo(targetY: number): Promise<void> {
      const box = await handle.boundingBox();
      if (!box) throw new Error("the resize handle is not visible");
      const x = box.x + box.width / 2;
      await page.mouse.move(x, box.y + box.height / 2);
      await page.mouse.down();
      await page.mouse.move(x, targetY, { steps: 8 });
      await page.mouse.up();
    }

    const start = await handle.boundingBox();
    if (!start) throw new Error("the resize handle is not visible");
    await dragHandleTo(start.y + start.height / 2 - 120);
    await expect.poll(inputHeight).toBeGreaterThan(initial + 80);

    // Dragging to the top stops where the input area reaches 60% of the panel.
    await dragHandleTo(2);
    const panelHeight = await page
      .locator(".ai-panel")
      .evaluate((element) => (element as HTMLElement).clientHeight);
    const areaHeight = await page
      .locator(".ai-input")
      .evaluate((element) => (element as HTMLElement).offsetHeight);
    expect(areaHeight).toBeLessThanOrEqual(Math.floor(panelHeight * 0.6) + 1);

    // Dragging to the bottom stops at the default height.
    await dragHandleTo(viewport.height - 2);
    await expect.poll(inputHeight).toBe(initial);
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});
