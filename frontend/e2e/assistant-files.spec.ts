import { expect, test, type Page, type Route } from "@playwright/test";

import { createWorkflow, deleteWorkflow, prepareAuthenticatedPage } from "./support";

/** Uploads go to the real Drive; only the assistant's answer is stubbed. */

const CREDENTIAL_ID = "00000000-0000-4000-8000-00000000e2f1";
const MODEL_ID = "gpt-e2e";
const PLACEHOLDER = "What do you want to automate...";

interface SentFile {
  name: string;
  kind: string;
  file_id?: string;
}

interface AssistantRequest {
  message: string;
  attachments?: SentFile[];
  conversation_history: Array<{ role: string; content: string; attachments?: SentFile[] }>;
}

const BUILD_REPLY = [
  "The file has two regions.",
  "```json",
  JSON.stringify({
    nodes: [
      {
        id: "request",
        type: "textInput",
        position: { x: 0, y: 0 },
        data: { label: "request", inputFields: [{ key: "region" }] },
      },
    ],
    edges: [],
  }),
  "```",
].join("\n");

function readingReply(text: string): string {
  return [
    {
      type: "tool_start",
      id: "c1",
      name: "inspect_file",
      label: 'Inspecting "sales.csv"...',
      args: { file: "sales.csv" },
    },
    {
      type: "tool_end",
      id: "c1",
      response_summary: "sales.csv · csv",
      elapsed_ms: 800,
      status: "success",
    },
    { type: "content", text },
    { type: "done" },
  ]
    .map((event) => `data: ${JSON.stringify(event)}\n\n`)
    .join("");
}

async function openAssistant(page: Page, workflowId: string, reply: string): Promise<AssistantRequest[]> {
  const requests: AssistantRequest[] = [];
  await page.route("**/api/credentials/llm", (route) =>
    route.fulfill({
      json: [
        {
          id: CREDENTIAL_ID,
          name: "E2E LLM",
          type: "openai",
          masked_value: null,
          header_key: null,
          created_at: "2026-01-01T00:00:00Z",
        },
      ],
    }),
  );
  await page.route(`**/api/credentials/${CREDENTIAL_ID}/models`, (route) =>
    route.fulfill({
      json: [{ id: MODEL_ID, name: MODEL_ID, is_reasoning: false, supports_batch: false }],
    }),
  );
  await page.route("**/api/ai/workflow-assistant", async (route: Route) => {
    requests.push(route.request().postDataJSON() as AssistantRequest);
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream" },
      body: readingReply(reply),
    });
  });
  await page.goto(`/workflows/${workflowId}`);
  await page.getByTitle("AI Assistant", { exact: true }).click();
  await expect(page.getByPlaceholder(PLACEHOLDER)).toBeEnabled();
  return requests;
}

test.beforeEach(async ({ page }) => {
  await prepareAuthenticatedPage(page);
});

test("a dropped file goes to Drive and stays with the conversation", async ({ page }) => {
  const workflow = await createWorkflow(page, `Assistant files ${Date.now()}`);
  try {
    const requests = await openAssistant(page, workflow.id, "It lists sales by region.");
    const panel = page.locator(".ai-panel");
    const transfer = await page.evaluateHandle(() => {
      const data = new DataTransfer();
      data.items.add(new File(["region,amount\nNorth,10\n"], "sales.csv", { type: "text/csv" }));
      return data;
    });

    await panel.dispatchEvent("dragover", { dataTransfer: transfer });
    await expect(page.getByTestId("ai-assistant-drop-overlay")).toBeVisible();
    await panel.dispatchEvent("drop", { dataTransfer: transfer });
    await expect(page.getByTestId("ai-assistant-drop-overlay")).toBeHidden();
    await expect(panel.getByTestId("chat-attachment-chips")).toContainText("sales.csv");

    await page.getByPlaceholder(PLACEHOLDER).fill("What is in it?");
    await panel.getByTitle("Send", { exact: true }).click();

    await expect(page.getByTestId("ai-assistant-message-files")).toHaveText("sales.csv");
    await expect(panel.getByTestId("chat-attachment-chips")).toBeHidden();
    await expect(page.getByTestId("ai-assistant-file-steps")).toContainText(
      'Inspecting "sales.csv"...',
    );
    await expect(panel.getByText("It lists sales by region.")).toBeVisible();
    const [sent] = requests[0].attachments ?? [];
    expect(sent).toMatchObject({ name: "sales.csv", kind: "file" });

    const stored = await page.request.get(`/api/files/${sent.file_id}/download`);
    expect(await stored.text()).toContain("North,10");

    await page.getByPlaceholder(PLACEHOLDER).fill("And the total?");
    await panel.getByTitle("Send", { exact: true }).click();
    await expect.poll(() => requests.length).toBe(2);
    expect(requests[1].attachments).toBeUndefined();
    expect(requests[1].conversation_history[0].attachments?.[0].file_id).toBe(sent.file_id);
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});

test("the button attaches files, and a file alone is a message", async ({ page }) => {
  const workflow = await createWorkflow(page, `Assistant files ${Date.now()}`);
  try {
    const requests = await openAssistant(page, workflow.id, BUILD_REPLY);
    const panel = page.locator(".ai-panel");
    const send = panel.getByTitle("Send", { exact: true });
    await expect(send).toBeDisabled();

    const chooser = page.waitForEvent("filechooser");
    await page.getByTestId("ai-assistant-attach").click();
    await (await chooser).setFiles([
      { name: "sales.csv", mimeType: "text/csv", buffer: Buffer.from("region\nNorth\nSouth\n") },
      { name: "skill.zip", mimeType: "application/zip", buffer: Buffer.from("PK") },
    ]);

    await expect(panel.getByRole("alert")).toContainText("skill.zip: Unsupported file type");
    await expect(panel.getByTestId("chat-attachment-chips")).toHaveText(/^\s*sales\.csv/);
    await expect(send).toBeEnabled();
    await send.click();

    // Reading a file does not get in the way of applying the workflow.
    await expect(page.locator(".vue-flow__node")).toHaveCount(1);
    expect(requests[0].message).toBe("");
    expect(requests[0].attachments).toHaveLength(1);
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});
