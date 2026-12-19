import { nextTick, onBeforeUnmount, ref, watch, type Ref } from "vue";

/** How far from the end, in pixels, the arrow back down appears. */
const AWAY_PX = 48;

export interface ChatFollow {
  /** The reader is far enough from the end to be offered the arrow. */
  away: Ref<boolean>;
  /** Bind to the list's `scroll` event. */
  onScroll: () => void;
  /** Bind to the list's `pointerdown` and `keydown`: what the reader opens grows in place. */
  onReaderInput: () => void;
  /** Call after the conversation grew. `force` goes to the end from anywhere, as for a sent message. */
  follow: (force?: boolean) => Promise<void>;
  /** The arrow: back to the latest message, following again. */
  toEnd: () => void;
}

/**
 * A conversation's scrolling list keeps the newest message in view while the reader is at the
 * end, leaves a reader who scrolled up in place, and tells them how far away they are.
 *
 * `box` is the scrolling element; `content`, when given, is what it scrolls, so pictures and
 * charts that render late keep a list that just opened at its end.
 */
export function useChatFollow(
  box: Ref<HTMLElement | null>,
  content: Ref<HTMLElement | null> = ref(null),
): ChatFollow {
  const away = ref(false);
  let following = true;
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
    measure();
  }

  async function follow(force = false): Promise<void> {
    if (force) following = settling = true;
    await nextTick();
    if (following) jump();
    else measure();
  }

  function toEnd(): void {
    following = true;
    const el = box.value;
    if (!el) return;
    const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    el.scrollTo({ top: el.scrollHeight, behavior: still ? "auto" : "smooth" });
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
        if (following && (room || settling)) jump();
        else measure();
      });
      resize.observe(el);
      if (inner) resize.observe(inner);
      last = el.scrollTop;
    },
    { immediate: true, flush: "post" },
  );
  onBeforeUnmount(() => resize?.disconnect());

  return { away, onScroll, onReaderInput, follow, toEnd };
}
