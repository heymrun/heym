import { effectScope, type EffectScope } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useTabReturn } from "@/composables/useTabReturn";

interface Entry {
  id: string;
  role: string;
}

const flush = (): Promise<void> => new Promise((resolve) => setTimeout(resolve));

describe("useTabReturn", () => {
  let scope: EffectScope;
  let page: EventTarget & { hidden: boolean };
  let thread: string | null;
  let messages: Entry[];
  let sending: boolean;
  const list = { hold: vi.fn(), release: vi.fn().mockResolvedValue(undefined) };
  const refresh = vi.fn<() => Promise<unknown>>();

  async function show(visible: boolean): Promise<void> {
    page.hidden = !visible;
    page.dispatchEvent(new Event("visibilitychange"));
    await flush();
  }

  beforeEach(() => {
    vi.clearAllMocks();
    refresh.mockResolvedValue(undefined);
    page = Object.assign(new EventTarget(), { hidden: false });
    vi.stubGlobal("document", page);
    thread = "c1";
    messages = [{ id: "q1", role: "user" }, { id: "a1", role: "assistant" }];
    sending = false;
    scope = effectScope();
    scope.run(() =>
      useTabReturn({ list: () => list, thread: () => thread, messages: () => messages, sending: () => sending, refresh }),
    );
  });

  afterEach(() => {
    scope.stop();
    vi.unstubAllGlobals();
  });

  it("holds the list while the tab is out of sight and marks what the reload finds", async () => {
    refresh.mockImplementation(async () => {
      messages = [...messages, { id: "q2", role: "user" }, { id: "a2", role: "assistant" }];
    });

    await show(false);
    expect(list.hold).toHaveBeenCalledTimes(1);
    expect(refresh).not.toHaveBeenCalled();

    await show(true);
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(list.release.mock.calls).toEqual([[true]]);
  });

  it("lets the list go on when nothing arrived, also when the reload fails", async () => {
    await show(false);
    await show(true);
    expect(list.release.mock.calls).toEqual([[false]]);

    refresh.mockRejectedValue(new Error("offline"));
    await show(false);
    await show(true);
    expect(list.release.mock.calls).toEqual([[false], [false]]);
  });

  it("marks a reply that arrived out of sight before the reload answers", async () => {
    let answer = (): void => undefined;
    refresh.mockImplementation(() => new Promise<void>((resolve) => (answer = resolve)));

    await show(false);
    messages = [...messages, { id: "a2", role: "assistant" }];
    await show(true);

    expect(list.release.mock.calls).toEqual([[true]]);
    answer();
    await flush();
    expect(list.release.mock.calls).toEqual([[true], [true]]);
  });

  it("does not count the message that was being sent on the way out, but its reply", async () => {
    sending = true;
    await show(false);
    sending = false;
    messages = [...messages, { id: "q2", role: "user" }];
    await show(true);
    expect(list.release.mock.calls).toEqual([[false]]);

    sending = true;
    await show(false);
    messages = [...messages, { id: "q3", role: "user" }, { id: "a3", role: "assistant" }];
    await show(true);
    expect(list.release).toHaveBeenLastCalledWith(true);
  });

  it("compares with what the reader saw last when they leave again before the reload answers", async () => {
    const answers: (() => void)[] = [];
    refresh.mockImplementation(() => new Promise<void>((resolve) => answers.push(resolve)));

    await show(false);
    await show(true);
    await show(false);
    messages = [...messages, { id: "a2", role: "assistant" }];
    answers[0]();
    await flush();
    expect(list.release).not.toHaveBeenCalled();

    await show(true);
    expect(list.release).toHaveBeenLastCalledWith(true);
  });

  it("has no news for a conversation opened meanwhile, and stops with its component", async () => {
    await show(false);
    thread = "c2";
    messages = [{ id: "x1", role: "assistant" }];
    await show(true);
    expect(list.release.mock.calls).toEqual([[false]]);

    scope.stop();
    await show(false);
    await show(true);
    expect(refresh).toHaveBeenCalledTimes(1);
  });
});
