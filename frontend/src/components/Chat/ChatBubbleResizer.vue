<script setup lang="ts">
import { ref } from "vue";

import { resizedBubbleWidth } from "@/composables/useBubbleWidths";

/**
 * A message bubble's free edge, dragged to resize it. It goes directly inside the `relative` bubble;
 * the host applies the width it sends, where null is the bubble's own width. Only the pointer's
 * shape shows it, and a line when the keyboard reaches it; a mouse press never focuses it.
 */
const props = defineProps<{ edge: "left" | "right" }>();
const emit = defineEmits<{ resize: [width: number | null] }>();

const KEY_STEP_PX = 32;

const handle = ref<HTMLElement | null>(null);
const shownWidth = ref(0);
let dragging = false;
let startX = 0;
let startWidth = 0;

function measure(): number {
  shownWidth.value = Math.round(handle.value?.parentElement?.getBoundingClientRect().width ?? 0);
  return shownWidth.value;
}

function start(event: PointerEvent): void {
  if (event.button !== 0) return;
  handle.value?.setPointerCapture(event.pointerId);
  dragging = true;
  startX = event.clientX;
  startWidth = measure();
}

function move(event: PointerEvent): void {
  if (!dragging || event.clientX === startX) return;
  emit("resize", resizedBubbleWidth(startWidth, event.clientX - startX, props.edge));
}

function end(event: PointerEvent): void {
  if (!dragging) return;
  dragging = false;
  // The row stops a bubble dragged past it; keep the width it really has.
  if (event.clientX !== startX) emit("resize", measure());
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === "Home") {
    event.preventDefault();
    emit("resize", null);
    return;
  }
  if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
  event.preventDefault();
  const deltaX = event.key === "ArrowRight" ? KEY_STEP_PX : -KEY_STEP_PX;
  emit("resize", resizedBubbleWidth(measure(), deltaX, props.edge));
}
</script>

<template>
  <div
    ref="handle"
    role="separator"
    aria-orientation="vertical"
    aria-label="Resize message"
    :aria-valuenow="shownWidth"
    tabindex="0"
    title="Drag to resize, double-click to reset"
    :class="[
      'group/edge absolute inset-y-0 z-[1] hidden w-3 cursor-ew-resize touch-none select-none items-center justify-center outline-none sm:flex',
      edge === 'right' ? '-right-1.5' : '-left-1.5',
    ]"
    data-testid="chat-bubble-resizer"
    @mousedown.prevent
    @pointerdown="start"
    @pointermove="move"
    @pointerup="end"
    @pointercancel="end"
    @dblclick="emit('resize', null)"
    @focus="measure"
    @keydown="onKeydown"
  >
    <span class="hidden h-8 max-h-[60%] w-1 rounded-full bg-ring group-focus-visible/edge:block" />
  </div>
</template>
