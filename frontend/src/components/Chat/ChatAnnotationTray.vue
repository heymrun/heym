<script setup lang="ts">
import { nextTick, ref } from "vue";
import { Pencil, X } from "lucide-vue-next";

import type { ChatAnnotation } from "@/lib/chatAnnotations";

/** The passages marked so far, above the message box; they go with the next message. */
const annotations = defineModel<ChatAnnotation[]>({ required: true });
const emit = defineEmits<{ edited: [] }>();

const editing = ref<number | null>(null);
const draft = ref("");
const field = ref<HTMLTextAreaElement[] | HTMLTextAreaElement | null>(null);

async function edit(index: number): Promise<void> {
  editing.value = index;
  draft.value = annotations.value[index]?.note ?? "";
  await nextTick();
  const textarea = Array.isArray(field.value) ? field.value[0] : field.value;
  textarea?.focus();
  textarea?.setSelectionRange(draft.value.length, draft.value.length);
}

function save(): void {
  const index = editing.value;
  if (index === null) return;
  annotations.value = annotations.value.map((item, at) =>
    at === index ? { ...item, note: draft.value.trim() } : item,
  );
  editing.value = null;
  emit("edited");
}

function cancel(): void {
  editing.value = null;
  emit("edited");
}

function remove(index: number): void {
  if (editing.value === index) editing.value = null;
  annotations.value = annotations.value.filter((_, at) => at !== index);
  emit("edited");
}

function clear(): void {
  editing.value = null;
  annotations.value = [];
  emit("edited");
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === "Escape") {
    event.preventDefault();
    event.stopPropagation();
    cancel();
  } else if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    event.stopPropagation();
    save();
  }
}
</script>

<template>
  <section
    v-if="annotations.length > 0"
    aria-label="Annotations for the next message"
    class="rounded-xl border border-border/60 bg-card/80 p-2"
    data-testid="chat-annotation-tray"
  >
    <div class="flex items-center justify-between gap-2 px-1">
      <p class="text-xs font-medium text-muted-foreground">
        {{ annotations.length }} {{ annotations.length === 1 ? "annotation" : "annotations" }} · sent with your next message
      </p>
      <button
        type="button"
        class="rounded px-1.5 py-0.5 text-xs text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
        @click="clear"
      >
        Clear
      </button>
    </div>
    <ol class="mt-1.5 flex max-h-48 flex-col gap-1.5 overflow-y-auto">
      <li
        v-for="(item, index) in annotations"
        :key="`${index}-${item.quote.slice(0, 24)}`"
        class="group/annotation flex min-w-0 items-start gap-2 rounded-lg bg-muted/50 px-2 py-1.5"
        data-testid="chat-annotation-item"
      >
        <span
          class="mt-0.5 flex h-4 min-w-4 shrink-0 items-center justify-center rounded-full bg-primary px-1 text-[10px] font-semibold text-primary-foreground"
          aria-hidden="true"
        >{{ index + 1 }}</span>
        <div class="min-w-0 flex-1">
          <p
            class="line-clamp-2 whitespace-pre-wrap break-words border-l-2 border-primary/50 pl-2 text-xs italic text-muted-foreground"
            :title="item.quote"
          >
            {{ item.quote }}
          </p>
          <textarea
            v-if="editing === index"
            ref="field"
            v-model="draft"
            rows="2"
            aria-label="Edit the note"
            class="mt-1 w-full resize-none rounded-md border border-input bg-background px-2 py-1 text-xs leading-5 focus:outline-none focus:ring-2 focus:ring-ring"
            data-heym-inline-edit
            @keydown="onKeydown"
            @blur="save"
          />
          <button
            v-else
            type="button"
            class="mt-0.5 block w-full whitespace-pre-wrap break-words rounded text-left text-xs leading-5 transition-colors hover:bg-muted"
            :class="item.note ? 'text-foreground' : 'italic text-muted-foreground'"
            :aria-label="`Edit the note on annotation ${index + 1}`"
            @click="edit(index)"
          >
            {{ item.note || "Add a note" }}
          </button>
        </div>
        <div class="flex shrink-0 items-center gap-0.5">
          <button
            v-if="editing !== index"
            type="button"
            class="rounded p-0.5 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
            :aria-label="`Edit annotation ${index + 1}`"
            @click="edit(index)"
          >
            <Pencil class="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            class="rounded p-0.5 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
            :aria-label="`Remove annotation ${index + 1}`"
            @mousedown.prevent
            @click="remove(index)"
          >
            <X class="h-3.5 w-3.5" />
          </button>
        </div>
      </li>
    </ol>
  </section>
</template>
