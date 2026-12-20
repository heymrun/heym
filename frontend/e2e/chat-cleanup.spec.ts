import { once } from "node:events";
import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";

import { expect, test, type Page } from "@playwright/test";

import { createWorkflow, deleteWorkflow, expectOk, prepareAuthenticatedPage } from "./support";

const MODEL_ID = "cleanup-model";
const QUESTION = "Which test copies should go? Weekly report stays. This cannot be undone.";

interface ModelRequest {
  tools?: unknown[];
  messages: { role: string; content: string }[];
}

interface ToolCall {
  name: string;
  args: Record<string, unknown>;
}

type Reply = ToolCall | string;

async function readBody(request: IncomingMessage): Promise<ModelRequest> {
  const parts: Buffer[] = [];
  for await (const part of request) parts.push(part as Buffer);
  return JSON.parse(Buffer.concat(parts).toString() || "{}") as ModelRequest;
}

function sendReply(response: ServerResponse, reply: Reply, id: number): void {
  const delta = typeof reply === "string"
    ? { role: "assistant", content: reply }
    : {
        role: "assistant",
        tool_calls: [{
          index: 0,
          id: `call_${id}`,
          type: "function",
          function: { name: reply.name, arguments: JSON.stringify(reply.args) },
        }],
      };
  const chunk = {
    id: `c${id}`,
    object: "chat.completion.chunk",
    created: 0,
    model: MODEL_ID,
    choices: [{ index: 0, delta, finish_reason: typeof reply === "string" ? "stop" : "tool_calls" }],
  };
  response.writeHead(200, { "Content-Type": "text/event-stream" });
  response.end(`data: ${JSON.stringify(chunk)}\n\ndata: [DONE]\n\n`);
}

/** A model that answers the chat's tool rounds from a script; titles and suggestions get a fixed text. */
async function startModel(script: Reply[], seen: ModelRequest[]): Promise<{ server: Server; url: string }> {
  const server = createServer((request, response) => {
    void (async () => {
      const body = await readBody(request);
      if (!request.url?.endsWith("/chat/completions")) {
        response.writeHead(200, { "Content-Type": "application/json" });
        response.end(JSON.stringify({ data: [{ id: MODEL_ID }] }));
        return;
      }
      if (!body.tools?.length) {
        response.writeHead(200, { "Content-Type": "application/json" });
        response.end(JSON.stringify({
          id: "t", object: "chat.completion", created: 0, model: MODEL_ID,
          choices: [{ index: 0, message: { role: "assistant", content: "Cleanup" }, finish_reason: "stop" }],
        }));
        return;
      }
      seen.push(body);
      sendReply(response, script[seen.length - 1] ?? "Nothing left to do.", seen.length);
    })();
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const address = server.address();
  if (!address || typeof address === "string") throw new Error("Missing test model port");
  return { server, url: `http://127.0.0.1:${address.port}/v1` };
}

async function exists(page: Page, workflowId: string): Promise<boolean> {
  return (await page.request.get(`/api/workflows/${workflowId}`)).ok();
}

test("Chat asks before deleting copies and deletes only the ticked one", async ({ page }) => {
  await prepareAuthenticatedPage(page);
  const stamp = Date.now();
  const kept = await createWorkflow(page, `Weekly report ${stamp}`);
  const testCopy = await createWorkflow(page, `Weekly report ${stamp} (test)`);
  const oldCopy = await createWorkflow(page, `Weekly report ${stamp} (old)`);
  const seen: ModelRequest[] = [];
  const copies = { workflow_ids: [testCopy.id, oldCopy.id] };
  const { server, url } = await startModel(
    [
      // Saying "confirmed" without having asked still only asks.
      { name: "delete_workflows", args: { ...copies, question: QUESTION, confirmed: true } },
      "I found two test copies.",
      { name: "delete_workflows", args: { workflow_ids: [testCopy.id], confirmed: true } },
      "Deleted the test copy.",
    ],
    seen,
  );
  let credentialId = "";
  let conversationId = "";
  try {
    const credential = await page.request.post("/api/credentials", {
      data: { type: "custom", name: `Cleanup model ${stamp}`, config: { base_url: url, api_key: "test" } },
    });
    await expectOk(credential);
    credentialId = ((await credential.json()) as { id: string }).id;
    const conversation = await page.request.post("/api/chats", { data: { title: "Cleanup" } });
    await expectOk(conversation);
    conversationId = ((await conversation.json()) as { id: string }).id;
    await expectOk(await page.request.post(`/api/chats/${conversationId}/messages`, {
      data: {
        content: "Delete the test copies of the weekly report",
        credential_id: credentialId,
        model: MODEL_ID,
        allow_build: true,
      },
    }));

    await page.goto(`/chats/${conversationId}`);
    const question = page.getByRole("group", { name: QUESTION });
    // A turn includes model calls, so a cold server needs more than the default wait.
    await expect(question).toBeVisible({ timeout: 30_000 });
    const testOption = question.getByRole("button", { name: testCopy.name });
    await expect(testOption).toContainText("updated");
    await expect(question.getByRole("button", { name: oldCopy.name })).toBeVisible();
    await expect(question.getByRole("button", { name: "Keep all of them" })).toBeVisible();
    expect(await exists(page, testCopy.id)).toBe(true);

    await testOption.click();
    await page.getByRole("button", { name: "Submit answers" }).click();

    await expect(page.getByText("Deleted the test copy.")).toBeVisible({ timeout: 30_000 });
    expect(await exists(page, testCopy.id)).toBe(false);
    expect(await exists(page, oldCopy.id)).toBe(true);
    expect(await exists(page, kept.id)).toBe(true);
    const system = seen[2].messages[0].content;
    expect(system).toContain("## Waiting for the user's answer");
    expect(system).toContain(testCopy.id);
  } finally {
    // Deleting the conversation stops a reply that is still running.
    if (conversationId) await page.request.delete(`/api/chats/${conversationId}`);
    server.close();
    server.closeAllConnections();
    for (const workflow of [kept, testCopy, oldCopy]) await deleteWorkflow(page, workflow.id);
    if (credentialId) await page.request.delete(`/api/credentials/${credentialId}`);
  }
});
