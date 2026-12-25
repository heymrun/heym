import { once } from "node:events";
import { createServer, type Server } from "node:http";

import { expect, test, type Page } from "@playwright/test";

import {
  createWorkflow,
  deleteCredential,
  deleteWorkflow,
  expectOk,
  prepareAuthenticatedPage,
  waitForHistoryEntry,
} from "./support";

const MODEL = "approval-model";
const START = {
  id: "start",
  type: "textInput",
  position: { x: 0, y: 100 },
  data: { label: "start", inputFields: [{ key: "text" }] },
};

function writer(credentialId = ""): Record<string, unknown> {
  return {
    id: "writer",
    type: "llm",
    position: { x: 280, y: 100 },
    data: {
      label: "writer",
      credentialId,
      model: MODEL,
      systemInstruction: "Write a reply.",
      userMessage: "$start.text",
    },
  };
}

function approval(data: Record<string, unknown>): Record<string, unknown> {
  return { id: "ask", type: "approval", position: { x: 560, y: 100 }, data: { label: "ask", ...data } };
}

/** A model that writes these texts one after the other and keeps what it was asked. */
async function startModel(texts: string[]): Promise<{ server: Server; url: string; asked: string[] }> {
  const asked: string[] = [];
  const server = createServer((request, response) => {
    const parts: Buffer[] = [];
    request.on("data", (part: Buffer) => parts.push(part));
    request.on("end", () => {
      response.writeHead(200, { "Content-Type": "application/json" });
      if (!request.url?.endsWith("/chat/completions")) {
        response.end(JSON.stringify({ data: [{ id: MODEL }] }));
        return;
      }
      asked.push(Buffer.concat(parts).toString());
      const message = { role: "assistant", content: texts[asked.length - 1] ?? "Nothing left." };
      response.end(JSON.stringify({
        id: `m${asked.length}`, object: "chat.completion", created: 0, model: MODEL,
        choices: [{ index: 0, message, finish_reason: "stop" }],
      }));
    });
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const address = server.address();
  if (!address || typeof address === "string") throw new Error("Missing test model port");
  return { server, url: `http://127.0.0.1:${address.port}/v1`, asked };
}

test.beforeEach(async ({ page }) => {
  await prepareAuthenticatedPage(page);
});

test("sets up what an approval step asks and who can answer", async ({ page }) => {
  const workflow = await createWorkflow(
    page,
    `Approval step ${Date.now()}`,
    [START, writer(), approval({})],
    [
      { id: "e1", source: "start", target: "writer" },
      { id: "e2", source: "writer", target: "ask" },
    ],
  );
  try {
    await page.goto(`/workflows/${workflow.id}`);
    const node = page.locator('.vue-flow__node[data-id="ask"]');
    for (const handle of ["output", "rejected", "hitl"]) {
      await expect(node.locator(`.vue-flow__handle[data-handleid="${handle}"]`)).toHaveCount(1);
    }
    await page.getByRole("button", { name: "Properties", exact: true }).click();
    await node.click();
    const panel = page.locator(".properties-panel");
    const field = (key: string) => panel.getByTestId(`approval-field-${key}`);

    await expect(field("message")).toBeVisible();
    await expect(field("approvalDraft")).toBeVisible();
    await panel.getByTestId("approval-reviser").locator("select").selectOption("writer");

    const kind = panel.getByTestId("approval-kind").locator("select");
    await kind.selectOption("choice");
    await expect(field("approvalDraft")).toHaveCount(0);
    await expect(panel.getByTestId("approval-reviser")).toHaveCount(0);
    await panel.getByRole("button", { name: "Add answer" }).click();
    await panel.getByLabel("Answer 1 label").fill("Berlin");

    await kind.selectOption("form");
    await panel.getByRole("button", { name: "Add field" }).click();
    await panel.getByLabel("Field 1 label").fill("Order number");

    await kind.selectOption("approval");
    await expect(panel.getByTestId("approval-reviser").locator("select")).toHaveValue("writer");

    await node.dblclick();
    await expect(page.getByRole("heading", { name: "ask – What Heym asks" })).toBeVisible();
    await expect(page.getByText("1 / 3", { exact: true })).toBeVisible();
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});

test("writes the text again after a change request and goes on once it is approved", async ({ page }) => {
  const { server, url, asked } = await startModel(["A long first draft", "A short second draft"]);
  const credential = await page.request.post("/api/credentials", {
    data: { type: "custom", name: `Approval model ${Date.now()}`, config: { base_url: url, api_key: "test" } },
  });
  await expectOk(credential);
  const { id: credentialId } = (await credential.json()) as { id: string };
  const step = (id: string, value: string): Record<string, unknown> => ({
    id,
    type: "set",
    position: { x: 860, y: id === "send" ? 0 : 200 },
    data: { label: id, mappings: [{ key: "text", value }] },
  });
  const workflow = await createWorkflow(
    page,
    `Approval run ${Date.now()}`,
    [
      START,
      writer(credentialId),
      approval({ message: "Send this reply?", approvalDraft: "$writer.text" }),
      step("send", "Sent: $ask.text"),
      step("stop", "Not sent"),
    ],
    [
      { id: "e1", source: "start", target: "writer" },
      { id: "e2", source: "writer", target: "ask" },
      { id: "e3", source: "ask", target: "send", sourceHandle: "output" },
      { id: "e4", source: "ask", target: "stop", sourceHandle: "rejected" },
    ],
  );
  try {
    await page.goto(`/workflows/${workflow.id}`);
    await page.getByRole("button", { name: "Run Workflow" }).click();

    const waiting = page.getByTestId("pending-review");
    await expect(waiting.getByText("Send this reply?")).toBeVisible({ timeout: 20_000 });
    await expect(waiting.getByText("A long first draft")).toBeVisible();

    // The header opens the review page in a new tab, whatever the log shows.
    const openPending = page.getByRole("button", { name: "Open the pending request in a new tab" });
    const [reviewPage] = await Promise.all([
      page.context().waitForEvent("page"),
      openPending.click(),
    ]);
    await expect(reviewPage).toHaveURL(/\/review\//);
    await expect(reviewPage.getByText("A long first draft")).toBeVisible();
    await reviewPage.close();

    await waiting.getByRole("button", { name: "Request changes" }).click();
    await waiting.getByLabel("What should change?").fill("Make it shorter");
    await waiting.getByRole("button", { name: "Send changes" }).click();

    await expect(waiting.getByText("A short second draft")).toBeVisible({ timeout: 20_000 });
    expect(asked).toHaveLength(2);
    expect(asked[1]).toContain("Make it shorter");
    await waiting.getByRole("button", { name: "Approve" }).click();

    const runId = await waitForHistoryEntry(page, workflow.id);
    await expect.poll(async () => {
      const run = await page.request.get(`/api/workflows/${workflow.id}/history/${runId}`);
      const { status, outputs } = (await run.json()) as { status: string; outputs: unknown };
      return { status, outputs };
    }, { timeout: 20_000 }).toEqual({
      status: "success",
      outputs: { send: { text: "Sent: A short second draft" } },
    });
    await expect(openPending).toHaveCount(0);
  } finally {
    await deleteWorkflow(page, workflow.id);
    await deleteCredential(page, credentialId);
    server.close();
    server.closeAllConnections();
  }
});

interface AskedReview {
  kind?: "approval" | "choice" | "form";
  [key: string]: unknown;
}

/** The review page over a mocked API. Returns the decisions the page sends. */
async function openReview(
  page: Page,
  question: AskedReview,
  decided: { status: number; json: unknown } = { status: 202, json: { request_id: "r1", status: "resolved" } },
): Promise<unknown[]> {
  const sent: unknown[] = [];
  await page.route("**/api/hitl/e2e-review**", async (route) => {
    if (route.request().method() === "POST") {
      sent.push(route.request().postDataJSON());
      await route.fulfill(decided);
      return;
    }
    await route.fulfill({
      json: {
        request_id: "r1",
        workflow_name: "Contract reply",
        agent_label: "ask",
        summary: "Send this reply?",
        original_draft_text: "Dear buyer",
        status: "pending",
        decision: null,
        edited_text: null,
        refusal_reason: null,
        resolved_output: {},
        expires_at: new Date(Date.now() + 60_000).toISOString(),
        resolved_at: null,
        question: {
          kind: "approval", message: "Send this reply?", options: [], fields: [],
          submit_label: "", can_request_changes: true, can_edit: true, ...question,
        },
      },
    });
  });
  await page.goto("/review/e2e-review");
  await expect(page.getByRole("heading", { name: "Contract reply" })).toBeVisible();
  return sent;
}

test("sends a review back for changes with a note", async ({ page }) => {
  const sent = await openReview(page, {});
  const ask = page.getByRole("button", { name: "Request changes" });
  await ask.click();
  const note = page.getByLabel("What should change?");
  await expect(note).toBeFocused();
  await expect(page.getByRole("button", { name: "Send changes" })).toBeDisabled();
  await note.fill("Mention the deadline");

  // Escape goes back to the button and keeps what was typed.
  await note.press("Escape");
  await expect(ask).toBeFocused();
  await ask.click();
  await expect(note).toHaveValue("Mention the deadline");
  await page.getByRole("button", { name: "Send changes" }).click();

  await expect(page.getByText(/Sent back for changes\./)).toBeVisible();
  expect(sent).toEqual([{ action: "changes", note: "Mention the deadline" }]);
});

test("approves a review with the reviewer's own version", async ({ page }) => {
  const sent = await openReview(page, {});
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  const send = page.getByRole("button", { name: "Save and approve" });
  await expect(send).toBeDisabled();
  await page.getByLabel("Your version").fill("Dear **customer**");
  await expect(page.locator("strong", { hasText: "customer" })).toBeVisible();
  await send.click();

  await expect(page.getByText(/Approved with your changes\./)).toBeVisible();
  expect(sent).toEqual([{ action: "edit", edited_text: "Dear **customer**" }]);
});

test("rejects a review, with a reason if there is one", async ({ page }) => {
  const sent = await openReview(page, {});
  await page.getByRole("button", { name: "Reject" }).click();
  await page.getByLabel("Why? (optional)").fill("Wrong price");
  await page.getByRole("button", { name: "Reject" }).click();

  await expect(page.getByText(/Rejected\./)).toBeVisible();
  expect(sent).toEqual([{ action: "refuse", refusal_reason: "Wrong price" }]);
});

test("answers a question with one of its answers", async ({ page }) => {
  const sent = await openReview(page, {
    kind: "choice",
    message: "Where should it go?",
    options: [
      { label: "Berlin", value: "berlin", style: "primary" },
      { label: "Hamburg", value: "hamburg", style: "" },
    ],
  });
  await expect(page.getByText("Where should it go?")).toBeVisible();
  await expect(page.getByRole("button", { name: "None of these" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve" })).toHaveCount(0);
  await page.getByRole("button", { name: "Hamburg" }).click();

  await expect(page.getByText(/Answer sent\./)).toBeVisible();
  expect(sent).toEqual([{ action: "answer", choice: "hamburg" }]);
});

test("fills in a form and keeps an unfinished one here", async ({ page }) => {
  const field = { type: "text", required: true, placeholder: "", options: [] };
  const sent = await openReview(page, {
    kind: "form",
    message: "Two details are missing.",
    fields: [
      { ...field, name: "order", label: "Order number" },
      { ...field, name: "team", label: "Team", type: "select", required: false, options: ["Sales", "Support"] },
    ],
  });
  await page.getByRole("button", { name: "Send answer" }).click();
  await expect(page.getByLabel("Order number")).toBeFocused();
  expect(sent).toEqual([]);
  await page.getByLabel("Order number").fill("PO-7");
  await page.getByLabel(/^Team/).selectOption("Support");
  await page.getByRole("button", { name: "Send answer" }).click();

  await expect(page.getByText(/Answer sent\./)).toBeVisible();
  expect(sent).toEqual([{ action: "answer", values: { order: "PO-7", team: "Support" } }]);
});

test("closes the review when somebody else was faster", async ({ page }) => {
  await openReview(page, {}, {
    status: 409,
    json: { detail: "Review request has already been resolved" },
  });
  await page.getByRole("button", { name: "Approve" }).click();

  await expect(page.getByRole("alert")).toHaveText("Review request has already been resolved");
  await expect(page.getByRole("button", { name: "Approve" })).toHaveCount(0);
});

test("asks a visitor to sign in when only named people may answer", async ({ page }) => {
  await page.route("**/api/hitl/e2e-review**", (route) =>
    route.fulfill({ status: 401, json: { detail: "Sign in to answer this request." } }),
  );
  await page.goto("/review/e2e-review");

  await expect(page.getByRole("alert")).toHaveText("Sign in to answer this request.");
  await expect(page.getByRole("link", { name: "Sign in" })).toHaveAttribute(
    "href",
    "/login?redirect=/review/e2e-review",
  );
});
