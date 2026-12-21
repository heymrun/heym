<script setup lang="ts">
import { onClickOutside } from "@vueuse/core";
import { Bot, FileText, Plus } from "lucide-vue-next";
import { nextTick, onMounted, onUnmounted, ref, type Component } from "vue";

import { onDismissOverlays } from "@/composables/useOverlayBackHandler";
import { cn } from "@/lib/utils";
import type { EvalSuiteType } from "@/types/evals";

const emit = defineEmits<{
  (e: "create", type: EvalSuiteType): void;
}>();

interface SuiteChoice {
  type: EvalSuiteType;
  label: string;
  description: string;
  icon: Component;
}

const CHOICES: SuiteChoice[] = [
  {
    type: "prompt",
    label: "Prompt suite",
    description: "Test a system prompt across models",
    icon: FileText,
  },
  {
    type: "agent",
    label: "Agent suite",
    description: "Check an agent's real runs: tools, latency, cost",
    icon: Bot,
  },
];

const open = ref(false);
const rootRef = ref<HTMLElement | null>(null);
const triggerRef = ref<HTMLButtonElement | null>(null);
const choicesRef = ref<HTMLElement | null>(null);

onClickOutside(rootRef, () => {
  open.value = false;
});

async function toggle(): Promise<void> {
  open.value = !open.value;
  if (!open.value) return;
  await nextTick();
  choicesRef.value?.querySelector("button")?.focus();
}

function create(type: EvalSuiteType): void {
  open.value = false;
  emit("create", type);
}

let unsubscribeDismiss: (() => void) | null = null;

onMounted(() => {
  // Escape and the mobile back button both arrive here.
  unsubscribeDismiss = onDismissOverlays(() => {
    if (!open.value) return;
    open.value = false;
    triggerRef.value?.focus();
  });
});

onUnmounted(() => unsubscribeDismiss?.());
</script>

<template>
  <!-- In the body, so the open choices can cover the page guide button (z-50), which is there too.
       That button owns the corner on desktop and sits higher on phones: this one goes above it
       from `md` up and below it on phones. -->
  <Teleport to="body">
    <div
      ref="rootRef"
      :class="cn(
        'fixed bottom-4 right-4 flex flex-col items-end gap-3 md:bottom-[5.5rem] md:right-5',
        open ? 'z-[55]' : 'z-20',
      )"
    >
      <Transition
        enter-active-class="transition duration-200 ease-out motion-reduce:transition-none"
        enter-from-class="translate-y-2 scale-95 opacity-0"
        leave-active-class="transition duration-150 ease-in motion-reduce:transition-none"
        leave-to-class="translate-y-2 scale-95 opacity-0"
      >
        <div
          v-if="open"
          id="eval-new-suite-choices"
          ref="choicesRef"
          role="group"
          aria-labelledby="eval-new-suite-question"
          class="w-80 max-w-[calc(100vw-2rem)] origin-bottom-right rounded-2xl border border-border bg-popover p-2 text-popover-foreground shadow-2xl"
        >
          <p
            id="eval-new-suite-question"
            class="px-3 pb-2 pt-1.5 text-sm font-semibold"
          >
            What do you want to create?
          </p>
          <button
            v-for="choice in CHOICES"
            :key="choice.type"
            type="button"
            class="flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left transition-colors hover:bg-accent focus-visible:bg-accent focus-visible:outline-none"
            :data-testid="`eval-new-${choice.type}-suite`"
            @click="create(choice.type)"
          >
            <span class="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary">
              <component
                :is="choice.icon"
                class="h-5 w-5"
              />
            </span>
            <span class="min-w-0">
              <span class="block text-sm font-medium">{{ choice.label }}</span>
              <span class="block text-xs text-muted-foreground">{{ choice.description }}</span>
            </span>
          </button>
        </div>
      </Transition>

      <button
        ref="triggerRef"
        type="button"
        class="btn-gradient flex h-14 w-14 items-center justify-center rounded-full text-white shadow-xl transition-transform duration-200 active:scale-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40 focus-visible:ring-offset-2 focus-visible:ring-offset-background"
        aria-label="New suite"
        title="New suite"
        aria-controls="eval-new-suite-choices"
        :aria-expanded="open"
        data-testid="eval-new-suite"
        @click="toggle"
      >
        <Plus :class="cn('h-6 w-6 transition-transform duration-200 motion-reduce:transition-none', open && 'rotate-45')" />
      </button>
    </div>
  </Teleport>
</template>
