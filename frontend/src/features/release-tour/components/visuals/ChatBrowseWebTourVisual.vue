<script setup lang="ts">
import { computed } from "vue";
import { Check, Globe, Image, MousePointer2 } from "lucide-vue-next";

import { useCycleStep } from "@/features/release-tour/useCycleStep";

// Mock UI only. 0: the page opens · 1: Chat scrolls to the plans · 2: it clicks one ·
// 3: the screenshot is in the reply. The page never moves outside the frame: a scroll
// swaps its content, because the tour E2E fails on anything drawn outside it.
const step = useCycleStep(4, 1700);

const POINTER = [
  { left: "50%", top: "38%" },
  { left: "78%", top: "52%" },
  { left: "50%", top: "58%" },
  { left: "50%", top: "58%" },
];

const pointer = computed(() => POINTER[step.value]);
const address = computed((): string => (step.value === 0 ? "example.com" : "example.com/pricing"));
const live = computed((): boolean => step.value < 3);
</script>

<template>
  <div class="flex h-full w-full flex-col gap-2 rounded-lg bg-card p-3 text-xs">
    <p class="ml-auto w-fit max-w-[92%] shrink-0 rounded-xl bg-primary px-2.5 py-1.5 text-primary-foreground">
      Find the Team plan and send me a screenshot
    </p>

    <div class="flex min-h-0 flex-1 flex-col overflow-hidden rounded-md border border-border">
      <div class="flex shrink-0 items-center gap-1.5 border-b border-border px-2 py-1 text-[10px] text-muted-foreground">
        <Globe class="size-3" />
        <span class="font-mono">{{ address }}</span>
        <span class="ml-auto inline-flex items-center gap-1">
          <span
            class="size-1.5 rounded-full"
            :class="live ? 'animate-pulse bg-emerald-500 motion-reduce:animate-none' : 'bg-muted-foreground/50'"
          />
          {{ live ? "Live" : "Finished" }}
        </span>
      </div>

      <div
        class="relative min-h-0 flex-1 bg-background p-2"
        aria-hidden="true"
      >
        <div
          v-if="step === 0"
          class="flex h-full flex-col items-center justify-center gap-1.5"
        >
          <span class="h-2 w-28 rounded bg-foreground/70" />
          <span class="h-1.5 w-40 rounded bg-muted-foreground/30" />
          <span class="mt-1 rounded bg-primary/80 px-2 py-0.5 text-[9px] text-primary-foreground">See plans</span>
        </div>
        <div
          v-else
          class="grid h-full grid-cols-3 gap-1.5"
        >
          <div
            v-for="plan in ['Starter', 'Team', 'Company']"
            :key="plan"
            class="flex flex-col gap-1 rounded border p-1.5 transition-colors duration-300 motion-reduce:transition-none"
            :class="plan === 'Team' && step >= 2 ? 'border-primary bg-primary/10' : 'border-border'"
          >
            <span class="text-[10px] font-medium text-foreground">{{ plan }}</span>
            <span class="h-1.5 w-full rounded bg-muted-foreground/25" />
            <span class="h-1.5 w-2/3 rounded bg-muted-foreground/25" />
          </div>
        </div>

        <span
          v-if="live"
          class="absolute transition-[left,top] duration-700 ease-out motion-reduce:transition-none"
          :style="pointer"
        >
          <span
            v-if="step === 2"
            class="absolute -left-1.5 -top-1.5 size-4 animate-ping rounded-full bg-primary/40 motion-reduce:animate-none"
          />
          <MousePointer2 class="relative size-4 fill-primary text-background" />
        </span>

        <Transition
          enter-active-class="transition-opacity duration-300 ease-out motion-reduce:transition-none"
          enter-from-class="opacity-0"
        >
          <p
            v-if="!live"
            class="absolute inset-x-2 bottom-2 flex items-center gap-1.5 rounded-md border border-border bg-popover px-2 py-1 text-popover-foreground shadow-sm"
          >
            <Image class="size-3 text-muted-foreground" />
            team-plan.png
            <span class="text-muted-foreground">Saved to Drive</span>
            <Check class="ml-auto size-3 text-green-600 dark:text-green-400" />
          </p>
        </Transition>
      </div>
    </div>
  </div>
</template>
