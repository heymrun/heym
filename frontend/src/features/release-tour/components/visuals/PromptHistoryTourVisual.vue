<script setup lang="ts">
import { computed } from "vue";
import { Check } from "lucide-vue-next";

import { useCycleStep } from "@/features/release-tour/useCycleStep";

// Mock UI only. 0: recorded runs, nothing picked · 1: one picked · 2: two picked · 3: added.
const step = useCycleStep(4, 1600);

interface MockRun {
  input: string;
  output: string;
  usedTools: boolean;
  /** The step that picks this run; null leaves it out. */
  pickedAt: number | null;
}

const RUNS: MockRun[] = [
  { input: "When will my order arrive?", output: "It is due on Friday.", usedTools: false, pickedAt: 1 },
  { input: "Can I change my address?", output: "Yes, until the order ships.", usedTools: false, pickedAt: null },
  { input: "Where is order 1042?", output: "It left the warehouse today.", usedTools: true, pickedAt: 2 },
];

function isPicked(run: MockRun): boolean {
  return run.pickedAt !== null && step.value >= run.pickedAt;
}

const pickedCount = computed((): number => RUNS.filter(isPicked).length);
const added = computed((): boolean => step.value === 3);
const buttonLabel = computed((): string => {
  if (added.value) return `${pickedCount.value} cases added`;
  return pickedCount.value > 0 ? `Import (${pickedCount.value})` : "Import";
});
</script>

<template>
  <div class="flex h-full w-full flex-col justify-between bg-card p-3 text-[11px] leading-4">
    <div class="flex items-center justify-between gap-2">
      <span class="text-xs font-semibold text-foreground">Import from History</span>
      <span class="truncate text-muted-foreground">Support workflow · Agent</span>
    </div>

    <div class="space-y-1.5">
      <div
        v-for="run in RUNS"
        :key="run.input"
        class="flex items-center gap-2 rounded-md border px-2 py-0.5 transition-colors duration-300 motion-reduce:transition-none"
        :class="isPicked(run) ? 'border-primary bg-primary/10' : 'border-border'"
      >
        <span
          class="flex size-3.5 shrink-0 items-center justify-center rounded border transition-colors duration-300 motion-reduce:transition-none"
          :class="isPicked(run) ? 'border-primary bg-primary text-primary-foreground' : 'border-muted-foreground/40'"
        >
          <Check
            v-if="isPicked(run)"
            class="size-2.5"
          />
        </span>
        <span class="min-w-0 flex-1">
          <span class="block truncate text-foreground">{{ run.input }}</span>
          <span class="block truncate text-muted-foreground">{{ run.output }}</span>
        </span>
        <span
          v-if="run.usedTools"
          class="shrink-0 rounded bg-amber-500/15 px-1.5 font-medium text-amber-700 dark:text-amber-300"
        >
          Used tools
        </span>
      </div>
    </div>

    <div class="flex items-center justify-between gap-2">
      <span class="text-muted-foreground">{{ pickedCount }} of {{ RUNS.length }} selected</span>
      <span
        class="inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium transition-colors duration-300 motion-reduce:transition-none"
        :class="pickedCount > 0 ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground'"
      >
        <Check
          v-if="added"
          class="size-3"
        />
        {{ buttonLabel }}
      </span>
    </div>
  </div>
</template>
