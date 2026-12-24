import { expect, test, type Page } from "@playwright/test";

import { prepareAuthenticatedPage } from "./support";

const CONVERSATION_ID = "11111111-1111-4111-8111-111111111171";
const CREDENTIAL_ID = "22222222-2222-4222-8222-222222222271";
const QUESTION_ID = "33333333-3333-4333-8333-333333333371";
const REPLY_ID = "44444444-4444-4444-8444-444444444471";
const LIVE_ID = "55555555-5555-4555-8555-555555555571";
const FOLLOW_UP_ID = "66666666-6666-4666-8666-666666666671";
const STAMP = "2026-12-08T10:00:00Z";
const RAN = 'Running workflow "Weekly report"';
const FIRST = "Sent the weekly report to 12 people.";
const SECOND = "The report already went out on Monday; open rates follow tomorrow.";
const SUGGESTION = "Show who opened the report";
const TITLE = "Weekly report";

interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  created_at: string;
  tool_calls?: Record<string, unknown>[];
  version?: number | null;
  version_count?: number | null;
  taken_actions?: string[] | null;
  next_prompt?: string | null;
}

interface Calls {
  regenerate: Record<string, unknown>[];
  version: Record<string, unknown>[];
  suggestion: Record<string, unknown>[];
  sent: Record<string, unknown>[];
}

const question: Message = { id: QUESTION_ID, role: "user", content: "Send the weekly report", created_at: STAMP };
const firstReply: Message = {
  id: REPLY_ID,
  role: "assistant",
  content: FIRST,
  created_at: "2026-12-08T10:00:20Z",
  tool_calls: [{ id: "c1", name: "execute_workflow", label: `${RAN}...`, args: {}, status: "success", response_summary: "Sent 12 emails" }],
  taken_actions: [RAN],
  // Asked already, with no follow-up, so opening the chat offers nothing.
  next_prompt: "",
};

/** Heym's chat API for one conversation; `stream` returns the events of the next turn. */
async function mockChat(page: Page, messages: Message[], title = TITLE): Promise<Calls> {
  await prepareAuthenticatedPage(page);
  const calls: Calls = { regenerate: [], version: [], suggestion: [], sent: [] };
  let thread = [...messages];
  let running = false;
  let nextStream: Record<string, unknown>[] = [];
  const conversation = (): Record<string, unknown> => ({
    id: CONVERSATION_ID, title, source: "chat", is_running: running,
    is_pinned: false, has_unread: false, created_at: STAMP, updated_at: STAMP,
    last_credential_id: CREDENTIAL_ID, last_model: "gpt-4o",
  });
  await page.route("**/api/credentials/llm", async (route) => {
    await route.fulfill({ json: [{ id: CREDENTIAL_ID, name: "Mock OpenAI", type: "openai", created_at: STAMP }] });
  });
  await page.route(`**/api/credentials/${CREDENTIAL_ID}/models`, async (route) => {
    await route.fulfill({ json: [{ id: "gpt-4o", name: "GPT-4o", is_reasoning: false }] });
  });
  await page.route(/\/api\/chats(?:[/?]|$)/, async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const base = `/api/chats/${CONVERSATION_ID}`;
    if (path === "/api/chats") {
      await route.fulfill({ json: { conversations: [conversation()] } });
    } else if (path === base) {
      await route.fulfill({ json: { ...conversation(), messages: thread, queued_messages: [] } });
    } else if (path === `${base}/messages/${REPLY_ID}/regenerate`) {
      calls.regenerate.push(request.postDataJSON());
      running = true;
      const second: Message = { ...firstReply, content: SECOND, tool_calls: undefined, version: 2, version_count: 2, created_at: "2026-12-08T10:05:00Z" };
      nextStream = [
        { type: "content", text: SECOND, message_id: REPLY_ID },
        { type: "assistant_done", message_id: REPLY_ID, created_at: second.created_at, version: 2, version_count: 2, taken_actions: [RAN] },
      ];
      thread = [question, second];
      await route.fulfill({ status: 202, json: { conversation_id: CONVERSATION_ID, message_id: REPLY_ID, status: "started" } });
    } else if (path === `${base}/messages/${REPLY_ID}/version`) {
      const body = request.postDataJSON() as { version: number };
      calls.version.push(body);
      const shown = body.version === 1
        ? { ...firstReply, version: 1, version_count: 2 }
        : { ...firstReply, content: SECOND, tool_calls: undefined, version: 2, version_count: 2 };
      thread = [question, shown];
      await route.fulfill({ json: shown });
    } else if (path === `${base}/suggestion`) {
      calls.suggestion.push(request.postDataJSON());
      const last = thread[thread.length - 1];
      await route.fulfill({ json: { suggestion: SUGGESTION, message_id: last.id } });
    } else if (path === `${base}/messages`) {
      const body = request.postDataJSON() as Record<string, unknown>;
      calls.sent.push(body);
      running = true;
      const id = calls.sent.length === 1 ? LIVE_ID : FOLLOW_UP_ID;
      const userMessage = { id: `${id.slice(0, -2)}99`, role: "user", content: body.content, created_at: STAMP };
      const answer = { id, role: "assistant", content: "Two people opened it.", created_at: "2026-12-08T10:10:00Z" };
      nextStream = [
        { type: "content", text: answer.content, message_id: id },
        { type: "assistant_done", message_id: id, created_at: answer.created_at, taken_actions: [] },
      ];
      thread = [...thread, userMessage as Message, answer as Message];
      await route.fulfill({ status: 202, json: { conversation_id: CONVERSATION_ID, status: "started", user_message: userMessage, queued_message: null } });
    } else if (path.endsWith("/stream")) {
      const events = nextStream;
      nextStream = [];
      running = false;
      await route.fulfill({
        headers: { "content-type": "text/event-stream" },
        body: [...events, { type: "done" }].map((event) => `data: ${JSON.stringify(event)}\n\n`).join(""),
      });
    } else if (path.endsWith("/read")) {
      await route.fulfill({ status: 204 });
    } else if (path.endsWith("/context-summary")) {
      await route.fulfill({ json: { used: 0, limit: 128000, breakdown: {} } });
    } else {
      await route.fulfill({ json: { prompts: [] } });
    }
  });
  return calls;
}

test("Regenerate lists what the reply already did, answers again and switches versions", async ({ page }) => {
  const calls = await mockChat(page, [question, firstReply]);
  await page.goto(`/chats/${CONVERSATION_ID}`);
  const thread = page.locator("#chat-messages-scroll");
  await expect(thread.getByText(FIRST, { exact: true })).toBeVisible();

  await thread.getByRole("button", { name: "Regenerate reply" }).click();
  const confirm = page.getByRole("dialog", { name: "Regenerate this reply?" });
  await expect(confirm).toContainText(RAN);
  await expect(confirm).toContainText("The new answer will not run them again");
  await confirm.getByRole("button", { name: "Cancel" }).click();
  expect(calls.regenerate).toEqual([]);

  await thread.getByRole("button", { name: "Regenerate reply" }).click();
  await page.getByRole("dialog", { name: "Regenerate this reply?" }).getByRole("button", { name: "Regenerate", exact: true }).click();

  await expect(thread.getByText(SECOND, { exact: true })).toBeVisible();
  await expect(thread.getByText(FIRST, { exact: true })).toHaveCount(0);
  await expect(thread.getByTestId("chat-reply-version")).toHaveText("2 / 2");
  expect(calls.regenerate).toEqual([
    { credential_id: CREDENTIAL_ID, model: "gpt-4o", allow_build: true, browser_approval: true, browser_input: true },
  ]);

  await thread.getByRole("button", { name: "Previous version" }).click();
  await expect(thread.getByText(FIRST, { exact: true })).toBeVisible();
  await expect(thread.getByTestId("chat-reply-version")).toHaveText("1 / 2");
  expect(calls.version).toEqual([{ version: 1 }]);
  await expect(thread.getByRole("button", { name: "Previous version" })).toBeDisabled();
});

test("a reply that only answered regenerates without asking", async ({ page }) => {
  const calls = await mockChat(page, [question, { ...firstReply, tool_calls: undefined, taken_actions: [] }]);
  await page.goto(`/chats/${CONVERSATION_ID}`);
  const thread = page.locator("#chat-messages-scroll");

  await thread.getByRole("button", { name: "Regenerate reply" }).click();

  await expect(thread.getByText(SECOND, { exact: true })).toBeVisible();
  await expect(page.getByRole("dialog", { name: "Regenerate this reply?" })).toHaveCount(0);
  expect(calls.regenerate).toHaveLength(1);
});

test("a finished reply suggests the next message: Tab takes it, Enter sends the edit", async ({ page }) => {
  const calls = await mockChat(page, [question, { ...firstReply, tool_calls: undefined, taken_actions: [] }]);
  await page.goto(`/chats/${CONVERSATION_ID}`);
  const input = page.getByPlaceholder("Type a message...");
  await input.fill("Did anyone open it?");
  await input.press("Enter");

  const ghost = page.getByTestId("chat-next-prompt");
  await expect(ghost).toContainText(SUGGESTION);
  const field = page.locator("textarea.chat-input");
  await expect(field).toHaveValue("");
  expect(calls.suggestion).toEqual([{ credential_id: CREDENTIAL_ID, model: "gpt-4o" }]);

  await field.press("Tab");
  await expect(field).toHaveValue(SUGGESTION);
  await expect(field).toBeFocused();
  await expect(ghost).toHaveCount(0);
  await field.pressSequentially(" today");
  await field.press("Enter");

  await expect.poll(() => calls.sent.length).toBe(2);
  expect(calls.sent[1].content).toBe(`${SUGGESTION} today`);
});

test("Escape dismisses the suggestion and typing something else hides it", async ({ page }) => {
  const calls = await mockChat(page, [question, { ...firstReply, tool_calls: undefined, taken_actions: [] }]);
  await page.goto(`/chats/${CONVERSATION_ID}`);
  const field = page.locator("textarea.chat-input");
  await field.fill("Did anyone open it?");
  await field.press("Enter");
  const ghost = page.getByTestId("chat-next-prompt");
  await expect(ghost).toContainText(SUGGESTION);

  await field.pressSequentially("show who");
  await expect(ghost).toContainText(" opened the report");
  await field.fill("Delete it");
  await expect(ghost).toHaveCount(0);
  await field.fill("");
  await expect(ghost).toContainText(SUGGESTION);

  await field.press("Escape");
  await expect(ghost).toHaveCount(0);
  await expect(field).toHaveValue("");
  expect(calls.sent).toHaveLength(1);
});

test("an opened chat shows the suggestion Heym kept on a reply that finished in the background", async ({ page }) => {
  const calls = await mockChat(page, [question, { ...firstReply, next_prompt: "Bu raporu kimlerin açtığını göster" }]);
  await page.goto(`/chats/${CONVERSATION_ID}`);

  await expect(page.getByTestId("chat-next-prompt")).toContainText("Bu raporu kimlerin açtığını göster");
  expect(calls.suggestion).toEqual([]);
});

test("an opened chat whose last reply has no suggestion yet asks for one", async ({ page }) => {
  const calls = await mockChat(page, [question, { ...firstReply, next_prompt: null }]);
  await page.goto(`/chats/${CONVERSATION_ID}`);

  await expect(page.getByTestId("chat-next-prompt")).toContainText(SUGGESTION);
  expect(calls.suggestion).toEqual([{ credential_id: CREDENTIAL_ID, model: "gpt-4o" }]);
});

test("Regenerate sits on the reply's time line in the same size, and Tab lines up with the text", async ({ page }, testInfo) => {
  await mockChat(page, [question, { ...firstReply, next_prompt: SUGGESTION }]);
  await page.goto(`/chats/${CONVERSATION_ID}`);
  const thread = page.locator("#chat-messages-scroll");
  const time = thread.getByTestId("chat-message-time").last();
  const regenerate = thread.getByRole("button", { name: "Regenerate reply" });
  await expect(regenerate).toBeVisible();

  const timeBox = (await time.boundingBox())!;
  const regenerateBox = (await regenerate.boundingBox())!;
  expect(Math.abs(timeBox.y + timeBox.height / 2 - (regenerateBox.y + regenerateBox.height / 2))).toBeLessThan(2);
  expect(regenerateBox.x).toBeGreaterThan(timeBox.x + timeBox.width - 1);
  const sizes = await Promise.all([time, regenerate].map((item) => item.evaluate((node) => getComputedStyle(node).fontSize)));
  expect(sizes[0]).toBe(sizes[1]);

  const ghost = page.getByTestId("chat-next-prompt");
  await expect(ghost).toContainText(SUGGESTION);
  const text = (await ghost.locator("span").nth(1).boundingBox())!;
  const tab = (await ghost.getByRole("button", { name: "Tab", includeHidden: true }).boundingBox())!;
  expect(Math.abs(text.y + text.height / 2 - (tab.y + tab.height / 2))).toBeLessThan(2.5);
  await page.locator(".chat-input").screenshot({ path: testInfo.outputPath("heym-next-prompt-tab.png") });
  await time.locator("..").screenshot({ path: testInfo.outputPath("heym-regenerate-time-line.png") });
});

test("hovering a chat in the list slides a long title to its end and back", async ({ page }) => {
  const long = "Send the weekly sales report to the regional managers and the finance team every Monday";
  await mockChat(page, [question, firstReply], long);
  await page.goto(`/chats/${CONVERSATION_ID}`);
  const row = page.getByTestId(`chat-list-item-${CONVERSATION_ID}`);
  const text = row.locator(".chat-title-marquee-text");
  await expect(text).toHaveText(long);
  await expect(row.locator(".chat-title-marquee")).toHaveAttribute("data-overflow", "");
  const still = await text.evaluate((node) => getComputedStyle(node).animationName);
  expect(still).toBe("none");

  await row.hover();
  await expect.poll(() => text.evaluate((node) => getComputedStyle(node).animationName)).toBe("chat-title-marquee");
  await expect.poll(() => text.evaluate((node) => new DOMMatrix(getComputedStyle(node).transform).m41), { timeout: 8000 }).toBeLessThan(-20);
});
