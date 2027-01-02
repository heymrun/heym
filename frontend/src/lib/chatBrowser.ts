import type { BrowserDecision, BrowserEvent, BrowserQuestion, BrowserStep, BrowserView, ToolCall } from "@/types/chat";

/** The chat tool that does a task in a browser people can watch. */
export const BROWSE_WEB_TOOL = "browse_web";

const RUN_ID = /^[0-9a-f-]{36}$/i;
const VIEWPORT = { width: 1280, height: 720 };
const QUESTION_STATES = ["waiting", "approved", "changed", "declined", "filled", "expired"] as const;

function count(value: unknown): number {
  return typeof value === "number" && Number.isFinite(value) ? Math.max(0, value) : 0;
}

function parseStep(raw: Record<string, unknown>): BrowserStep | null {
  if (typeof raw.index !== "number" || typeof raw.text !== "string") return null;
  return {
    index: count(raw.index),
    text: raw.text,
    status: raw.status === "done" || raw.status === "failed" ? raw.status : "running",
    elapsedMs: count(raw.elapsed_ms),
  };
}

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function parseQuestion(raw: Record<string, unknown>): BrowserQuestion | null {
  const status = QUESTION_STATES.find((state) => state === raw.status);
  if (!status || !RUN_ID.test(text(raw.question_id))) return null;
  const rows = (value: unknown): Record<string, unknown>[] => (Array.isArray(value) ? value : []);
  return {
    id: text(raw.question_id),
    kind: raw.kind === "input" ? "input" : "approval",
    userId: text(raw.user_id),
    url: text(raw.url),
    button: text(raw.button),
    fields: rows(raw.fields).map((field) => ({ name: text(field?.name), value: text(field?.value) })),
    message: text(raw.message),
    inputs: rows(raw.inputs).map((input) => ({ name: text(input?.name), secret: text(input?.secret) })),
    status,
    auto: raw.auto === true,
    ...(raw.tool === true && { tool: true }),
  };
}

/** A `browser_*` event of the chat stream, or null when it is not one. */
export function parseBrowserEvent(raw: Record<string, unknown>): BrowserEvent | null {
  const runId = typeof raw.run_id === "string" && RUN_ID.test(raw.run_id) ? raw.run_id : null;
  if (!runId) return null;
  if (raw.type === "browser_closed") return { type: "browser_closed", runId };
  if (raw.type === "browser_step") {
    const step = parseStep(raw);
    return step && { type: "browser_step", runId, step };
  }
  if (raw.type === "browser_question") {
    const question = parseQuestion(raw);
    return question && { type: "browser_question", runId, question };
  }
  if (raw.type === "browser_auto_approve") {
    return { type: "browser_auto_approve", runId, autoApprove: { enabled: raw.enabled === true, userId: text(raw.user_id) } };
  }
  if (raw.type !== "browser_frame") return null;
  const pointer = (raw.pointer ?? {}) as Record<string, unknown>;
  const width = count(raw.width) || VIEWPORT.width;
  const height = count(raw.height) || VIEWPORT.height;
  return {
    type: "browser_frame",
    view: {
      runId,
      number: count(raw.number),
      url: typeof raw.url === "string" ? raw.url : "",
      pointer: {
        x: Math.min(count(pointer.x), width),
        y: Math.min(count(pointer.y), height),
        clicks: count(pointer.clicks),
      },
      width,
      height,
      closed: false,
    },
  };
}

/** The run's view before its first picture, which the first action comes ahead of. */
function emptyView(runId: string): BrowserView {
  return { runId, number: 0, url: "", pointer: { x: 0, y: 0, clicks: 0 }, ...VIEWPORT, closed: false, steps: [] };
}

function withStep(steps: BrowserStep[], step: BrowserStep): BrowserStep[] {
  const known = steps.some((item) => item.index === step.index);
  return known ? steps.map((item) => (item.index === step.index ? step : item)) : [...steps, step];
}

function nextView(view: BrowserView, event: Exclude<BrowserEvent, { type: "browser_closed" }>): BrowserView {
  if (event.type === "browser_frame") {
    const { steps, question, autoApprove } = view;
    return { ...event.view, steps, ...(question && { question }), ...(autoApprove && { autoApprove }) };
  }
  if (event.type === "browser_auto_approve") return { ...view, autoApprove: event.autoApprove };
  if (event.type === "browser_question") return { ...view, question: event.question };
  return { ...view, steps: withStep(view.steps, event.step) };
}

/** The tool steps after a browser event: it belongs to the browser step that runs now. */
export function applyBrowserEvent(toolCalls: ToolCall[], event: BrowserEvent): ToolCall[] {
  if (event.type === "browser_closed") {
    return toolCalls.map((call) =>
      call.browser?.runId === event.runId ? { ...call, browser: { ...call.browser, closed: true } } : call,
    );
  }
  const runId = event.type === "browser_frame" ? event.view.runId : event.runId;
  return toolCalls.map((call) => {
    if (call.name !== BROWSE_WEB_TOOL || call.status !== "running") return call;
    const view = call.browser?.runId === runId ? call.browser : emptyView(runId);
    return { ...call, browser: nextView(view, event) };
  });
}

/** Whether the browser still works: neither closed itself nor ended with its step. */
export function isBrowserLive(call: ToolCall): boolean {
  return call.status === "running" && call.browser !== undefined && !call.browser.closed;
}

/** Whether a step's browser waits for its user. */
export function isBrowserPaused(call: ToolCall): boolean {
  return isBrowserLive(call) && call.browser?.question?.status === "waiting";
}

/** What a browser does right now, in one word. */
export function browserState(view: BrowserView, live: boolean): "Live" | "Paused" | "Finished" {
  if (!live) return "Finished";
  return view.question?.status === "waiting" ? "Paused" : "Live";
}

/** The user's answer as the decision route takes it. */
export function decisionBody(decision: BrowserDecision): { question_id: string; decision: string; note: string; values?: string[] } {
  const body = { question_id: decision.questionId, decision: decision.kind, note: decision.note };
  return decision.values ? { ...body, values: decision.values } : body;
}

/** The host a question is about, or "" when it has no address. */
export function questionSite(question: BrowserQuestion): string {
  try {
    return new URL(question.url).host;
  } catch {
    return "";
  }
}

/** The address as the view shows it: host and path, without the scheme and the query. */
export function shownAddress(view: BrowserView): string {
  try {
    const url = new URL(view.url);
    if (url.protocol !== "http:" && url.protocol !== "https:") return "";
    return `${url.host}${url.pathname === "/" ? "" : url.pathname}`;
  } catch {
    return "";
  }
}
