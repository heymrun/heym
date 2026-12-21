import { expect, test, type Page, type Route } from "@playwright/test";

import type { WorkflowEdge, WorkflowNode } from "../src/types/workflow";

import { createWorkflow, deleteWorkflow, prepareAuthenticatedPage } from "./support";

/** The canvas assistant changes parts of a workflow with change blocks; only its answers are stubbed. */

const CREDENTIAL_ID = "00000000-0000-4000-8000-00000000e2e1";
const MODEL_ID = "gpt-e2e";
const LONG_TEXT = Array.from({ length: 1500 }, (_, line) => `Rule ${line}: stay polite.`).join("\n");

interface Graph {
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
}

const GRAPH = {
  nodes: [
    { id: "request", type: "textInput", position: { x: 40, y: 60 }, data: { label: "request", inputFields: [{ key: "text" }] } },
    { id: "rules", type: "set", position: { x: 420, y: 310 }, data: { label: "rules", mappings: [{ key: "policy", value: LONG_TEXT }] } },
    { id: "echo", type: "output", position: { x: 800, y: 90 }, data: { label: "echo", message: "$request.text" } },
  ],
  edges: [
    { id: "e1", source: "request", target: "rules" },
    { id: "e2", source: "rules", target: "echo" },
  ],
};

const patch = (...changes: object[]): string => `\`\`\`heym-patch\n${JSON.stringify({ changes })}\n\`\`\``;

async function openAssistant(page: Page, workflowId: string, replies: string[]): Promise<Record<string, unknown>[]> {
  await page.route("**/api/credentials/llm", (route) =>
    route.fulfill({ json: [{ id: CREDENTIAL_ID, name: "E2E LLM", type: "openai", masked_value: null, header_key: null, created_at: "2026-01-01T00:00:00Z" }] }),
  );
  await page.route(`**/api/credentials/${CREDENTIAL_ID}/models`, (route) =>
    route.fulfill({ json: [{ id: MODEL_ID, name: MODEL_ID, is_reasoning: false, supports_batch: false }] }),
  );
  const requests: Record<string, unknown>[] = [];
  await page.route("**/api/ai/workflow-assistant", (route: Route) => {
    requests.push(route.request().postDataJSON() as Record<string, unknown>);
    const text = replies[Math.min(requests.length, replies.length) - 1];
    return route.fulfill({
      headers: { "content-type": "text/event-stream" },
      body: `data: ${JSON.stringify({ type: "content", text })}\n\ndata: ${JSON.stringify({ type: "done" })}\n\n`,
    });
  });
  await page.goto(`/workflows/${workflowId}`);
  await page.getByTitle("AI Assistant", { exact: true }).click();
  await expect(page.getByPlaceholder("What do you want to automate...")).toBeEnabled();
  return requests;
}

async function ask(page: Page, prompt: string): Promise<void> {
  const input = page.getByPlaceholder("What do you want to automate...");
  await input.fill(prompt);
  await input.press("Enter");
}

/** Save the canvas and read back what was stored. */
async function saved(page: Page, workflowId: string): Promise<Graph> {
  const stored = page.waitForResponse(
    (response) => response.request().method() === "PUT" && response.url().endsWith(`/api/workflows/${workflowId}`),
  );
  await page.keyboard.press("ControlOrMeta+s");
  expect((await stored).ok()).toBe(true);
  return (await (await page.request.get(`/api/workflows/${workflowId}`)).json()) as Graph;
}

async function seeded(page: Page, name: string): Promise<string> {
  const workflow = await createWorkflow(page, `${name} ${Date.now()}`);
  const response = await page.request.put(`/api/workflows/${workflow.id}`, { data: GRAPH });
  expect(response.ok()).toBe(true);
  return workflow.id;
}

const dataOf = (graph: Graph, id: string): Record<string, unknown> =>
  graph.nodes.find((node) => node.id === id)?.data as unknown as Record<string, unknown>;
const positions = (graph: Graph): unknown[] => graph.nodes.map((node) => [node.id, node.position]);

test.beforeEach(async ({ page }) => {
  await prepareAuthenticatedPage(page);
});

test("two change blocks edit two nodes and leave the layout and the rest alone", async ({ page }) => {
  const id = await seeded(page, "Assistant Patch");
  try {
    const before = (await (await page.request.get(`/api/workflows/${id}`)).json()) as Graph;
    await openAssistant(page, id, [
      [
        "I changed one rule and the reply.",
        patch({ op: "replace_text", id: "rules", field: "mappings.0.value", old_text: "Rule 700: stay polite.", new_text: "Rule 700: answer in Turkish." }),
        patch({ op: "update_node", id: "echo", set: { message: "$rules.policy" } }),
      ].join("\n\n"),
    ]);
    await ask(page, "Change rule 700");

    const bubble = page.locator(".ai-message.assistant");
    await expect(bubble.filter({ hasText: "2 changes applied" })).toContainText("Updated rules: mappings.0.value");
    await expect(bubble.first()).toHaveText(/I changed one rule and the reply\./);
    await expect(bubble.first()).not.toContainText("replace_text");

    const after = await saved(page, id);
    const value = (dataOf(after, "rules").mappings as { value: string }[])[0].value;
    expect(value).toBe(LONG_TEXT.replace("Rule 700: stay polite.", "Rule 700: answer in Turkish."));
    expect(dataOf(after, "echo").message).toBe("$rules.policy");
    expect(dataOf(after, "request")).toEqual(dataOf(before, "request"));
    expect(positions(after)).toEqual(positions(before));
    expect(after.edges.map((edge) => edge.id)).toEqual(["e1", "e2"]);
  } finally {
    await deleteWorkflow(page, id);
  }
});

test("an answer in words to a question is not shown as a failed build", async ({ page }) => {
  const id = await seeded(page, "Assistant Question");
  try {
    await openAssistant(page, id, ["It keeps 1500 rules and echoes the request."]);
    await ask(page, "What does this workflow do?");

    await expect(page.locator(".ai-message.assistant")).toContainText("It keeps 1500 rules");
    await expect(page.getByPlaceholder("What do you want to automate...")).toBeEnabled();
    await expect(page.getByText("Could not extract workflow from response")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Retry" })).toHaveCount(0);
  } finally {
    await deleteWorkflow(page, id);
  }
});

test("a change that does not fit leaves the canvas as it was and says why", async ({ page }) => {
  const id = await seeded(page, "Assistant Patch Refused");
  try {
    await openAssistant(page, id, [
      patch({ op: "update_node", id: "echo", set: { message: "changed" } }, { op: "remove_node", id: "ghost" }),
      patch({ op: "remove_node", id: "rules" }, { op: "add_edge", edge: { source: "request", target: "echo" } }),
    ]);
    await ask(page, "Drop the rules");

    await expect(page.getByText(/The changes were not applied\. Change 2 \(remove_node\): there is no node 'ghost'/)).toBeVisible();
    await page.getByRole("button", { name: "Retry" }).click();

    await expect(page.getByText("2 changes applied and tidied up")).toBeVisible();
    const after = await saved(page, id);
    expect(after.nodes.map((node) => node.id)).toEqual(["request", "echo"]);
    expect(after.edges.map((edge) => [edge.source, edge.target])).toEqual([["request", "echo"]]);
    expect(dataOf(after, "echo").message).toBe("$request.text");
  } finally {
    await deleteWorkflow(page, id);
  }
});

test("YOLO sends a change that does not fit back and tests the corrected workflow", async ({ page }) => {
  const id = await seeded(page, "Assistant Patch Yolo");
  const run = `\`\`\`heym-yolo\n${JSON.stringify({ action: "run", inputs: { text: "hello" }, expect: "The text in capitals" })}\n\`\`\``;
  try {
    const requests = await openAssistant(page, id, [
      `${patch({ op: "update_node", id: "ecko", set: { message: "x" } })}\n${run}`,
      `${patch({ op: "update_node", id: "echo", set: { message: "$request.text.toUpperCase()" } })}\n${run}`,
      `It works.\n\`\`\`heym-yolo\n${JSON.stringify({ action: "done", summary: "Capitals come back." })}\n\`\`\``,
    ]);
    await page.getByTestId("ai-assistant-yolo-checkbox").check();
    await ask(page, "Answer in capitals");

    await expect(page.getByText("The changes did not fit the workflow · asked for a correction")).toBeVisible();
    await page.getByTestId("ai-assistant-yolo-inputs-run").click();

    await expect(page.getByText("Verified in 1 attempt")).toBeVisible({ timeout: 30_000 });
    expect(String(requests[1].message)).toContain("there is no node 'ecko'");
    const log = JSON.stringify(requests[2].execution_log ?? requests[2]);
    expect(log).toContain("HELLO");
  } finally {
    await deleteWorkflow(page, id);
  }
});
