<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from "vue";
import { MessageSquareQuote } from "lucide-vue-next";

import { annotationQuote, type ChatAnnotation } from "@/lib/chatAnnotations";

/**
 * Selecting text inside a `[data-annotatable]` element of `root` offers an Annotate button; it
 * opens a small dialog for a note on the passage, and Add hands both to the parent's tray.
 */
const props = withDefaults(defineProps<{ root: HTMLElement | null; disabled?: boolean }>(), {
  disabled: false,
});
const emit = defineEmits<{ add: [annotation: ChatAnnotation] }>();

const POPOVER_WIDTH = 320;
const MARGIN = 8;
const HIGHLIGHT = "heym-chat-annotate";

const quote = ref("");
const rect = ref<DOMRect | null>(null);
const open = ref(false);
const note = ref("");
const buttonRef = ref<HTMLButtonElement | null>(null);
const popoverRef = ref<HTMLElement | null>(null);
const noteRef = ref<HTMLTextAreaElement | null>(null);
const popoverHeight = ref(200);
let range: Range | null = null;
let pressing = false;
let timer: ReturnType<typeof setTimeout> | null = null;

const buttonStyle = computed((): Record<string, string> | undefined => {
  const box = rect.value;
  if (!box) return undefined;
  const top = box.top - 40 < MARGIN ? box.bottom + MARGIN : box.top - 40;
  const left = Math.min(Math.max(box.left + box.width / 2 - 52, MARGIN), window.innerWidth - 112);
  return { top: `${top}px`, left: `${left}px` };
});

const popoverStyle = computed((): Record<string, string> | undefined => {
  const box = rect.value;
  if (!box) return undefined;
  const width = Math.min(POPOVER_WIDTH, window.innerWidth - MARGIN * 2);
  const below = box.bottom + MARGIN;
  const fitsBelow = below + popoverHeight.value <= window.innerHeight - MARGIN;
  const top = fitsBelow ? below : Math.max(MARGIN, box.top - MARGIN - popoverHeight.value);
  const left = Math.min(
    Math.max(box.left + box.width / 2 - width / 2, MARGIN),
    window.innerWidth - width - MARGIN,
  );
  return { top: `${top}px`, left: `${left}px`, width: `${width}px` };
});

function inRoot(node: Node | null): boolean {
  const el = node instanceof Element ? node : node?.parentElement ?? null;
  const host = el?.closest("[data-annotatable]") ?? null;
  return Boolean(host && props.root?.contains(host));
}

// While the dialog is open the passage stays marked, where the browser can (CSS highlights).
function highlight(target: Range | null): void {
  if (typeof CSS === "undefined" || !CSS.highlights || typeof Highlight === "undefined") return;
  if (target) CSS.highlights.set(HIGHLIGHT, new Highlight(target));
  else CSS.highlights.delete(HIGHLIGHT);
}

function hide(): void {
  quote.value = "";
  rect.value = null;
  range = null;
  highlight(null);
}

function read(): void {
  if (open.value) return;
  const selection = window.getSelection();
  if (props.disabled || !selection || selection.isCollapsed || selection.rangeCount === 0) {
    hide();
    return;
  }
  const current = selection.getRangeAt(0);
  const text = annotationQuote(selection.toString());
  if (!text || !inRoot(current.startContainer) || !inRoot(current.endContainer)) {
    hide();
    return;
  }
  range = current.cloneRange();
  quote.value = text;
  rect.value = range.getBoundingClientRect();
}

function schedule(): void {
  if (timer) clearTimeout(timer);
  timer = setTimeout(() => {
    timer = null;
    if (!pressing) read();
  }, 120);
}

function inside(target: EventTarget | null): boolean {
  return target instanceof Node && Boolean(buttonRef.value?.contains(target) || popoverRef.value?.contains(target));
}

function onPointerDown(event: PointerEvent): void {
  if (inside(event.target)) return;
  if (open.value) {
    // A note being written stays; an empty dialog closes like any popover.
    if (!note.value.trim()) close();
    return;
  }
  pressing = true;
}

function onPointerUp(): void {
  pressing = false;
  schedule();
}

// The selection moves with the conversation; the button and the dialog move with it.
function reposition(): void {
  if (!range) return;
  const box = range.getBoundingClientRect();
  if (box.width === 0 && box.height === 0) {
    if (open.value) return;
    hide();
    return;
  }
  rect.value = box;
}

async function start(): Promise<void> {
  if (!range || !quote.value) return;
  open.value = true;
  note.value = "";
  highlight(range);
  window.getSelection()?.removeAllRanges();
  await nextTick();
  popoverHeight.value = popoverRef.value?.offsetHeight ?? popoverHeight.value;
  noteRef.value?.focus();
}

function close(): void {
  open.value = false;
  note.value = "";
  hide();
}

function add(): void {
  if (!quote.value) return;
  emit("add", { quote: quote.value, note: note.value.trim() });
  close();
}

function onNoteKeydown(event: KeyboardEvent): void {
  if (event.key === "Escape") {
    event.preventDefault();
    event.stopPropagation();
    close();
    return;
  }
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    event.stopPropagation();
    add();
  }
}

onMounted(() => {
  document.addEventListener("selectionchange", schedule);
  document.addEventListener("pointerdown", onPointerDown, true);
  document.addEventListener("pointerup", onPointerUp, true);
  document.addEventListener("pointercancel", onPointerUp, true);
  window.addEventListener("scroll", reposition, true);
  window.addEventListener("resize", reposition);
});

onBeforeUnmount(() => {
  if (timer) clearTimeout(timer);
  document.removeEventListener("selectionchange", schedule);
  document.removeEventListener("pointerdown", onPointerDown, true);
  document.removeEventListener("pointerup", onPointerUp, true);
  document.removeEventListener("pointercancel", onPointerUp, true);
  window.removeEventListener("scroll", reposition, true);
  window.removeEventListener("resize", reposition);
  highlight(null);
});
</script>

<template>
  <Teleport to="body">
    <button
      v-if="rect && quote && !open"
      ref="buttonRef"
      type="button"
      class="fixed z-[130] inline-flex h-8 items-center gap-1.5 rounded-full border border-border bg-card px-3 text-xs font-medium text-foreground shadow-lg transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      :style="buttonStyle"
      data-testid="chat-annotate-button"
      @mousedown.prevent
      @click="start"
    >
      <MessageSquareQuote class="h-3.5 w-3.5" />
      Annotate
    </button>
    <div
      v-if="open && rect"
      ref="popoverRef"
      role="dialog"
      aria-label="Annotate the selected text"
      class="fixed z-[130] flex flex-col gap-2 rounded-xl border border-border bg-popover p-3 text-popover-foreground shadow-xl"
      :style="popoverStyle"
      data-testid="chat-annotate-dialog"
    >
      <blockquote
        class="max-h-24 overflow-y-auto whitespace-pre-wrap break-words border-l-2 border-primary/60 pl-2 text-xs leading-relaxed text-muted-foreground"
      >
        {{ quote }}
      </blockquote>
      <textarea
        ref="noteRef"
        v-model="note"
        rows="3"
        aria-label="Your note on the selected text"
        placeholder="Add a note about this part..."
        class="w-full resize-none rounded-lg border border-input bg-background px-2.5 py-2 text-sm leading-5 placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring"
        data-heym-inline-edit
        @keydown="onNoteKeydown"
      />
      <div class="flex items-center justify-between gap-2">
        <span class="text-[11px] text-muted-foreground">Enter adds · Esc cancels</span>
        <div class="flex items-center gap-1.5">
          <button
            type="button"
            class="h-7 rounded-md px-2.5 text-xs font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
            @click="close"
          >
            Cancel
          </button>
          <button
            type="button"
            class="h-7 rounded-md bg-primary px-2.5 text-xs font-medium text-primary-foreground transition-colors hover:bg-primary/90"
            data-testid="chat-annotate-add"
            @click="add"
          >
            Add
          </button>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style>
/* Amber reads on the muted answer bubbles and on the primary question bubbles alike. */
::highlight(heym-chat-annotate) {
  background-color: rgb(250 204 21 / 0.45);
  color: inherit;
}
</style>
