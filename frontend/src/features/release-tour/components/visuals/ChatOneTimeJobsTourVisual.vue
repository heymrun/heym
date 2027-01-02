<script setup lang="ts">
import { computed } from "vue";
import { Check, Hash, History, KeyRound, Loader2, RotateCw, Type } from "lucide-vue-next";

import { useCycleStep } from "@/features/release-tour/useCycleStep";

// Mock UI only. 0: Chat asks how to do it · 1: the first answer is chosen ·
// 2: it runs once · 3: it is sent, the workflow is gone and the run is in History.
// The card in the middle takes the height that is left, so every step fills the frame.
const step = useCycleStep(4, 1700);

const OPTIONS = ["Run it once", "Build a workflow I can keep"];

const asking = computed((): boolean => step.value < 2);
const done = computed((): boolean => step.value === 3);
</script>

<template>
  <div class="flex h-full w-full flex-col gap-2 bg-card p-3 text-xs leading-4">
    <p class="ml-auto w-fit max-w-[90%] shrink-0 rounded-xl bg-primary px-2.5 py-1 text-primary-foreground">
      Send this summary to #sales
    </p>

    <div
      v-if="asking"
      class="flex min-h-0 flex-1 flex-col justify-between rounded-md border border-border bg-background p-2.5"
    >
      <span class="font-medium text-foreground">How should I send it?</span>
      <span
        v-for="(option, index) in OPTIONS"
        :key="option"
        class="flex items-center gap-2 rounded-md border px-2 py-1.5 transition-colors motion-reduce:transition-none"
        :class="step === 1 && index === 0
          ? 'border-primary bg-primary/10 text-foreground'
          : 'border-border text-muted-foreground'"
      >
        <span
          class="flex size-3.5 shrink-0 items-center justify-center rounded-full border"
          :class="step === 1 && index === 0 ? 'border-primary bg-primary text-primary-foreground' : 'border-border'"
        >
          <Check
            v-if="step === 1 && index === 0"
            class="size-2.5"
          />
        </span>
        {{ option }}
      </span>
      <span class="flex items-center gap-1.5 text-[11px] text-muted-foreground">
        <KeyRound class="size-3" />Account
        <span class="ml-auto rounded border border-border px-1.5 text-foreground">Team Slack</span>
      </span>
    </div>

    <template v-else>
      <div class="flex min-h-0 flex-1 flex-col overflow-hidden rounded-md border border-border bg-background">
        <p class="flex shrink-0 items-center gap-1.5 border-b border-border px-2.5 py-1 text-muted-foreground">
          <Check
            v-if="done"
            class="size-3 text-emerald-600 dark:text-emerald-400"
          />
          <Loader2
            v-else
            class="size-3 animate-spin text-primary motion-reduce:animate-none"
          />
          Running once
          <span class="ml-auto text-[10px]">{{ done ? "Workflow deleted" : "Temporary workflow" }}</span>
        </p>
        <div
          class="flex min-h-0 flex-1 items-center justify-center transition-opacity duration-500 motion-reduce:transition-none"
          :class="done ? 'opacity-30' : ''"
        >
          <span class="inline-flex items-center gap-1 rounded-md border border-dashed border-border bg-card px-2 py-1 text-foreground">
            <Type class="size-3 text-muted-foreground" />Summary
          </span>
          <span class="w-8 border-t border-dashed border-border" />
          <span class="inline-flex items-center gap-1 rounded-md border border-dashed border-primary bg-card px-2 py-1 text-foreground">
            <Hash class="size-3 text-primary" />sales
          </span>
        </div>
      </div>

      <p class="w-fit max-w-[90%] shrink-0 rounded-xl bg-muted px-2.5 py-1 text-foreground">
        {{ done ? "Sent to #sales. Nothing stays behind." : "Sending it to #sales…" }}
      </p>
      <span class="inline-flex w-fit shrink-0 items-center gap-1 text-[11px] text-muted-foreground">
        <template v-if="done"><History class="size-3" />Kept in the run history</template>
        <template v-else><RotateCw class="size-3" />Attempt 1 of 5</template>
      </span>
    </template>
  </div>
</template>
