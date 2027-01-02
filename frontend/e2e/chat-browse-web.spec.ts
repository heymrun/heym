import { expect, test, type Page } from "@playwright/test";

import { prepareAuthenticatedPage } from "./support";

const CONVERSATION_ID = "11111111-1111-4111-8111-111111111151";
const CREDENTIAL_ID = "22222222-2222-4222-8222-222222222251";
const REPLY_ID = "33333333-3333-4333-8333-333333333351";
const RUN_ID = "0b9f3a52-6c1d-4e8f-9a77-2d5c1e4b8f60";
const FIRST = "55555555-5555-4555-8555-555555555551";
const LATE = "55555555-5555-4555-8555-555555555553";
const SECOND = "55555555-5555-4555-8555-555555555552";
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

function question(id: string, user_id: string, status: string, day = "Wed 23"): StreamEvent {
  return {
    type: "browser_question", run_id: RUN_ID, question_id: id, user_id, status,
    url: "https://example.com/book?ref=1", button: "Book demo", message_id: REPLY_ID,
    fields: [
      { name: "Work email", value: "ada@example.com" },
      { name: "Day", value: day },
      { name: "What would you like to see?", value: "Agents in production.\nHow approvals work." },
    ],
  };
}

interface RunningChat {
  userId: string;
  frames: string[];
  decisions: Record<string, unknown>[];
  /** Where the user put auto-approve; `refuseSwitch` answers the next ones with an error. */
  switched: boolean[];
  refuseSwitch: (refuse: boolean) => void;
  finish: () => void;
  browserGone: () => void;
}

async function openRunningChat(page: Page): Promise<RunningChat> {
  await prepareAuthenticatedPage(page);
  const site = await page.context().newPage();
  await site.setViewportSize({ width: 1280, height: 720 });
  await site.setContent("<h1>Pricing</h1><p>Starter, Team and Company</p>");
  const jpeg = await site.screenshot({ type: "jpeg" });
  await site.close();

  const frames: string[] = [];
  const decisions: Record<string, unknown>[] = [];
  const switched: boolean[] = [];
  let refused = false;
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
    } else if (path.endsWith(`/browser/${RUN_ID}/decision`)) {
      decisions.push(route.request().postDataJSON());
      const late = decisions.at(-1)?.question_id === LATE;
      await (late ? route.fulfill({ status: 409, json: { detail: "The browser is no longer waiting for this answer." } }) : route.fulfill({ status: 204 }));
    } else if (path.endsWith(`/browser/${RUN_ID}/auto-approve`) && route.request().method() === "PUT") {
      switched.push(route.request().postDataJSON().enabled);
      await (refused ? route.fulfill({ status: 409, json: { detail: "The browser is no longer running." } }) : route.fulfill({ status: 204 }));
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
  const me = (await (await page.request.get("/api/auth/me")).json()) as { id: string };
  return {
    userId: me.id,
    frames,
    decisions,
    switched,
    refuseSwitch: (refuse) => { refused = refuse; },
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

test("the browser asks before it sends a form, takes a change, and asks again", async ({ page }, testInfo) => {
  const chat = await openRunningChat(page);
  const view = page.getByTestId("chat-browser-view");
  await expect.poll(async () => {
    await push(page, [started, frame(1), step(3, "Waiting for approval"), question(FIRST, chat.userId, "waiting")]);
    return view.count();
  }).toBe(1);
  const card = view.getByTestId("chat-browser-approval");
  await expect(card.getByRole("heading", { name: "Send this to example.com?" })).toBeVisible();
  await expect(card.getByText("Wed 23")).toBeVisible();
  await expect(card.getByText("“Book demo”")).toBeVisible();
  await expect(view.getByText("Paused", { exact: true })).toBeVisible();
  // The question is what the user came for: it is in view without scrolling.
  await expect(card.getByRole("button", { name: "Approve and send" })).toBeInViewport();
  await expect(page.getByText("Preparing response...")).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath("approval.png") });

  await card.getByRole("button", { name: "Request changes" }).click();
  const note = card.getByLabel("What should change?");
  await expect(note).toBeFocused();
  await expect(card.getByRole("button", { name: "Send changes" })).toBeInViewport({ ratio: 1 });
  await expect(card.getByRole("button", { name: "Send changes" })).toBeDisabled();
  await note.fill("Choose Thursday instead");
  await page.screenshot({ path: testInfo.outputPath("approval-change.png") });
  await note.press("Enter");
  await expect.poll(() => chat.decisions).toEqual([
    { question_id: FIRST, decision: "changed", note: "Choose Thursday instead" },
  ]);
  await expect(card.getByRole("button", { name: "Send changes" })).toBeDisabled();
  await push(page, [question(FIRST, chat.userId, "changed")]);
  await expect(view.getByText("Changes requested. You will be asked again before it is sent.")).toBeVisible();
  await expect(view.getByText("Live", { exact: true })).toBeVisible();

  await push(page, [frame(2), question(SECOND, chat.userId, "waiting", "Thu 24")]);
  await expect(card.getByText("Thu 24")).toBeVisible();
  await view.getByRole("button", { name: "Show the browser full screen" }).click();
  const full = page.getByRole("dialog", { name: "The browser, full screen" });
  const approve = full.getByRole("button", { name: "Approve and send" });
  await expect(approve).toBeVisible();
  await expect(full.getByRole("img", { name: /The browser on/ })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("approval-full-screen.png") });
  // Tab reaches the buttons and stays inside.
  await page.keyboard.press("Shift+Tab");
  await expect(full.getByRole("button", { name: "Don't send" })).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(full.getByRole("button", { name: "Close full screen" })).toBeFocused();
  await approve.click();
  await expect.poll(() => chat.decisions.at(-1)).toEqual({ question_id: SECOND, decision: "approved", note: "" });
  await push(page, [question(SECOND, chat.userId, "approved")]);
  await expect(full.getByTestId("chat-browser-approval-settled")).toHaveText("Approved");
  await page.keyboard.press("Escape");
  await expect(view.getByTestId("chat-browser-approval-settled")).toHaveText("Approved");
  expect(chat.decisions).toHaveLength(2);
});

test("auto-approve is a switch beside the browser, in the chat and full screen", async ({ page }, testInfo) => {
  const chat = await openRunningChat(page);
  const view = page.getByTestId("chat-browser-view");
  const auto = (enabled: boolean, user_id = chat.userId): StreamEvent => ({
    type: "browser_auto_approve", run_id: RUN_ID, user_id, enabled, message_id: REPLY_ID,
  });
  await expect.poll(async () => {
    await push(page, [started, auto(false), step(0, "Opening example.com"), frame(1), question(FIRST, chat.userId, "waiting")]);
    return view.count();
  }).toBe(1);
  const toggle = view.getByRole("switch", { name: "Auto-approve" });
  await expect(toggle).not.toBeChecked();
  await page.screenshot({ path: testInfo.outputPath("auto-approve-off.png") });
  await toggle.click();
  await expect.poll(() => chat.switched).toEqual([true]);
  await expect(toggle).toBeChecked();
  await expect(toggle).toBeInViewport({ ratio: 1 });
  // The browser says that it is on, and that the form which waited went ahead.
  await push(page, [auto(true), { ...question(FIRST, chat.userId, "approved"), auto: true }]);
  await expect(view.getByTestId("chat-browser-approval-settled")).toHaveText("Approved automatically");
  await expect(toggle).toBeChecked();
  expect(chat.decisions).toEqual([]);
  await page.screenshot({ path: testInfo.outputPath("auto-approve-on.png") });

  await view.getByRole("button", { name: "Show the browser full screen" }).click();
  const full = page.getByRole("dialog", { name: "The browser, full screen" });
  await expect(full.getByRole("switch", { name: "Auto-approve" })).toBeChecked();
  await page.mouse.move(640, 700);
  await page.screenshot({ path: testInfo.outputPath("auto-approve-full-screen.png") });
  await full.getByRole("switch", { name: "Auto-approve" }).click();
  await expect.poll(() => chat.switched).toEqual([true, false]);
  await push(page, [auto(false), frame(2)]);
  await page.keyboard.press("Escape");
  await expect(toggle).not.toBeChecked();

  // A switch that did not move says so and stays where it was.
  chat.refuseSwitch(true);
  await toggle.click();
  await expect(view.getByRole("alert")).toHaveText("Not changed");
  await expect(toggle).not.toBeChecked();

  // Somebody else's browser only says that it is on.
  await push(page, [auto(false, "66666666-6666-4666-8666-666666666651")]);
  await expect(toggle).toHaveCount(0);
  await push(page, [auto(true, "66666666-6666-4666-8666-666666666651")]);
  await expect(view.getByText("Auto-approve is on")).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await push(page, [auto(true)]);
  // Also where the view is narrow, the whole switch is inside it.
  await expect(toggle).toBeInViewport({ ratio: 1 });
  await expect.poll(() => view.locator("figcaption").evaluate((bar) => {
    const [outer, inner] = [bar, bar.querySelector("[role=switch]")!].map((item) => item.getBoundingClientRect());
    return inner.left >= outer.left && inner.right <= outer.right;
  })).toBe(true);
  await page.screenshot({ path: testInfo.outputPath("auto-approve-phone.png") });
});

test("a button in a browser agent's account is asked about by its name", async ({ page }) => {
  const chat = await openRunningChat(page);
  const view = page.getByTestId("chat-browser-view");
  const act = (status: string): StreamEvent => ({ ...question(FIRST, chat.userId, status), button: "Delete order", fields: [] });
  await expect.poll(async () => {
    await push(page, [started, frame(1), act("waiting")]);
    return view.count();
  }).toBe(1);
  const card = view.getByRole("region", { name: "Approve the button before it is pressed" });
  await expect(card.getByRole("heading", { name: "Press “Delete order” on example.com?" })).toBeVisible();
  await expect(card.getByText(/form/i)).toHaveCount(0);
  await card.getByRole("button", { name: "Don't press" }).click();
  await expect.poll(() => chat.decisions).toEqual([{ question_id: FIRST, decision: "declined", note: "" }]);
  await push(page, [act("declined")]);
  await expect(view.getByText("Not approved. The button was not pressed.")).toBeVisible();
});

test("a tool of the website is asked about with its name and what it gets", async ({ page }, testInfo) => {
  const chat = await openRunningChat(page);
  const view = page.getByTestId("chat-browser-view");
  const tool = (status: string): StreamEvent => ({
    ...question(FIRST, chat.userId, status),
    button: "Create cart", fields: [{ name: "item", value: "Wool Runner" }, { name: "quantity", value: "1" }], tool: true,
  });
  await expect.poll(async () => {
    await push(page, [started, frame(1), step(2, "Using the website's tool \"Create cart\"", "done"), tool("waiting")]);
    return view.count();
  }).toBe(1);
  const card = view.getByRole("region", { name: "Approve the website's tool before it is used" });
  await expect(card.getByRole("heading", { name: "Use “Create cart” on example.com?" })).toBeVisible();
  await expect(card.getByLabel("What the tool gets")).toContainText("Wool Runner");
  await expect(card.getByText(/press|send/i)).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath("site-tool.png") });
  await card.getByRole("button", { name: "Don't use it" }).click();
  await expect.poll(() => chat.decisions).toEqual([{ question_id: FIRST, decision: "declined", note: "" }]);
  await push(page, [tool("declined")]);
  await expect(view.getByText("Not approved. The tool was not used.")).toBeVisible();
});

test("a password goes from the form to the browser, and is gone from the page after that", async ({ page }, testInfo) => {
  const chat = await openRunningChat(page);
  const view = page.getByTestId("chat-browser-view");
  const ask = (status: string, id = FIRST, inputs = [{ name: "Password", secret: "password" }, { name: "Code", secret: "code" }]): StreamEvent => ({
    ...question(id, chat.userId, status), kind: "input", message: "Sign in to go on.", button: inputs.length > 0 ? "Sign in" : "", fields: [], inputs,
  });
  await expect.poll(async () => {
    await push(page, [started, frame(1), step(3, "Waiting for input"), ask("waiting")]);
    return view.count();
  }).toBe(1);
  const card = view.getByRole("region", { name: "What the browser needs from you" });
  await expect(card.getByRole("heading", { name: "Fill this in on example.com" })).toBeVisible();
  await expect(card.getByText("The browser then presses “Sign in”.")).toBeVisible();
  await expect(view.getByText("Paused", { exact: true })).toBeVisible();
  const go = card.getByRole("button", { name: "Fill in and continue" });
  await expect(go).toBeDisabled();
  const password = card.getByLabel("Password", { exact: true });
  await expect(password).toHaveAttribute("type", "password");
  await password.fill("hunter2");
  await card.getByRole("button", { name: "Show the password" }).click();
  await expect(password).toHaveAttribute("type", "text");
  await page.screenshot({ path: testInfo.outputPath("input.png") });
  await card.getByLabel("Code").fill("482913");
  await card.getByLabel("Code").press("Enter");
  await expect.poll(() => chat.decisions).toEqual([
    { question_id: FIRST, decision: "filled", note: "", values: ["hunter2", "482913"] },
  ]);
  await expect(password).toHaveValue("");
  await push(page, [ask("filled")]);
  await expect(view.getByText("Filled in. The browser goes on.")).toBeVisible();

  // Something to do outside the page has no fields, and can be skipped.
  await push(page, [ask("waiting", SECOND, [])]);
  await expect(card.getByRole("heading", { name: "The browser waits for you" })).toBeVisible();
  await expect(card.getByRole("textbox")).toHaveCount(0);
  await expect(card.getByRole("button", { name: "Done, continue" })).toBeEnabled();
  await card.getByRole("button", { name: "Skip" }).click();
  await expect.poll(() => chat.decisions.at(-1)).toEqual({ question_id: SECOND, decision: "declined", note: "" });
});

test("a late answer says so, and somebody else's browser has no buttons", async ({ page }) => {
  const chat = await openRunningChat(page);
  const card = page.getByTestId("chat-browser-approval");
  await expect.poll(async () => {
    await push(page, [started, frame(1), question(LATE, chat.userId, "waiting")]);
    return card.count();
  }).toBe(1);
  await card.getByRole("button", { name: "Don't send" }).click();
  await expect(card.getByRole("alert")).toHaveText("The browser is no longer waiting for this answer.");
  await expect(card.getByRole("button", { name: "Don't send" })).toBeEnabled();

  await push(page, [question(SECOND, "66666666-6666-4666-8666-666666666651", "waiting", "Thu 24")]);
  await expect(card.getByText("until the person who asked for this decides")).toBeVisible();
  await expect(card.getByRole("button")).toHaveCount(0);
  await push(page, [{ type: "browser_closed", run_id: RUN_ID, message_id: REPLY_ID }]);
  await expect(card).toHaveCount(0);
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
