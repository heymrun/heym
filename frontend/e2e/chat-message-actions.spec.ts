import { expect, test, type Locator, type Page } from "@playwright/test";

import { prepareAuthenticatedPage } from "./support";

const CONVERSATION_ID = "11111111-1111-4111-8111-111111111151";
const CREDENTIAL_ID = "22222222-2222-4222-8222-222222222251";
const CODE = 'SELECT customer, SUM(total) AS revenue\nFROM orders\nGROUP BY customer;';
const REPLY = `Here is the query:\n\n\`\`\`sql\n${CODE}\n\`\`\`\n\nAnd the command that runs it:\n\n\`\`\`bash\npsql -f revenue.sql\n\`\`\`\n\nIt lists every customer with the revenue of all their orders, so the largest accounts are easy to find and to compare with last quarter.`;
const QUESTION = "Write a query that sums the revenue per customer, and show me how I run it from the terminal on my own machine without opening a database client first, please.";

async function openChat(page: Page): Promise<Locator> {
  await prepareAuthenticatedPage(page);
  const stamp = "2026-12-18T09:00:00Z";
  const conversation = {
    id: CONVERSATION_ID, title: "Revenue query", is_running: false, is_pinned: false, has_unread: false,
    created_at: stamp, updated_at: stamp, last_credential_id: CREDENTIAL_ID, last_model: "gpt-4o",
  };
  const messages = [
    { id: "33333333-3333-4333-8333-333333333351", role: "user", content: QUESTION, created_at: stamp },
    { id: "33333333-3333-4333-8333-333333333352", role: "assistant", content: REPLY, created_at: "2026-12-18T09:00:12Z" },
  ];
  await page.route("**/api/credentials/llm", (route) =>
    route.fulfill({ json: [{ id: CREDENTIAL_ID, name: "Mock OpenAI", type: "openai", created_at: stamp }] }));
  await page.route(`**/api/credentials/${CREDENTIAL_ID}/models`, (route) =>
    route.fulfill({ json: [{ id: "gpt-4o", name: "GPT-4o", is_reasoning: false }] }));
  await page.route(/\/api\/chats(?:[/?]|$)/, async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/chats") await route.fulfill({ json: { conversations: [conversation] } });
    else if (path === `/api/chats/${CONVERSATION_ID}`) await route.fulfill({ json: { ...conversation, messages, queued_messages: [] } });
    else if (path.endsWith("/read")) await route.fulfill({ status: 204 });
    else if (path.endsWith("/context-summary")) await route.fulfill({ json: { used: 0, limit: 128000, breakdown: {} } });
    else if (path.endsWith("/suggestion")) await route.fulfill({ json: { suggestion: null } });
    else await route.fulfill({ json: { prompts: [] } });
  });
  await page.goto(`/chats/${CONVERSATION_ID}`);
  const thread = page.locator("#chat-messages-scroll");
  await expect(thread.getByText("Here is the query:")).toBeVisible();
  return thread;
}

async function box(target: Locator): Promise<{ x: number; y: number; width: number; height: number }> {
  const found = await target.boundingBox();
  expect(found).not.toBeNull();
  return found!;
}

const middle = (area: { y: number; height: number }): number => area.y + area.height / 2;

test.beforeEach(async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
});

test("copies one code block of a reply, not the whole reply", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const thread = await openChat(page);

  const buttons = thread.getByRole("button", { name: "Copy code" });
  await expect(buttons).toHaveCount(2);
  await buttons.first().click();

  await expect(thread.getByRole("button", { name: "Copied" })).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(CODE);
  await expect(buttons).toHaveCount(2);
  await buttons.nth(1).click();
  await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe("psql -f revenue.sql");
});

test("keeps each message's actions on the line of its time, under the bubble", async ({ page }, testInfo) => {
  const thread = await openChat(page);
  await page.screenshot({ path: testInfo.outputPath("chat-actions.png") });

  const messages = thread.locator(".group\\/message");
  for (const [index, names] of [
    ["Read message aloud", "Edit message", "Copy message"],
    ["Read message aloud", "Copy message", "Regenerate reply"],
  ].entries()) {
    const message = messages.nth(index);
    const bubble = await box(message.getByTestId("chat-message-bubble"));
    const time = await box(message.getByTestId("chat-message-time"));
    expect(time.y).toBeGreaterThanOrEqual(bubble.y + bubble.height);
    for (const name of names) {
      const button = message.getByRole("button", { name });
      await expect(button).toBeVisible();
      expect(Math.abs(middle(await box(button)) - middle(time))).toBeLessThanOrEqual(1.5);
    }
  }
  await expect(messages.nth(1).getByRole("button", { name: "Edit message" })).toHaveCount(0);
});

test("drags a reply wider from its right edge and a question from its left edge", async ({ page }, testInfo) => {
  const thread = await openChat(page);
  const row = await box(thread);

  for (const [index, direction] of [[0, -1], [1, 1]] as const) {
    const message = thread.locator(".group\\/message").nth(index);
    const bubble = message.getByTestId("chat-message-bubble");
    const grip = message.getByRole("separator", { name: "Resize message" });
    const drag = async (distance: number): Promise<void> => {
      const from = await box(grip);
      await page.mouse.move(from.x + from.width / 2, middle(from));
      await page.mouse.down();
      await page.mouse.move(from.x + from.width / 2 + distance, middle(from), { steps: 6 });
      await page.mouse.up();
    };
    const before = await box(bubble);

    await drag(direction * 100);
    const wider = await box(bubble);
    // Nothing marks the edge for the mouse: not under it, not after a drag.
    await expect(grip.locator("span")).toBeHidden();
    expect(Math.abs(wider.width - before.width - 100)).toBeLessThanOrEqual(1);
    // The edge beside the avatar stays where it was.
    const fixedEdge = (area: typeof before): number => (direction === 1 ? area.x : area.x + area.width);
    expect(Math.abs(fixedEdge(wider) - fixedEdge(before))).toBeLessThanOrEqual(1);

    // Far past the edge of the chat, the bubble stops inside it.
    await drag(direction * 2000);
    const widest = await box(bubble);
    expect(widest.width).toBeGreaterThan(wider.width);
    expect(widest.x).toBeGreaterThanOrEqual(row.x);
    expect(widest.x + widest.width).toBeLessThanOrEqual(row.x + row.width);
    if (index === 1) await page.screenshot({ path: testInfo.outputPath("chat-resized.png") });

    await grip.dblclick();
    expect(Math.abs((await box(bubble)).width - before.width)).toBeLessThanOrEqual(1);

    await grip.focus();
    await grip.press(direction === 1 ? "ArrowRight" : "ArrowLeft");
    expect(Math.abs((await box(bubble)).width - before.width - 32)).toBeLessThanOrEqual(1);
    await grip.press("Home");
    expect(Math.abs((await box(bubble)).width - before.width)).toBeLessThanOrEqual(1);
  }
});
