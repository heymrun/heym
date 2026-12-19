<script setup lang="ts">
import { ArrowDown } from "lucide-vue-next";

/** The round arrow over a conversation's lower edge that brings a reader back to its end. */
defineProps<{ visible: boolean }>();
const emit = defineEmits<{ click: [] }>();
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
      aria-label="Scroll to the latest message"
      title="Scroll to the latest message"
      data-testid="chat-scroll-down"
      @click="emit('click')"
    >
      <ArrowDown class="h-4 w-4" />
    </button>
  </Transition>
</template>
