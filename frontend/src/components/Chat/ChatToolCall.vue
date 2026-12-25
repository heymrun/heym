<script setup lang="ts">
import { ref } from "vue";
import { Ban, Check, ChevronDown, ChevronRight, Clock3, Loader2, TriangleAlert, Zap } from "lucide-vue-next";

import type { ToolCall } from "@/types/chat";
import { RESTART_STEP } from "@/lib/chatLive";

interface Props {
  toolCall: ToolCall;
}

defineProps<Props>();

const isOpen = ref(false);

function toggle(): void {
  isOpen.value = !isOpen.value;
}

function formatDuration(ms: number | undefined): string {
  if (ms == null) return "";
  if (ms < 1000) return `${Math.round(ms)}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}

function prettyArgs(args: Record<string, unknown>): string {
  if (!args || Object.keys(args).length === 0) return "(no arguments)";
  try {
    return JSON.stringify(args, null, 2);
  } catch {
    return String(args);
  }
}
</script>

<template>
  <p
    v-if="toolCall.name === RESTART_STEP"
    class="my-2 flex items-center gap-3 text-center text-xs text-muted-foreground before:h-px before:min-w-4 before:flex-1 before:bg-muted-foreground/30 after:h-px after:min-w-4 after:flex-1 after:bg-muted-foreground/30"
    data-testid="chat-restart-line"
  >
    {{ toolCall.label }}
  </p>
  <div
    v-else
    class="chat-tool-call rounded-lg border text-xs"
    :class="{
      'border-border/40 bg-muted/40': toolCall.status === 'running' || toolCall.status === 'success' || toolCall.status === 'cancelled' || toolCall.status === 'pending',
      'border-destructive/40 bg-destructive/5': toolCall.status === 'error' || toolCall.status === 'timeout',
      'border-primary/30 bg-primary/5': toolCall.status === 'compressed',
    }"
  >
    <button
      type="button"
      class="w-full flex items-center gap-2 px-3 py-2 text-left text-muted-foreground hover:text-foreground transition-colors"
      @click="toggle"
    >
      <component
        :is="isOpen ? ChevronDown : ChevronRight"
        class="w-3.5 h-3.5 shrink-0"
      />
      <Loader2
        v-if="toolCall.status === 'running'"
        class="w-3.5 h-3.5 shrink-0 animate-spin text-primary"
      />
      <Check
        v-else-if="toolCall.status === 'success'"
        class="w-3.5 h-3.5 shrink-0 text-emerald-600 dark:text-emerald-400"
      />
      <TriangleAlert
        v-else-if="toolCall.status === 'error'"
        class="w-3.5 h-3.5 shrink-0 text-destructive"
      />
      <Ban
        v-else-if="toolCall.status === 'cancelled'"
        class="w-3.5 h-3.5 shrink-0 text-muted-foreground"
      />
      <Clock3
        v-else-if="toolCall.status === 'pending'"
        class="w-3.5 h-3.5 shrink-0 text-amber-600 dark:text-amber-400"
      />
      <TriangleAlert
        v-else-if="toolCall.status === 'timeout'"
        class="w-3.5 h-3.5 shrink-0 text-destructive"
      />
      <Zap
        v-else
        class="w-3.5 h-3.5 shrink-0 text-primary"
      />
      <span class="chat-tool-call-label flex-1 truncate">{{ toolCall.label }}</span>
      <span
        v-if="toolCall.elapsed_ms != null"
        class="text-[10px] opacity-70 tabular-nums shrink-0"
      >{{ formatDuration(toolCall.elapsed_ms) }}</span>
    </button>
    <p
      v-if="toolCall.status === 'running' && toolCall.progress"
      class="-mt-1 truncate pb-2 pl-14 pr-3 text-[11px] text-muted-foreground"
      data-testid="chat-tool-call-progress"
    >
      {{ toolCall.progress }}
    </p>
    <div
      v-if="isOpen"
      class="border-t border-border/30 px-3 py-2 space-y-2"
    >
      <div>
        <p class="text-[10px] uppercase tracking-wide text-muted-foreground/70 mb-1">
          Arguments
        </p>
        <pre class="max-h-64 overflow-auto rounded bg-background/60 p-2 text-[11px] leading-snug">{{ prettyArgs(toolCall.args) }}</pre>
      </div>
      <div v-if="toolCall.response_summary">
        <p class="text-[10px] uppercase tracking-wide text-muted-foreground/70 mb-1">
          Result
        </p>
        <p class="text-[11px] whitespace-pre-wrap break-words text-foreground/80">
          {{ toolCall.response_summary }}
        </p>
      </div>
    </div>
  </div>
</template>
