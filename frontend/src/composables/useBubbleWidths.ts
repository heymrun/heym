import { ref, type Ref } from "vue";

const MIN_BUBBLE_WIDTH_PX = 120;

// Shared by every conversation, so a bubble keeps its width when the reader comes back to it.
const widths = ref<Record<string, number>>({});

interface BubbleWidths {
  /** Widths in px of the bubbles the reader resized, by message id. */
  widths: Ref<Record<string, number>>;
  /** Null gives the bubble its own width back. */
  setWidth: (messageId: string, width: number | null) => void;
}

/** The message bubbles the reader dragged wider or narrower, until the page is reloaded. */
export function useBubbleWidths(): BubbleWidths {
  function setWidth(messageId: string, width: number | null): void {
    if (width === null) delete widths.value[messageId];
    else widths.value[messageId] = width;
  }
  return { widths, setWidth };
}

/**
 * The width of a bubble whose free edge moved `deltaX` px: a reply grows to the right, a question
 * to the left. A bubble that starts under the minimum is never forced wider.
 */
export function resizedBubbleWidth(startWidth: number, deltaX: number, edge: "left" | "right"): number {
  const width = startWidth + (edge === "right" ? deltaX : -deltaX);
  return Math.round(Math.max(Math.min(MIN_BUBBLE_WIDTH_PX, startWidth), width));
}
