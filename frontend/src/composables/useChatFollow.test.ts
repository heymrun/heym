import { effectScope, nextTick, ref, type Ref } from "vue";
import { afterEach, describe, expect, it, vi } from "vitest";

import { useChatFollow, type ChatFollow } from "@/composables/useChatFollow";

/** A list 200 px high; like a browser, it cannot scroll past its end. */
class FakeList {
  clientHeight = 200;
  scrollHeight = 600;
  private top = 0;

  get scrollTop(): number {
    return Math.min(this.top, Math.max(this.scrollHeight - this.clientHeight, 0));
  }

  set scrollTop(value: number) {
    this.top = Math.max(value, 0);
    this.top = this.scrollTop;
  }
}

let notifyResize: (target: unknown) => void = () => undefined;

async function setup(isEmpty: boolean): Promise<{ list: FakeList; empty: Ref<boolean>; chat: ChatFollow; content: unknown }> {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: (entries: { target: unknown }[]) => void) {
        notifyResize = (target) => callback([{ target }]);
      }
      observe(): void {}
      disconnect(): void {}
    },
  );
  vi.spyOn(console, "warn").mockImplementation(() => undefined);
  const list = new FakeList();
  const content = {};
  const empty = ref(isEmpty);
  const box = ref(list) as unknown as Ref<HTMLElement | null>;
  const inner = ref(content) as unknown as Ref<HTMLElement | null>;
  const chat = effectScope().run(() => useChatFollow(box, inner, empty))!;
  await nextTick();
  return { list, empty, chat, content: inner.value };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("useChatFollow", () => {
  it("opens a conversation at its latest message and stays there while it renders", async () => {
    const { list, chat, content } = await setup(false);

    await chat.open();
    expect(list.scrollTop).toBe(400);

    list.scrollHeight = 900;
    notifyResize(content);
    expect(list.scrollTop).toBe(700);
    expect(chat.away.value).toBe(false);
  });

  it("opens an empty conversation at its top and stays there when its prompts arrive", async () => {
    const { list, chat, content } = await setup(true);
    list.scrollTop = 400;

    await chat.open();
    expect(list.scrollTop).toBe(0);

    list.scrollHeight = 900;
    notifyResize(content);
    await chat.follow();
    expect(list.scrollTop).toBe(0);
    expect(chat.away.value).toBe(true);
  });

  it("offers no arrow when the welcome screen fits", async () => {
    const { list, chat } = await setup(true);
    list.scrollHeight = 200;

    await chat.open();

    expect(chat.away.value).toBe(false);
  });

  it("leaves the welcome screen in place while the first message is sent, then follows it", async () => {
    const { list, empty, chat } = await setup(true);
    await chat.open();
    list.scrollTop = 120;
    chat.onScroll();

    await chat.follow(true);
    expect(list.scrollTop).toBe(120);

    empty.value = false;
    await chat.follow();
    expect(list.scrollTop).toBe(400);
  });

  it("stays where the reader left it and marks the arrow when messages arrived", async () => {
    const { list, chat, content } = await setup(false);
    await chat.open();

    chat.hold();
    list.scrollHeight = 900;
    notifyResize(content);
    await chat.follow();
    expect(list.scrollTop).toBe(400);
    expect(chat.fresh.value).toBe(false);

    await chat.release(true);
    await chat.follow();
    expect(list.scrollTop).toBe(400);
    expect([chat.away.value, chat.fresh.value]).toEqual([true, true]);

    list.scrollTop = 700;
    chat.onScroll();
    expect([chat.away.value, chat.fresh.value]).toEqual([false, false]);
    list.scrollHeight = 1000;
    await chat.follow();
    expect(list.scrollTop).toBe(800);
  });

  it("follows a reply again when nothing else arrived, but not for a reader who scrolled up", async () => {
    const { list, chat } = await setup(false);
    await chat.open();
    chat.hold();
    list.scrollHeight = 900;
    await chat.release(false);
    expect(list.scrollTop).toBe(700);

    list.scrollTop = 300;
    chat.onScroll();
    chat.hold();
    await chat.release(false);
    expect(list.scrollTop).toBe(300);
    expect([chat.away.value, chat.fresh.value]).toEqual([true, false]);
  });

  it("shows a message sent before the reload answered instead of holding the list", async () => {
    const { list, chat } = await setup(false);
    await chat.open();
    chat.hold();
    list.scrollHeight = 900;
    await chat.follow(true);
    expect(list.scrollTop).toBe(700);

    list.scrollHeight = 1000;
    await chat.release(true);
    expect(list.scrollTop).toBe(800);
    expect(chat.fresh.value).toBe(false);
  });
});
