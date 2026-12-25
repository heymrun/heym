import { nextTick, onBeforeUnmount, ref, watch, type Ref } from "vue";

/** How far from the end, in pixels, the arrow back down appears. */
const AWAY_PX = 48;

export interface ChatFollow {
  /** The reader is far enough from the end to be offered the arrow. */
  away: Ref<boolean>;
  /** Messages arrived while the reader was away and they have not been to the end since. */
  fresh: Ref<boolean>;
  /** Bind to the list's `scroll` event. */
  onScroll: () => void;
  /** Bind to the list's `pointerdown` and `keydown`: what the reader opens grows in place. */
  onReaderInput: () => void;
  /** Call when a conversation opens: at its latest message, or at its top while it is empty. */
  open: () => Promise<void>;
  /** Call after the conversation grew. `force` goes to the end from anywhere, as for a sent message. */
  follow: (force?: boolean) => Promise<void>;
  /** The arrow: back to the latest message, following again. */
  toEnd: () => void;
  /** The browser tab is out of sight or just came back: the list stays where the reader left it. */
  hold: () => void;
  /** Ends `hold`. With `arrived` the list stays there and the arrow is marked; else it goes on as before. */
  release: (arrived: boolean) => Promise<void>;
}

/**
 * A conversation's scrolling list keeps the newest message in view while the reader is at the
 * end, leaves a reader who scrolled up in place, and tells them how far away they are.
 *
 * `box` is the scrolling element; `content`, when given, is what it scrolls, so pictures and
 * charts that render late keep a list that just opened at its end. `empty`, when given, is true
 * while the list shows a welcome screen: without a latest message to go to, it stays where it is.
 */
export function useChatFollow(
  box: Ref<HTMLElement | null>,
  content: Ref<HTMLElement | null> = ref(null),
  empty: Readonly<Ref<boolean>> = ref(false),
): ChatFollow {
  const away = ref(false);
  const fresh = ref(false);
  let following = true;
  let held = false;
  // Since `hold` the reader sent a message or used the arrow: the end is where they want to be.
  let chosen = false;
  // Until the reader clicks or types in the list, late rendering keeps it at its end.
  let settling = true;
  let last = 0;
  let resize: ResizeObserver | null = null;

  function measure(): void {
    const el = box.value;
    if (!el) return;
    const left = el.scrollHeight - el.scrollTop - el.clientHeight;
    if (left <= 2) following = true;
    away.value = left > AWAY_PX;
  }

  function onScroll(): void {
    const el = box.value;
    if (!el) return;
    // Only the reader moves up; the list itself only moves down.
    if (el.scrollTop < last) following = false;
    last = el.scrollTop;
    measure();
    if (!away.value) fresh.value = false;
  }

  function onReaderInput(): void {
    settling = false;
  }

  // Only this list scrolls: scrollIntoView would move the page around it too.
  function jump(): void {
    const el = box.value;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
    last = el.scrollTop;
    fresh.value = false;
    measure();
  }

  async function follow(force = false): Promise<void> {
    if (force) following = settling = chosen = true;
    await nextTick();
    if (following && (force || !held) && !empty.value) jump();
    else measure();
  }

  async function open(): Promise<void> {
    await follow(true);
    const el = box.value;
    if (!el || !empty.value) return;
    // The list element is reused, so it may still be scrolled from the conversation before.
    el.scrollTop = last = 0;
    measure();
  }

  function toEnd(): void {
    following = chosen = true;
    fresh.value = false;
    const el = box.value;
    if (!el) return;
    const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    el.scrollTo({ top: el.scrollHeight, behavior: still ? "auto" : "smooth" });
  }

  function hold(): void {
    held = true;
    chosen = false;
  }

  async function release(arrived: boolean): Promise<void> {
    held = false;
    if (!arrived || chosen) return await follow();
    following = false;
    fresh.value = true;
    await nextTick();
    measure();
  }

  // The list may come and go (a panel that opens and closes); observe whichever is there.
  watch(
    [box, content],
    ([el, inner]) => {
      resize?.disconnect();
      resize = null;
      if (!el || typeof ResizeObserver === "undefined") return;
      resize = new ResizeObserver((entries) => {
        const room = entries.some((entry) => entry.target === box.value);
        if (following && !held && !empty.value && (room || settling)) jump();
        else measure();
      });
      resize.observe(el);
      if (inner) resize.observe(inner);
      last = el.scrollTop;
    },
    { immediate: true, flush: "post" },
  );
  onBeforeUnmount(() => resize?.disconnect());

  return { away, fresh, onScroll, onReaderInput, open, follow, toEnd, hold, release };
}
