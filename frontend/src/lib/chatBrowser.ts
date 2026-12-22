import type { BrowserEvent, BrowserStep, BrowserView, ToolCall } from "@/types/chat";

/** The chat tool that does a task in a browser people can watch. */
export const BROWSE_WEB_TOOL = "browse_web";

const RUN_ID = /^[0-9a-f-]{36}$/i;
const VIEWPORT = { width: 1280, height: 720 };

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

/** A browser event of the chat stream (`browser_frame`, `browser_step`, `browser_closed`), or null. */
export function parseBrowserEvent(raw: Record<string, unknown>): BrowserEvent | null {
  const runId = typeof raw.run_id === "string" && RUN_ID.test(raw.run_id) ? raw.run_id : null;
  if (!runId) return null;
  if (raw.type === "browser_closed") return { type: "browser_closed", runId };
  if (raw.type === "browser_step") {
    const step = parseStep(raw);
    return step && { type: "browser_step", runId, step };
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
  if (event.type === "browser_frame") return { ...event.view, steps: view.steps };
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
