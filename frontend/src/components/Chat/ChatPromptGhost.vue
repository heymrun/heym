<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, watch } from "vue";

/**
 * The suggested next message as grey text in the message field. It sits over the textarea
 * with the same box and font, so the grey text continues right after what the user typed.
 * `textClass` repeats the textarea's padding, font and line height; `fit` tells the parent
 * how tall the field must be to show the whole suggestion (null: as tall as its text).
 */
const props = defineProps<{
  input: string;
  ghost: string;
  suggestion: string | null;
  hintId: string;
  textClass: string;
}>();
const emit = defineEmits<{ accept: []; fit: [height: number | null] }>();

const overlay = ref<HTMLElement | null>(null);

async function fit(): Promise<void> {
  await nextTick();
  emit("fit", props.ghost && overlay.value ? overlay.value.scrollHeight : null);
}

watch(() => [props.ghost, props.input], fit, { immediate: true });
onBeforeUnmount(() => emit("fit", null));
</script>

<template>
  <div
    v-if="ghost"
    ref="overlay"
    class="pointer-events-none absolute inset-x-0 top-0 whitespace-pre-wrap break-words"
    :class="textClass"
    aria-hidden="true"
    data-testid="chat-next-prompt"
  >
    <span class="invisible">{{ input }}</span><span class="text-muted-foreground/70">{{ ghost }}</span>
    <button
      type="button"
      tabindex="-1"
      class="pointer-events-auto relative top-[3px] ml-1.5 inline-flex h-4 items-center rounded border border-border/70 bg-background/80 px-1 align-top text-[10px] font-medium leading-none text-muted-foreground hover:text-foreground"
      title="Use suggestion (Tab)"
      data-testid="chat-next-prompt-accept"
      @mousedown.prevent
      @click="emit('accept')"
    >
      Tab
    </button>
  </div>
  <span
    v-if="ghost && suggestion"
    :id="hintId"
    class="sr-only"
  >Suggested message: {{ suggestion }}. Press Tab to use it or Escape to dismiss it.</span>
</template>
