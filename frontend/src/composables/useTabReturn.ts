import { onScopeDispose } from "vue";

import type { ChatFollow } from "@/composables/useChatFollow";

interface TabReturnOptions {
  /** The conversation's scrolling list, null while it is not on screen. */
  list: () => Pick<ChatFollow, "hold" | "release"> | null;
  /** The open conversation; messages of another one are never news. */
  thread: () => string | null;
  /** What the thread shows as messages, without a reply that is still being written. */
  messages: () => readonly { id: string; role: string }[];
  /** True while the reader's own message is on its way and not in the thread yet. */
  sending: () => boolean;
  /** Reads the conversation again. */
  refresh: () => Promise<unknown>;
}

interface Left {
  thread: string | null;
  ids: Set<string>;
  sending: boolean;
}

/**
 * When the reader comes back to the browser tab, the open conversation is read again in the
 * background. The list stays where they left it, and what arrived meanwhile is marked at its arrow.
 */
export function useTabReturn(options: TabReturnOptions): void {
  let left: Left | null = null;
  let visit = 0;

  function arrived(): boolean {
    if (!left || left.thread !== options.thread()) return false;
    const { ids, sending } = left;
    const added = options.messages().filter((message) => !ids.has(message.id));
    // The message they sent on the way out is not news to them.
    const own = sending && added.some((message) => message.role === "user") ? 1 : 0;
    return added.length > own;
  }

  async function onVisibility(): Promise<void> {
    const current = ++visit;
    options.list()?.hold();
    if (document.hidden) {
      left ??= {
        thread: options.thread(),
        ids: new Set(options.messages().map((message) => message.id)),
        sending: options.sending(),
      };
      return;
    }
    if (arrived()) void options.list()?.release(true);
    try {
      await options.refresh();
    } catch {
      // The thread keeps what it shows; the next return tries again.
    }
    // Left again meanwhile: the next return compares with what the reader saw last.
    if (current !== visit) return;
    void options.list()?.release(arrived());
    left = null;
  }

  document.addEventListener("visibilitychange", onVisibility);
  onScopeDispose(() => document.removeEventListener("visibilitychange", onVisibility));
}
