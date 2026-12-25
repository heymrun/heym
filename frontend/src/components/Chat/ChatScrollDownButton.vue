<script setup lang="ts">
import { computed } from "vue";
import { ArrowDown } from "lucide-vue-next";

/**
 * The round arrow over a conversation's lower edge that brings a reader back to its end. With
 * `fresh` a dot beside it says that messages arrived there while they were away.
 */
const props = defineProps<{ visible: boolean; fresh?: boolean }>();
const emit = defineEmits<{ click: [] }>();

const label = computed((): string =>
  props.fresh ? "New messages: scroll to the latest message" : "Scroll to the latest message",
);
</script>

<template>
  <Transition
    enter-active-class="transition-opacity duration-150"
    enter-from-class="opacity-0"
    leave-active-class="transition-opacity duration-150"
    leave-to-class="opacity-0"
  >
    <button
      v-if="visible"
      type="button"
      class="absolute bottom-3 left-1/2 z-10 inline-flex h-9 w-9 -translate-x-1/2 items-center justify-center rounded-full border border-border bg-card text-foreground shadow-md transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      :aria-label="label"
      :title="label"
      data-testid="chat-scroll-down"
      @click="emit('click')"
    >
      <ArrowDown class="h-4 w-4" />
      <span
        v-if="fresh"
        class="absolute -right-0.5 -top-0.5 h-3 w-3 rounded-full border-2 border-background bg-primary"
        data-testid="chat-new-messages"
      />
    </button>
  </Transition>
</template>
