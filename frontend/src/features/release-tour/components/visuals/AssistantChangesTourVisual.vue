<script setup lang="ts">
import { computed } from "vue";
import { Check, CircleAlert, LocateFixed, Loader2, Sparkles } from "lucide-vue-next";

import { useCycleStep } from "@/features/release-tour/useCycleStep";

// Mock UI only. 0: a failed node · 1: AI Fix pressed · 2: changes being written · 3: applied.
const step = useCycleStep(4, 1600);

const CHANGES = ["Updated reply: message", "Updated rules: policy"];

const fixed = computed((): boolean => step.value === 3);
const status = computed((): string => {
  if (step.value === 0) return "38 nodes on the canvas";
  if (step.value === 1) return "Reading the last run...";
  return fixed.value ? "2 changes applied" : "Writing the changes · 2 so far";
});
</script>

<template>
  <div class="flex h-full w-full flex-col justify-between bg-card p-3 text-[11px] leading-4">
    <div
      class="rounded-md border p-2 transition-colors duration-300 motion-reduce:transition-none"
      :class="fixed ? 'border-emerald-500/40 bg-emerald-500/5' : 'border-destructive/40 bg-destructive/5'"
    >
      <div class="flex items-center gap-1.5">
        <Check
          v-if="fixed"
          class="size-3.5 shrink-0 text-emerald-600 dark:text-emerald-400"
        />
        <CircleAlert
          v-else
          class="size-3.5 shrink-0 text-destructive"
        />
        <span class="font-medium text-foreground">reply</span>
        <span class="ml-auto text-muted-foreground">1.99ms</span>
      </div>
      <p class="truncate pl-5 text-muted-foreground">
        {{ fixed ? "Your order arrives on Friday." : "The field $rules.text does not exist" }}
      </p>
      <div class="mt-1.5 flex justify-end gap-1.5">
        <span class="inline-flex items-center gap-1 rounded-md border border-border px-2 py-0.5 text-foreground">
          <LocateFixed class="size-3" />Go to Node
        </span>
        <span
          class="inline-flex items-center gap-1 rounded-md bg-primary px-2 py-0.5 font-medium text-primary-foreground transition-shadow duration-300 motion-reduce:transition-none"
          :class="step === 1 ? 'ring-2 ring-primary/40' : ''"
        >
          <Sparkles class="size-3" />AI Fix
        </span>
      </div>
    </div>

    <div class="rounded-md border border-border p-2">
      <p class="flex items-center gap-1.5 font-medium text-foreground">
        <Loader2
          v-if="step === 1 || step === 2"
          class="size-3 animate-spin text-primary motion-reduce:animate-none"
        />
        {{ status }}
      </p>
      <p
        v-for="(change, index) in CHANGES"
        :key="change"
        class="truncate text-muted-foreground transition-opacity duration-300 motion-reduce:transition-none"
        :class="step > 2 || (step === 2 && index === 0) ? 'opacity-100' : 'opacity-0'"
      >
        {{ change }}
      </p>
    </div>

    <p class="text-muted-foreground">
      The other 36 nodes stay exactly as they were.
    </p>
  </div>
</template>
