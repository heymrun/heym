<script setup lang="ts">
import { ChevronLeft, ChevronRight, RefreshCw } from "lucide-vue-next";

import { useCycleStep } from "@/features/release-tour/useCycleStep";

// 0: the first answer; 1: Regenerate lists what will not run again; 2: the new version and the
// suggested next message in the composer.
const step = useCycleStep(3, 2200);
</script>

<template>
  <div class="flex h-full w-full flex-col gap-2 rounded-lg bg-card p-3 text-xs">
    <div class="flex min-h-0 flex-1 flex-col justify-end gap-2 overflow-hidden [mask-image:linear-gradient(to_bottom,transparent,#000_1.5rem)]">
      <p class="ml-auto w-fit rounded-xl bg-primary px-2.5 py-1.5 text-primary-foreground">
        Draft the weekly sales report
      </p>
      <p class="w-fit max-w-[90%] rounded-xl bg-muted px-2.5 py-1.5 text-foreground">
        Drafted it: revenue is up 8% on last week.
      </p>
      <p class="ml-auto w-fit rounded-xl bg-primary px-2.5 py-1.5 text-primary-foreground">
        Send the weekly sales report
      </p>
      <div class="space-y-1">
        <p class="w-fit max-w-[90%] rounded-xl bg-muted px-2.5 py-1.5 text-foreground">
          {{ step === 2 ? "The report went out on Monday to 12 people. Open rates follow tomorrow." : "Sent the weekly sales report to 12 people." }}
        </p>
        <div
          class="flex items-center gap-1 text-muted-foreground"
          aria-hidden="true"
        >
          <template v-if="step === 2">
            <ChevronLeft class="size-3" />
            <span class="tabular-nums">2 / 2</span>
            <ChevronRight class="size-3 opacity-40" />
          </template>
          <span
            class="ml-1 inline-flex items-center gap-1 rounded-md px-1 py-0.5 transition-colors duration-300 motion-reduce:transition-none"
            :class="step === 1 ? 'bg-primary/10 text-foreground' : ''"
          >
            <RefreshCw class="size-3" />
            Regenerate
          </span>
        </div>
      </div>
    </div>
    <div
      class="flex min-h-10 shrink-0 flex-col justify-center rounded-md border border-border bg-background px-2 py-1.5"
      aria-hidden="true"
    >
      <template v-if="step === 1">
        <p class="font-medium text-foreground">
          Already done, will not run again:
        </p>
        <p class="text-muted-foreground">
          Running workflow "Weekly sales report"
        </p>
      </template>
      <p
        v-else-if="step === 2"
        class="text-muted-foreground/70"
      >
        Show who opened the report
        <span class="ml-1 rounded border border-border px-1 text-[10px]">Tab</span>
      </p>
      <p
        v-else
        class="text-muted-foreground"
      >
        Type a message...
      </p>
    </div>
  </div>
</template>
