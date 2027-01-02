import { describe, expect, it } from "vitest";

import {
  applyBrowserEvent,
  browserState,
  decisionBody,
  isBrowserLive,
  isBrowserPaused,
  parseBrowserEvent,
  shownAddress,
} from "@/lib/chatBrowser";
import type { BrowserEvent, ToolCall } from "@/types/chat";

const RUN = "0b9f3a52-6c1d-4e8f-9a77-2d5c1e4b8f60";

function call(id: string, name: string, status: ToolCall["status"]): ToolCall {
  return { id, name, label: "Step", args: {}, status };
}

function frame(number: number, url = "https://example.com/pricing?plan=team"): BrowserEvent {
  const event = parseBrowserEvent({
    type: "browser_frame",
    run_id: RUN,
    number,
    url,
    pointer: { x: 640, y: 360, clicks: 2 },
    width: 1280,
    height: 720,
  });
  if (!event) throw new Error("the event did not parse");
  return event;
}

function step(index: number, status = "running", elapsed_ms = 0, run_id = RUN): BrowserEvent {
  const event = parseBrowserEvent({ type: "browser_step", run_id, index, text: `Step ${index}`, status, elapsed_ms });
  if (!event) throw new Error("the step did not parse");
  return event;
}

const QUESTION = {
  type: "browser_question",
  run_id: RUN,
  question_id: "22222222-6c1d-4e8f-9a77-2d5c1e4b8f60",
  user_id: "user-1",
  url: "https://example.com/book",
  button: "Book demo",
  fields: [{ name: "Day", value: "Wed 23" }, { value: 5 }, null],
};

function question(status: string): BrowserEvent {
  const event = parseBrowserEvent({ ...QUESTION, status });
  if (!event) throw new Error("the question did not parse");
  return event;
}

describe("parseBrowserEvent", () => {
  it("reads a frame", () => {
    expect(frame(3)).toEqual({
      type: "browser_frame",
      view: {
        runId: RUN,
        number: 3,
        url: "https://example.com/pricing?plan=team",
        pointer: { x: 640, y: 360, clicks: 2 },
        width: 1280,
        height: 720,
        closed: false,
      },
    });
  });

  it("keeps the pointer inside the picture when the numbers are missing or too large", () => {
    const event = parseBrowserEvent({ type: "browser_frame", run_id: RUN, pointer: { x: 9999, y: "5" } });
    expect(event).toMatchObject({ view: { pointer: { x: 1280, y: 0, clicks: 0 }, width: 1280, height: 720 } });
  });

  it("reads a step, and takes an unknown status for one that still runs", () => {
    expect(step(2, "done", 1500)).toEqual({
      type: "browser_step",
      runId: RUN,
      step: { index: 2, text: "Step 2", status: "done", elapsedMs: 1500 },
    });
    expect(step(0, "stopped")).toMatchObject({ step: { status: "running" } });
    expect(parseBrowserEvent({ type: "browser_step", run_id: RUN, index: 1 })).toBeNull();
  });

  it("reads the question before a form is sent, and drops one it could not answer", () => {
    expect(question("waiting")).toEqual({
      type: "browser_question",
      runId: RUN,
      question: {
        id: QUESTION.question_id,
        kind: "approval",
        userId: "user-1",
        url: "https://example.com/book",
        button: "Book demo",
        fields: [{ name: "Day", value: "Wed 23" }, { name: "", value: "" }, { name: "", value: "" }],
        message: "",
        inputs: [],
        status: "waiting",
        auto: false,
      },
    });
    expect(parseBrowserEvent({ ...QUESTION, status: "approved", auto: true })).toMatchObject({ question: { auto: true } });
    expect(parseBrowserEvent({ ...QUESTION, status: "waiting", tool: true })).toMatchObject({ question: { tool: true } });
    expect(parseBrowserEvent({ ...QUESTION, status: "sent" })).toBeNull();
    expect(parseBrowserEvent({ ...QUESTION, status: "waiting", question_id: "../1" })).toBeNull();
  });

  it("reads what the user is asked to enter, without a value in it", () => {
    const asked = parseBrowserEvent({
      ...QUESTION, status: "waiting", kind: "input", message: "Sign in to go on.",
      inputs: [{ name: "Password", secret: "password" }, null],
    });
    expect(asked).toMatchObject({
      question: {
        kind: "input", message: "Sign in to go on.",
        inputs: [{ name: "Password", secret: "password" }, { name: "", secret: "" }],
      },
    });
    expect(parseBrowserEvent({ ...QUESTION, status: "filled" })).toMatchObject({ question: { kind: "approval", inputs: [], status: "filled" } });
  });

  it("sends typed values only with the answer that has them", () => {
    const answer = { runId: RUN, questionId: RUN, note: "" };
    expect(decisionBody({ ...answer, kind: "approved" })).toEqual({ question_id: RUN, decision: "approved", note: "" });
    expect(decisionBody({ ...answer, kind: "filled", values: ["a"] })).toEqual({ question_id: RUN, decision: "filled", note: "", values: ["a"] });
  });

  it("ignores other events and run ids that could change the frame address", () => {
    expect(parseBrowserEvent({ type: "progress", run_id: RUN })).toBeNull();
    expect(parseBrowserEvent({ type: "browser_frame", run_id: "../../files/1" })).toBeNull();
    expect(parseBrowserEvent({ type: "browser_closed" })).toBeNull();
  });
});

describe("applyBrowserEvent", () => {
  it("keeps where auto-approve is until the browser says something else", () => {
    const moved = (enabled: unknown): BrowserEvent =>
      parseBrowserEvent({ type: "browser_auto_approve", run_id: RUN, user_id: "user-1", enabled })!;
    let calls = applyBrowserEvent([call("1", "browse_web", "running")], moved(true));
    calls = [step(0), frame(1), question("waiting")].reduce(applyBrowserEvent, calls);
    expect(calls[0].browser?.autoApprove).toEqual({ enabled: true, userId: "user-1" });
    // Anything but a plain yes is off.
    expect(applyBrowserEvent(calls, moved("true"))[0].browser?.autoApprove?.enabled).toBe(false);
  });

  it("shows a frame on the browser step that runs, not on finished or other steps", () => {
    const calls = [
      call("1", "browse_web", "success"),
      call("2", "read_url", "running"),
      call("3", "browse_web", "running"),
    ];
    const next = applyBrowserEvent(calls, frame(1));
    expect(next.map((item) => item.browser?.number)).toEqual([undefined, undefined, 1]);
    expect(isBrowserLive(next[2])).toBe(true);
  });

  it("lists the steps of a run once each, from before its first picture on", () => {
    const events = [step(0), step(0, "done", 800), frame(1), step(1), frame(2), step(1, "failed", 200)];
    const [shown] = events.reduce(applyBrowserEvent, [call("1", "browse_web", "running")]);
    expect(shown.browser).toMatchObject({ number: 2, url: "https://example.com/pricing?plan=team" });
    expect(shown.browser?.steps.map(({ text, status, elapsedMs }) => [text, status, elapsedMs])).toEqual([
      ["Step 0", "done", 800],
      ["Step 1", "failed", 200],
    ]);
    const [first] = applyBrowserEvent([call("1", "browse_web", "running")], step(0));
    expect(first.browser).toMatchObject({ number: 0, url: "" });
    expect(isBrowserLive(first)).toBe(true);
  });

  it("is paused while a form waits, and keeps the question when new pictures come", () => {
    const running = [call("1", "browse_web", "running")];
    const [asked] = [frame(1), question("waiting"), frame(2), step(3)].reduce(applyBrowserEvent, running);
    expect(asked.browser).toMatchObject({ number: 2, question: { status: "waiting" } });
    expect(browserState(asked.browser!, true)).toBe("Paused");
    expect([asked, { ...asked, status: "cancelled" as const }].map(isBrowserPaused)).toEqual([true, false]);
    expect(browserState(asked.browser!, false)).toBe("Finished");
    const [answered] = applyBrowserEvent([asked], question("approved"));
    expect(answered.browser?.question?.status).toBe("approved");
    expect(browserState(answered.browser!, true)).toBe("Live");
  });

  it("starts a new list for another run of the same step", () => {
    const other = "11111111-6c1d-4e8f-9a77-2d5c1e4b8f60";
    const [shown] = [step(0, "done"), step(0, "running", 0, other)].reduce(applyBrowserEvent, [
      call("1", "browse_web", "running"),
    ]);
    expect(shown.browser).toMatchObject({ runId: other, steps: [{ status: "running" }] });
  });

  it("ends the view when the browser closes or its step ends", () => {
    const [shown] = applyBrowserEvent([call("1", "browse_web", "running")], frame(4));
    const [closed] = applyBrowserEvent([shown], { type: "browser_closed", runId: RUN });
    expect(closed.browser?.number).toBe(4);
    expect(isBrowserLive(closed)).toBe(false);
    expect(isBrowserLive({ ...shown, status: "cancelled" })).toBe(false);
  });
});

describe("shownAddress", () => {
  it("shows host and path without the query, and nothing for a blank page", () => {
    const view = (url: string) => {
      const event = frame(1, url);
      if (event.type !== "browser_frame") throw new Error("not a frame");
      return { ...event.view, steps: [] };
    };
    expect(shownAddress(view("https://example.com/pricing?token=abc"))).toBe("example.com/pricing");
    expect(shownAddress(view("https://example.com/"))).toBe("example.com");
    expect(shownAddress(view("about:blank"))).toBe("");
  });
});
