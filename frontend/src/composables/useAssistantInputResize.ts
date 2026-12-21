import { computed, nextTick, onBeforeUnmount, ref, watch, type ComputedRef, type Ref } from "vue";
import { useResizeObserver } from "@vueuse/core";

/** The input area (message box, YOLO line and buttons) may take this share of the panel. */
export const ASSISTANT_INPUT_MAX_PANEL_SHARE = 0.6;
/** Without dragging, the message box grows with its text up to this many times its default height. */
export const ASSISTANT_INPUT_GROWTH = 5;

/**
 * Keep a dragged message-box height between its default and the height at which the whole
 * input area reaches 60% of the panel. `chromeHeight` is the part of the input area that is
 * not the message box.
 */
export function clampAssistantInputHeight(
  height: number,
  minHeight: number,
  panelHeight: number,
  chromeHeight: number,
): number {
  const maxHeight = Math.max(
    minHeight,
    Math.floor(panelHeight * ASSISTANT_INPUT_MAX_PANEL_SHARE) - chromeHeight,
  );
  return Math.min(Math.max(height, minHeight), maxHeight);
}

/** The height the text asks for, at most five times the default; null when the default is enough. */
export function assistantInputHeightForText(neededHeight: number, minHeight: number): number | null {
  if (neededHeight <= minHeight) return null;
  return Math.min(neededHeight, minHeight * ASSISTANT_INPUT_GROWTH);
}

export interface AssistantInputResize {
  /** The dragged height in px, else the one the text needs, or null for the default two rows. */
  height: ComputedRef<number | null>;
  resizing: Ref<boolean>;
  onHandlePointerDown: (event: PointerEvent) => void;
  /** Forget the dragged height and follow the text again. */
  resetHeight: () => void;
}

/**
 * The AI Assistant's message box grows with its text, such as a long pasted one, and the top
 * edge of its input area drags it taller. A dragged height wins over the text and lasts for
 * the session only.
 */
export function useAssistantInputResize(
  textarea: Ref<HTMLTextAreaElement | null>,
  inputArea: Ref<HTMLElement | null>,
  panel: Ref<HTMLElement | null>,
  text: Ref<string>,
): AssistantInputResize {
  const dragged = ref<number | null>(null);
  const fitted = ref<number | null>(null);
  const height = computed(() => dragged.value ?? fitted.value);
  const resizing = ref(false);
  let minHeight = 0;
  let startY = 0;
  let startHeight = 0;

  function clamp(next: number): number {
    const box = textarea.value;
    const area = inputArea.value;
    const chromeHeight = box && area ? area.offsetHeight - box.offsetHeight : 0;
    const panelHeight = panel.value?.clientHeight ?? window.innerHeight;
    return clampAssistantInputHeight(next, minHeight, panelHeight, chromeHeight);
  }

  /** Measure the box at its own two rows: that is its default height, and the text's need. */
  function fit(): void {
    const box = textarea.value;
    if (!box) return;
    const shown = box.style.height;
    box.style.height = "auto";
    minHeight = box.offsetHeight;
    const needed = box.scrollHeight + box.offsetHeight - box.clientHeight;
    // Vue sets the height again only when it changes.
    box.style.height = shown;
    if (minHeight === 0) return;
    const wanted = assistantInputHeightForText(needed, minHeight);
    fitted.value = wanted === null ? null : clamp(wanted);
  }

  function resetHeight(): void {
    dragged.value = null;
    fit();
  }

  function onPointerMove(event: PointerEvent): void {
    // Dragging up (a smaller clientY) makes the box taller.
    dragged.value = clamp(startHeight + (startY - event.clientY));
  }

  function stop(): void {
    resizing.value = false;
    window.removeEventListener("pointermove", onPointerMove);
    window.removeEventListener("pointerup", stop);
    window.removeEventListener("pointercancel", stop);
  }

  function onHandlePointerDown(event: PointerEvent): void {
    const box = textarea.value;
    if (!box) return;
    event.preventDefault();
    // The default two-row height is the floor.
    if (minHeight === 0) fit();
    startY = event.clientY;
    startHeight = box.offsetHeight;
    resizing.value = true;
    window.addEventListener("pointermove", onPointerMove);
    window.addEventListener("pointerup", stop);
    window.addEventListener("pointercancel", stop);
  }

  watch([text, textarea], () => void nextTick(fit), { flush: "post" });
  // A smaller panel lowers the ceiling, and a narrower one wraps the text into more lines.
  useResizeObserver(panel, () => {
    if (dragged.value !== null) dragged.value = clamp(dragged.value);
    fit();
  });

  onBeforeUnmount(stop);

  return { height, resizing, onHandlePointerDown, resetHeight };
}
