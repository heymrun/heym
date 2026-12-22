import { expect, test, type Locator, type Page } from "@playwright/test";

import { prepareAuthenticatedPage } from "./support";

const EMPTY_ID = "11111111-1111-4111-8111-111111111161";
const LONG_ID = "11111111-1111-4111-8111-111111111162";
const CREATED_ID = "11111111-1111-4111-8111-111111111163";
const CREDENTIAL_ID = "22222222-2222-4222-8222-222222222261";
const STAMP = "2026-12-22T09:00:00Z";
const PROMPTS = [
  "List my workflows",
  "Show recent runs",
  "Show analytics today",
  "What's on my schedule?",
  "Which runs failed this week?",
  "Show my global variables",
];

const summary = (id: string, title: string): Record<string, unknown> => ({
  id, title, is_running: false, is_pinned: false, has_unread: false,
  created_at: STAMP, updated_at: STAMP, last_credential_id: CREDENTIAL_ID, last_model: "gpt-4o",
});

const longThread = Array.from({ length: 24 }, (_, index) => ({
  id: `33333333-3333-4333-8333-3333333333${String(index + 10)}`,
  role: index % 2 === 0 ? "user" : "assistant",
  content: `Message number ${index + 1}`,
  created_at: STAMP,
}));

async function mockChats(page: Page): Promise<void> {
  await prepareAuthenticatedPage(page);
  const empty = summary(EMPTY_ID, "Empty chat");
  const long = summary(LONG_ID, "Long chat");
  const created = summary(CREATED_ID, "New Chat");
  await page.route("**/api/credentials/llm", (route) =>
    route.fulfill({ json: [{ id: CREDENTIAL_ID, name: "Mock OpenAI", type: "openai", created_at: STAMP }] }));
  await page.route(`**/api/credentials/${CREDENTIAL_ID}/models`, (route) =>
    route.fulfill({ json: [{ id: "gpt-4o", name: "GPT-4o", is_reasoning: false }] }));
  await page.route(/\/api\/chats(?:[/?]|$)/, async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/chats" && route.request().method() === "POST") await route.fulfill({ json: created });
    else if (path === "/api/chats") await route.fulfill({ json: { conversations: [empty, long] } });
    else if (path === `/api/chats/${EMPTY_ID}`) await route.fulfill({ json: { ...empty, messages: [], queued_messages: [] } });
    else if (path === `/api/chats/${CREATED_ID}`) await route.fulfill({ json: { ...created, messages: [], queued_messages: [] } });
    else if (path === `/api/chats/${LONG_ID}`) await route.fulfill({ json: { ...long, messages: longThread, queued_messages: [] } });
    else if (path.endsWith("/read")) await route.fulfill({ status: 204 });
    else if (path.endsWith("/context-summary")) await route.fulfill({ json: { used: 0, limit: 128000, breakdown: {} } });
    else if (path.endsWith("/suggestion")) await route.fulfill({ json: { suggestion: null } });
    else await route.fulfill({ json: { prompts: PROMPTS } });
  });
}

/** The welcome screen is taller than the list, and the list stays at its top once it is drawn. */
async function expectWelcomeAtTop(page: Page, thread: Locator): Promise<void> {
  await expect(thread.getByText(PROMPTS[PROMPTS.length - 1])).toBeAttached();
  await expect(page.getByTestId("chat-scroll-down")).toBeVisible();
  // Prompts and fonts that arrive late resize the list, so look again after they settled.
  await page.waitForTimeout(500);
  expect(await thread.evaluate((element) => element.scrollHeight - element.clientHeight)).toBeGreaterThan(48);
  expect(await thread.evaluate((element) => element.scrollTop)).toBe(0);
  await expect(thread.getByText("Ask to run a workflow, list workflows")).toBeInViewport();
}

const leftBelow = (thread: Locator): Promise<number> =>
  thread.evaluate((element) => Math.round(element.scrollHeight - element.scrollTop - element.clientHeight));

for (const [name, viewport] of [
  ["a short laptop window", { width: 1024, height: 520 }],
  ["a phone", { width: 375, height: 560 }],
] as const) {
  test(`a new chat opens at the top of its welcome screen on ${name}`, async ({ page }, testInfo) => {
    await page.setViewportSize(viewport);
    await mockChats(page);
    await page.goto(`/chats/${EMPTY_ID}`);

    const thread = page.locator("#chat-messages-scroll");
    await expectWelcomeAtTop(page, thread);
    await page.screenshot({ path: testInfo.outputPath("chat-welcome.png") });

    // The arrow still brings the reader to the prompts below.
    await page.getByTestId("chat-scroll-down").click();
    await expect.poll(() => leftBelow(thread)).toBeLessThanOrEqual(2);
    await expect(page.getByTestId("chat-scroll-down")).toBeHidden();
  });
}

test("New Chat opens at its top from the end of a long conversation, which still opens at its end", async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 520 });
  await mockChats(page);
  await page.goto(`/chats/${LONG_ID}`);

  const thread = page.locator("#chat-messages-scroll");
  await expect(thread.getByText("Message number 24")).toBeInViewport();
  await expect.poll(() => leftBelow(thread)).toBeLessThanOrEqual(2);

  await page.getByRole("button", { name: "New chat", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/chats/${CREATED_ID}$`));
  await expectWelcomeAtTop(page, thread);

  await page.getByTestId(`chat-list-item-${LONG_ID}`).click();
  await expect(thread.getByText("Message number 24")).toBeInViewport();
  await expect.poll(() => leftBelow(thread)).toBeLessThanOrEqual(2);
});
