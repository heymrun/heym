import { expect, test, type Page } from "@playwright/test";

import { prepareAuthenticatedPage } from "./support";

const CONVERSATION_ID = "11111111-1111-4111-8111-111111111141";
const CREDENTIAL_ID = "22222222-2222-4222-8222-222222222241";
const LIVE_REPLY_ID = "33333333-3333-4333-8333-333333333341";
// 18:00 in Istanbul, so "today" and "yesterday" do not depend on when the suite runs.
const NOW = new Date("2026-11-29T15:00:00Z");

interface MockMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  created_at: string;
}

async function mockChat(
  page: Page,
  messages: MockMessage[],
  stream: Record<string, unknown>[] = [],
  savedAfterStream: MockMessage[] | null = null,
): Promise<void> {
  await page.clock.setFixedTime(NOW);
  await prepareAuthenticatedPage(page);
  const stamp = NOW.toISOString();
  let streamed = false;
  const conversation = {
    id: CONVERSATION_ID, title: "Quarterly summary", is_running: stream.length > 0,
    is_pinned: false, has_unread: false, created_at: stamp, updated_at: stamp,
    last_credential_id: CREDENTIAL_ID, last_model: "gpt-4o",
  };
  await page.route("**/api/credentials/llm", async (route) => {
    await route.fulfill({ json: [{ id: CREDENTIAL_ID, name: "Mock OpenAI", type: "openai", created_at: stamp }] });
  });
  await page.route(`**/api/credentials/${CREDENTIAL_ID}/models`, async (route) => {
    await route.fulfill({ json: [{ id: "gpt-4o", name: "GPT-4o", is_reasoning: false }] });
  });
  await page.route(/\/api\/chats(?:[/?]|$)/, async (route) => {
    const path = new URL(route.request().url()).pathname;
    const saved = streamed && savedAfterStream !== null;
    const current = saved ? { ...conversation, is_running: false } : conversation;
    if (path === "/api/chats") {
      await route.fulfill({ json: { conversations: [current] } });
    } else if (path === `/api/chats/${CONVERSATION_ID}`) {
      await route.fulfill({ json: { ...current, messages: saved ? savedAfterStream : messages, queued_messages: [] } });
    } else if (path.endsWith("/stream")) {
      streamed = true;
      await route.fulfill({
        headers: { "content-type": "text/event-stream" },
        body: [...stream, { type: "done" }].map((event) => `data: ${JSON.stringify(event)}\n\n`).join(""),
      });
    } else if (path.endsWith("/read")) {
      await route.fulfill({ status: 204 });
    } else if (path.endsWith("/context-summary")) {
      await route.fulfill({ json: { used: 0, limit: 128000, breakdown: {} } });
    } else {
      await route.fulfill({ json: { prompts: [] } });
    }
  });
}

test.use({ locale: "tr-TR", timezoneId: "Europe/Istanbul" });

test("shows each saved message's local time and how long the reply took", async ({ page }) => {
  await mockChat(page, [
    { id: "44444444-4444-4444-8444-444444444441", role: "user", content: "Yesterday's question", created_at: "2026-11-28T20:05:00Z" },
    { id: "44444444-4444-4444-8444-444444444442", role: "assistant", content: "Yesterday's answer", created_at: "2026-11-28T20:05:03.400Z" },
    { id: "44444444-4444-4444-8444-444444444443", role: "user", content: "Summarize Q3", created_at: "2026-11-29T11:32:00Z" },
    { id: "44444444-4444-4444-8444-444444444444", role: "assistant", content: "Q3 revenue grew 12%.", created_at: "2026-11-29T11:32:48Z" },
  ]);
  await page.goto(`/chats/${CONVERSATION_ID}`);

  const times = page.locator("#chat-messages-scroll").getByTestId("chat-message-time");
  await expect(times).toHaveText(["Dün 23:05", "Dün 23:05 · 3s", "14:32", "14:32 · 48s"]);
  await expect(times.nth(3).locator("time")).toHaveAttribute("datetime", "2026-11-29T11:32:48Z");
  await expect(times.nth(3).locator("time")).toHaveAttribute("title", /29 Kasım 2026/);
  // A question sits under its bubble on the right, a reply on the left.
  const timeX = async (index: number): Promise<number> =>
    (await times.nth(index).locator("time").boundingBox())!.x;
  expect(await timeX(2)).toBeGreaterThan(await timeX(3));
});

test("stamps a reply that arrives live with the time the server saved it", async ({ page }) => {
  await mockChat(
    page,
    [{ id: "55555555-5555-4555-8555-555555555541", role: "user", content: "Draft the email", created_at: "2026-11-29T11:40:00Z" }],
    [
      { type: "content", text: "Here is the draft.", message_id: LIVE_REPLY_ID },
      { type: "assistant_done", message_id: LIVE_REPLY_ID, created_at: "2026-11-29T11:40:12+00:00" },
    ],
  );
  await page.goto(`/chats/${CONVERSATION_ID}`);

  const thread = page.locator("#chat-messages-scroll");
  await expect(thread.getByText("Here is the draft.", { exact: true })).toBeVisible();
  await expect(thread.getByTestId("chat-message-time")).toHaveText(["14:40", "14:40 · 12s"]);
});

test("shows the saved time over the browser clock a cached live reply was stamped with", async ({ page }) => {
  const question: MockMessage = {
    id: "66666666-6666-4666-8666-666666666641", role: "user", content: "Draft the email", created_at: "2026-11-29T11:40:00Z",
  };
  // An older Heym sends no time with assistant_done, so the live reply takes the browser clock.
  await mockChat(
    page,
    [question],
    [
      { type: "content", text: "Here is the draft.", message_id: LIVE_REPLY_ID },
      { type: "assistant_done", message_id: LIVE_REPLY_ID },
    ],
    [question, { id: LIVE_REPLY_ID, role: "assistant", content: "Here is the draft.", created_at: "2026-11-29T11:40:12Z" }],
  );
  await page.goto(`/chats/${CONVERSATION_ID}`);
  const thread = page.locator("#chat-messages-scroll");
  await expect(thread.getByText("Here is the draft.", { exact: true })).toBeVisible();

  await page.reload();

  await expect(thread.getByTestId("chat-message-time")).toHaveText(["14:40", "14:40 · 12s"]);
});
