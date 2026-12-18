<script setup lang="ts">
import { Check, Copy, Pencil, Square, Volume2 } from "lucide-vue-next";

/** Read aloud, Edit and Copy of one message, on the line of its time. */
withDefaults(
  defineProps<{
    reading: boolean;
    copied: boolean;
    /** Only the reader's own messages are edited. */
    editable?: boolean;
    /** Why Edit is off right now, or null. */
    editBlockedReason?: string | null;
  }>(),
  { editable: false, editBlockedReason: null },
);
const emit = defineEmits<{ read: []; edit: []; copy: [] }>();

const ACTION =
  "flex h-6 w-6 items-center justify-center rounded-md transition-colors hover:bg-muted hover:text-foreground disabled:cursor-not-allowed disabled:opacity-40";
</script>

<template>
  <div
    class="flex items-center text-muted-foreground"
    data-testid="chat-message-actions"
  >
    <button
      type="button"
      :class="ACTION"
      :title="reading ? 'Stop' : 'Read aloud'"
      :aria-label="reading ? 'Stop reading' : 'Read message aloud'"
      @click="emit('read')"
    >
      <Square
        v-if="reading"
        class="h-3.5 w-3.5"
      />
      <Volume2
        v-else
        class="h-3.5 w-3.5"
      />
    </button>
    <button
      v-if="editable"
      type="button"
      :class="ACTION"
      :title="editBlockedReason ?? 'Edit'"
      aria-label="Edit message"
      data-testid="chat-message-edit"
      :disabled="Boolean(editBlockedReason)"
      @click="emit('edit')"
    >
      <Pencil class="h-3.5 w-3.5" />
    </button>
    <button
      type="button"
      :class="ACTION"
      :title="copied ? 'Copied' : 'Copy'"
      :aria-label="copied ? 'Copied' : 'Copy message'"
      @click="emit('copy')"
    >
      <Check
        v-if="copied"
        class="h-3.5 w-3.5"
      />
      <Copy
        v-else
        class="h-3.5 w-3.5"
      />
    </button>
  </div>
</template>
