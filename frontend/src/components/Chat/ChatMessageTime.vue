<script setup lang="ts">
import { computed } from "vue";

import { formatMessageTime, formatMessageTimeTitle, formatReplyDuration } from "@/lib/messageTime";

// Heym Work renders this too, so it imports nothing but the API-free helpers.
interface Props {
  createdAt: string;
  /** The question's time; set on a reply to show how long it took. */
  repliedFrom?: string | null;
  align?: "start" | "end";
}

const props = withDefaults(defineProps<Props>(), { repliedFrom: null, align: "start" });

const label = computed((): string => formatMessageTime(props.createdAt));
const title = computed((): string => formatMessageTimeTitle(props.createdAt));
const duration = computed((): string | null =>
  props.repliedFrom ? formatReplyDuration(props.repliedFrom, props.createdAt) : null,
);
</script>

<template>
  <p
    v-if="label"
    :class="[
      'px-1 text-[11px] leading-4 text-muted-foreground tabular-nums',
      align === 'end' ? 'text-right' : 'text-left',
    ]"
    data-testid="chat-message-time"
  >
    <time
      :datetime="createdAt"
      :title="title"
    >{{ label }}</time>
    <!-- The separator is text, so copied and read-aloud text keeps the space. -->
    <span
      v-if="duration"
      :title="`Replied in ${duration}`"
    >{{ ` · ${duration}` }}</span>
  </p>
</template>
