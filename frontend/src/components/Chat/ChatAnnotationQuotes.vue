<script setup lang="ts">
import type { ChatAnnotation } from "@/lib/chatAnnotations";

/** The passages a sent message annotated, each with its note. */
withDefaults(
  defineProps<{
    annotations: readonly ChatAnnotation[];
    /** `message` sits on the primary-colored user bubble. */
    variant?: "message" | "plain";
  }>(),
  { variant: "message" },
);
</script>

<template>
  <ol
    class="flex min-w-0 flex-col gap-1.5"
    data-testid="chat-annotation-quotes"
  >
    <li
      v-for="(item, index) in annotations"
      :key="index"
      class="min-w-0 text-xs leading-5"
    >
      <p
        :class="[
          'line-clamp-3 whitespace-pre-wrap break-words border-l-2 pl-2 italic',
          variant === 'message'
            ? 'border-primary-foreground/50 text-primary-foreground/80'
            : 'border-primary/50 text-muted-foreground',
        ]"
        :title="item.quote"
      >
        {{ item.quote }}
      </p>
      <p
        v-if="item.note"
        class="mt-0.5 whitespace-pre-wrap break-words pl-2.5"
      >
        {{ item.note }}
      </p>
    </li>
  </ol>
</template>
