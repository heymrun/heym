import { expect, test, type Page } from "@playwright/test";

import { prepareAuthenticatedPage } from "./support";

const CONVERSATION_ID = "11111111-1111-4111-8111-111111111151";
const CREDENTIAL_ID = "22222222-2222-4222-8222-222222222251";
const REPLY_ID = "33333333-3333-4333-8333-333333333351";
const RUN_ID = "0b9f3a52-6c1d-4e8f-9a77-2d5c1e4b8f60";
const FILE_ID = "0b7e2c1a-5f4d-4c3b-9a2e-1d0c9b8a7f6e";
const STAMP = "2026-12-22T10:00:00Z";
const ANSWER = `Here are the plans.\n\n![example.com.png](/api/files/${FILE_ID}/download)`;

type StreamEvent = Record<string, unknown>;

declare global {
  interface Window {
    browseStream: { emit: (events: StreamEvent[]) => void; close: () => void };
  }
}

const started: StreamEvent = {
  type: "tool_start", id: "call_1", name: "browse_web", label: "Browsing example.com...",
  args: { url: "https://example.com", task: "Find the plans" }, message_id: REPLY_ID,
};

function frame(number: number, x = 320, y = 180, clicks = 0): StreamEvent {
  return {
    type: "browser_frame", run_id: RUN_ID, number, url: "https://example.com/pricing?ref=1",
    pointer: { x, y, clicks }, width: 1280, height: 720, message_id: REPLY_ID,
  };
}

function step(index: number, text: string, status = "running", elapsed_ms = 0): StreamEvent {
  return { type: "browser_step", run_id: RUN_ID, index, text, status, elapsed_ms, message_id: REPLY_ID };
}

async function push(page: Page, events: StreamEvent[]): Promise<void> {
  await page.evaluate((sent) => window.browseStream.emit(sent), events);
}

async function openRunningChat(page: Page): Promise<{ frames: string[]; finish: () => void; browserGone: () => void }> {
  await prepareAuthenticatedPage(page);
  const site = await page.context().newPage();
  await site.setViewportSize({ width: 1280, height: 720 });
  await site.setContent("<h1>Pricing</h1><p>Starter, Team and Company</p>");
  const jpeg = await site.screenshot({ type: "jpeg" });
  await site.close();

  const frames: string[] = [];
  let running = true;
  let gone = false;
  const messages: Record<string, unknown>[] = [
    { id: "44444444-4444-4444-8444-444444444451", role: "user", content: "Open example.com and find the plans", created_at: STAMP },
  ];
  const conversation = (): Record<string, unknown> => ({
    id: CONVERSATION_ID, title: "Plans", is_running: running, is_pinned: false, has_unread: false,
    created_at: STAMP, updated_at: STAMP, last_credential_id: CREDENTIAL_ID, last_model: "gpt-4o",
  });

  await page.addInitScript((path) => {
    const original = window.fetch.bind(window);
    const encoder = new TextEncoder();
    let sink: ReadableStreamDefaultController<Uint8Array> | null = null;
    window.browseStream = {
      emit: (events) => {
        for (const event of events) sink?.enqueue(encoder.encode(`data: ${JSON.stringify(event)}\n\n`));
      },
      close: () => {
        sink?.close();
        sink = null;
      },
    };
    window.fetch = async (input, init): Promise<Response> => {
      const url = input instanceof Request ? input.url : String(input);
      if (!url.includes(path)) return original(input, init);
      const body = new ReadableStream<Uint8Array>({ start: (controller) => { sink = controller; } });
      return new Response(body, { headers: { "content-type": "text/event-stream" } });
    };
  }, `/api/chats/${CONVERSATION_ID}/stream`);
  await page.route("**/api/credentials/llm", (route) =>
    route.fulfill({ json: [{ id: CREDENTIAL_ID, name: "Mock OpenAI", type: "openai", created_at: STAMP }] }));
  await page.route(`**/api/credentials/${CREDENTIAL_ID}/models`, (route) =>
    route.fulfill({ json: [{ id: "gpt-4o", name: "GPT-4o", is_reasoning: false }] }));
  await page.route(`**/api/files/${FILE_ID}/download`, (route) => route.fulfill({ contentType: "image/jpeg", body: jpeg }));
  await page.route(/\/api\/chats(?:[/?]|$)/, async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/frame")) {
      frames.push(path);
      await (gone ? route.fulfill({ status: 404, json: { detail: "No browser is running" } }) : route.fulfill({ contentType: "image/jpeg", body: jpeg }));
    } else if (path === "/api/chats") {
      await route.fulfill({ json: { conversations: [conversation()] } });
    } else if (path === `/api/chats/${CONVERSATION_ID}`) {
      await route.fulfill({ json: { ...conversation(), messages, queued_messages: [] } });
    } else if (path.endsWith("/read")) {
      await route.fulfill({ status: 204 });
    } else if (path.endsWith("/context-summary")) {
      await route.fulfill({ json: { used: 0, limit: 128000, breakdown: {} } });
    } else {
      await route.fulfill({ json: { prompts: [] } });
    }
  });
  await page.goto(`/chats/${CONVERSATION_ID}`);
  await expect(page.getByText("Open example.com and find the plans")).toBeVisible();
  return {
    frames,
    browserGone: () => { gone = true; },
    finish: () => {
      running = false;
      messages.push({
        id: REPLY_ID, role: "assistant", created_at: "2026-12-22T10:00:20Z",
        content: ANSWER,
        tool_calls: [{ id: "call_1", name: "browse_web", label: "Browsing example.com...", args: {}, status: "success", response_summary: "Done" }],
      });
    },
  };
}

test("shows the browser with its pointer under the running step, then the screenshot in the reply", async ({ page }) => {
  const chat = await openRunningChat(page);
  const view = page.getByTestId("chat-browser-view");
  await expect.poll(async () => {
    await push(page, [started, frame(1)]);
    return view.count();
  }).toBe(1);

  const picture = view.getByRole("img", { name: "The browser on example.com/pricing" });
  await expect(picture).toBeVisible();
  await expect(view.getByText("Live", { exact: true })).toBeVisible();
  const box = (await picture.boundingBox())!;
  // Wide enough to follow what happens, and in view without scrolling.
  expect(box.width).toBeGreaterThan(400);
  await expect(view).toBeInViewport();

  await push(page, [frame(2, 960, 540, 1)]);
  const pointer = view.getByTestId("chat-browser-pointer");
  await expect.poll(async () => Math.round((((await pointer.boundingBox())!.x - (await picture.boundingBox())!.x) / box.width) * 100)).toBe(75);
  expect(new Set(chat.frames)).toEqual(new Set([`/api/chats/${CONVERSATION_ID}/browser/${RUN_ID}/frame`]));

  // A late picture of a browser that just closed must not blank the last one.
  chat.browserGone();
  await push(page, [frame(3), { type: "browser_closed", run_id: RUN_ID, message_id: REPLY_ID }]);
  await expect(view.getByText("Finished", { exact: true })).toBeVisible();
  await expect(picture).toBeVisible();

  chat.finish();
  await push(page, [
    { type: "tool_end", id: "call_1", response_summary: "Done", elapsed_ms: 9000, status: "success", message_id: REPLY_ID },
    { type: "content", text: ANSWER, message_id: REPLY_ID },
    { type: "assistant_done", message_id: REPLY_ID, created_at: "2026-12-22T10:00:20Z" },
    { type: "done" },
  ]);
  await page.evaluate(() => window.browseStream.close());
  await expect(page.getByRole("img", { name: "example.com.png" })).toBeVisible();
  await expect(view).toHaveCount(0);
});

test("the browser opens full screen, stays live there, and Escape closes only that", async ({ page }, testInfo) => {
  await openRunningChat(page);
  const view = page.getByTestId("chat-browser-view");
  // The first action comes before the first picture.
  await expect.poll(async () => {
    await push(page, [started, step(0, "Opening example.com")]);
    return view.count();
  }).toBe(1);
  await expect(view.getByText("Opening the browser…")).toBeVisible();
  const open = view.getByRole("button", { name: "Show the browser full screen" });
  await expect(open).toHaveCount(0);
  await push(page, [frame(1), step(0, "Opening example.com", "done", 1200)]);

  await open.click();
  const full = page.getByRole("dialog", { name: "The browser, full screen" });
  await expect(full.getByRole("button", { name: "Close full screen" })).toBeFocused();
  await push(page, [step(1, 'Clicking "Team"'), frame(2, 960, 540, 1)]);
  await expect(full.getByText('Clicking "Team"')).toBeVisible();
  await expect(full.getByRole("img", { name: /The browser on/ })).toHaveAttribute("src", /n=2$/);
  const viewport = page.viewportSize()!;
  const box = (await full.getByRole("img", { name: /The browser on/ }).boundingBox())!;
  expect(box.width).toBeGreaterThan(viewport.width * 0.8);
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.y + box.height).toBeLessThanOrEqual(viewport.height);
  expect(box.width / box.height).toBeCloseTo(1280 / 720, 1);
  await page.screenshot({ path: testInfo.outputPath("browser-full-screen.png") });

  await page.keyboard.press("Escape");
  await expect(full).toHaveCount(0);
  await expect(open).toBeFocused();
  await expect(view.getByText("Live", { exact: true })).toBeVisible();
});

test("a replayed turn shows no empty frame for a browser that closed before", async ({ page }) => {
  const chat = await openRunningChat(page);
  chat.browserGone();
  const step = page.getByText("Browsing example.com...");
  await expect.poll(async () => {
    await push(page, [
      started, frame(1), frame(2), { type: "browser_closed", run_id: RUN_ID, message_id: REPLY_ID },
      { type: "tool_end", id: "call_1", response_summary: "Done", elapsed_ms: 9000, status: "success", message_id: REPLY_ID },
    ]);
    return step.count();
  }).toBeGreaterThan(0);
  await expect(page.getByTestId("chat-browser-view")).toHaveCount(0);
});
