<script setup lang="ts">
import { computed, ref } from "vue";
import { ChevronLeft, ChevronRight, Loader2, RefreshCw } from "lucide-vue-next";

import type { Message } from "@/types/chat";

import Button from "@/components/ui/Button.vue";
import Dialog from "@/components/ui/Dialog.vue";

/**
 * Regenerate and the version switcher of the latest reply. A reply that took actions asks
 * first and lists them: the new answer never runs them again.
 */
const props = defineProps<{
  message: Message;
  /** Why Regenerate and switching are off now (a reply running, no model), or null. */
  blockedReason: string | null;
  busy: boolean;
}>();
const emit = defineEmits<{ regenerate: []; select: [version: number] }>();

const confirming = ref(false);
const version = computed((): number => props.message.version ?? 1);
const count = computed((): number => props.message.version_count ?? 1);
const actions = computed((): string[] => props.message.taken_actions ?? []);

function regenerate(): void {
  if (props.blockedReason || props.busy) return;
  if (actions.value.length > 0) {
    confirming.value = true;
    return;
  }
  emit("regenerate");
}

function confirm(): void {
  confirming.value = false;
  emit("regenerate");
}
</script>

<template>
  <div
    class="flex items-center gap-0.5 text-[11px] leading-4 text-muted-foreground"
    data-testid="chat-reply-versions"
  >
    <template v-if="count > 1">
      <button
        type="button"
        class="flex h-4 w-4 items-center justify-center rounded hover:bg-muted hover:text-foreground disabled:pointer-events-none disabled:opacity-40"
        aria-label="Previous version"
        :title="blockedReason ?? 'Previous version'"
        :disabled="version <= 1 || Boolean(blockedReason) || busy"
        @click="emit('select', version - 1)"
      >
        <ChevronLeft class="h-3 w-3" />
      </button>
      <span
        class="min-w-[2rem] text-center tabular-nums"
        :title="`Version ${version} of ${count}. The next message continues from the version shown.`"
        aria-live="polite"
        data-testid="chat-reply-version"
      >{{ version }} / {{ count }}</span>
      <button
        type="button"
        class="flex h-4 w-4 items-center justify-center rounded hover:bg-muted hover:text-foreground disabled:pointer-events-none disabled:opacity-40"
        aria-label="Next version"
        :title="blockedReason ?? 'Next version'"
        :disabled="version >= count || Boolean(blockedReason) || busy"
        @click="emit('select', version + 1)"
      >
        <ChevronRight class="h-3 w-3" />
      </button>
    </template>
    <button
      type="button"
      class="inline-flex h-4 items-center gap-1 rounded px-1 hover:bg-muted hover:text-foreground disabled:pointer-events-none disabled:opacity-40"
      :title="blockedReason ?? 'Write a new answer to the same message'"
      aria-label="Regenerate reply"
      data-testid="chat-regenerate"
      :disabled="Boolean(blockedReason) || busy"
      @click="regenerate"
    >
      <Loader2
        v-if="busy"
        class="h-3 w-3 animate-spin"
      />
      <RefreshCw
        v-else
        class="h-3 w-3"
      />
      Regenerate
    </button>
    <Dialog
      :open="confirming"
      title="Regenerate this reply?"
      size="md"
      @close="confirming = false"
    >
      <div
        class="space-y-3 text-sm"
        data-testid="chat-regenerate-confirm"
      >
        <p>This reply already took these actions:</p>
        <ul class="list-disc space-y-1 pl-5 text-muted-foreground">
          <li
            v-for="action in actions"
            :key="action"
          >
            {{ action }}
          </li>
        </ul>
        <p class="text-muted-foreground">
          The new answer will not run them again: tools that change anything stay off for it.
          To run something again, ask for it in a new message.
        </p>
        <div class="flex justify-end gap-2 pt-1">
          <Button
            variant="outline"
            @click="confirming = false"
          >
            Cancel
          </Button>
          <Button @click="confirm">
            Regenerate
          </Button>
        </div>
      </div>
    </Dialog>
  </div>
</template>
