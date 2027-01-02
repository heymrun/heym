import { once } from "node:events";
import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";

import { expect, test } from "@playwright/test";

import { createDataTable, deleteDataTable, expectOk, prepareAuthenticatedPage } from "./support";

const MODEL_ID = "once-model";
const JOB = "Add Ada to the guests";
const ASK = [
  "I will add Ada to your guest list.",
  "",
  "```heym-clarify",
  JSON.stringify({
    questions: [{
      id: "run_once",
      text: "How should I add Ada?",
      type: "single",
      options: ["Do it once", "Build a workflow I can keep"],
    }],
  }),
  "```",
].join("\n");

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
async function startModel(script: () => Reply[], seen: ModelRequest[]): Promise<{ server: Server; url: string }> {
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
          choices: [{ index: 0, message: { role: "assistant", content: "Guests" }, finish_reason: "stop" }],
        }));
        return;
      }
      seen.push(body);
      sendReply(response, script()[seen.length - 1] ?? "Nothing left to do.", seen.length);
    })();
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const address = server.address();
  if (!address || typeof address === "string") throw new Error("Missing test model port");
  return { server, url: `http://127.0.0.1:${address.port}/v1` };
}

test("Chat asks, does a one-time job once and leaves only its run in History", async ({ page }) => {
  await prepareAuthenticatedPage(page);
  const stamp = Date.now();
  const seen: ModelRequest[] = [];
  let tableId = "";
  let runOnce: ToolCall = { name: "run_once", args: {} };
  const leftovers = (): ToolCall => ({ name: "delete_leftovers", args: { item_ids: [tableId], suggested: true } });
  const { server, url } = await startModel(
    () => [
      // Trying it without having asked runs nothing.
      runOnce,
      ASK,
      runOnce,
      // A second run of a job that worked is refused.
      runOnce,
      leftovers(),
      "Ada is on the list.",
      { name: "delete_leftovers", args: { item_ids: [tableId], confirmed: true } },
      "Deleted the table.",
    ],
    seen,
  );
  let credentialId = "";
  let conversationId = "";
  try {
    const credential = await page.request.post("/api/credentials", {
      data: { type: "custom", name: `Once model ${stamp}`, config: { base_url: url, api_key: "test" } },
    });
    await expectOk(credential);
    credentialId = ((await credential.json()) as { id: string }).id;
    const conversation = await page.request.post("/api/chats", { data: { title: "Guests" } });
    await expectOk(conversation);
    conversationId = ((await conversation.json()) as { id: string }).id;
    // Made during the conversation, so Chat may offer to delete it again.
    const table = await createDataTable(page, `Guests ${stamp}`, [{ name: "name", type: "string" }]);
    tableId = table.id;
    runOnce = {
      name: "run_once",
      args: {
        workflow: {
          name: `${JOB} ${stamp}`,
          nodes: [
            { id: "in", type: "textInput", position: { x: 0, y: 0 }, data: { label: "guest", inputFields: [{ key: "name" }] } },
            {
              id: "add",
              type: "dataTable",
              position: { x: 300, y: 0 },
              data: { label: "addGuest", dataTableId: tableId, dataTableOperation: "insert", dataTableData: '{"name": "$guest.body.name"}' },
            },
          ],
          edges: [{ id: "e", source: "in", target: "add" }],
        },
        inputs: { name: "Ada" },
        expect: "Adds Ada to the table",
        data_table_choices: [{ table_id: tableId }],
      },
    };
    const names = async (): Promise<unknown[]> => {
      const rows = await page.request.get(`/api/data-tables/${tableId}/rows`);
      const body = await rows.json() as { rows?: { data: { name: string } }[] } | { data: { name: string } }[];
      return (Array.isArray(body) ? body : body.rows ?? []).map((row) => row.data.name);
    };

    await expectOk(await page.request.post(`/api/chats/${conversationId}/messages`, {
      data: { content: "Add Ada to my guest list", credential_id: credentialId, model: MODEL_ID, allow_build: true },
    }));
    await page.goto(`/chats/${conversationId}`);
    const question = page.getByRole("group", { name: "How should I add Ada?" });
    // A turn includes model calls, so a cold server needs more than the default wait.
    await expect(question).toBeVisible({ timeout: 30_000 });
    expect(await names()).toEqual([]);

    await question.getByRole("button", { name: "Do it once" }).click();
    await page.getByRole("button", { name: "Submit answers" }).click();
    await expect(page.getByText("Ada is on the list.")).toBeVisible({ timeout: 30_000 });
    expect(await names()).toEqual(["Ada"]);
    const workflows = await (await page.request.get("/api/workflows")).text();
    expect(workflows).not.toContain(`${JOB} ${stamp}`);

    const cleanup = page.getByRole("group", { name: /The one-time job is done/ });
    const tableOption = cleanup.getByRole("button", { name: `Guests ${stamp}` });
    await expect(tableOption).toContainText("data table");
    await tableOption.click();
    // The answered card above keeps its own button, disabled.
    await page.getByRole("button", { name: "Submit answers", disabled: false }).click();
    await expect(page.getByText("Deleted the table.")).toBeVisible({ timeout: 30_000 });
    expect((await page.request.get(`/api/data-tables/${tableId}`)).status()).toBe(404);

    await page.getByRole("button", { name: "History", exact: true }).click();
    const row = page.locator("[data-execution-id]").filter({ hasText: `${JOB} ${stamp}` });
    await expect(row).toHaveCount(1);
    await expect(row.getByTestId("run-history-one-time-badge")).toBeVisible();
    await expect(row).toHaveAttribute("title", "Click to select this run");
    await row.dblclick();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByText("addGuest").first()).toBeVisible();
    await expect(dialog.getByRole("button", { name: "Bring to Canvas" })).toHaveCount(0);
    await expect(page).toHaveURL(new RegExp(`/chats/${conversationId}`));
  } finally {
    // Deleting the conversation stops a reply that is still running.
    if (conversationId) await page.request.delete(`/api/chats/${conversationId}`);
    server.close();
    server.closeAllConnections();
    if (tableId) await deleteDataTable(page, tableId).catch(() => undefined);
    if (credentialId) await page.request.delete(`/api/credentials/${credentialId}`);
  }
});
