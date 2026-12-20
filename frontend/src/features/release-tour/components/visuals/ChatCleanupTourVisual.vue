<script setup lang="ts">
import { computed } from "vue";
import { Check, Trash2, Workflow } from "lucide-vue-next";

import { useCycleStep } from "@/features/release-tour/useCycleStep";

interface Copy {
  name: string;
  detail: string;
  ticked: boolean;
}

// Mock UI only. 0: Chat lists the copies · 1: one of them is ticked · 2: it is deleted and the
// current version stays. Every step fits the frame: the release tour E2E fails on anything
// drawn outside it, clipped or not.
const step = useCycleStep(3, 2400);

const deleted = computed<boolean>(() => step.value === 2);
const copies = computed<Copy[]>(() => [
  { name: "Weekly report (test)", detail: "updated Dec 18", ticked: step.value > 0 },
  { name: "Weekly report (old)", detail: "used by Daily digest", ticked: false },
]);
</script>

<template>
  <div class="flex h-full w-full flex-col justify-end gap-2 rounded-lg bg-card p-3 text-xs">
    <p class="ml-auto w-fit max-w-[85%] rounded-xl bg-primary px-2.5 py-1.5 text-primary-foreground">
      Clean up the weekly report copies
    </p>

    <div
      v-if="!deleted"
      class="space-y-1.5 rounded-xl bg-muted px-2.5 py-2 text-foreground"
    >
      <p>Which copies should go? This cannot be undone.</p>
      <p
        v-for="copy in copies"
        :key="copy.name"
        class="flex items-center gap-1.5 rounded-md border px-2 py-1 transition-colors duration-300 motion-reduce:transition-none"
        :class="copy.ticked ? 'border-primary bg-primary/10' : 'border-border bg-background'"
      >
        <span
          class="flex size-3.5 shrink-0 items-center justify-center rounded border"
          :class="copy.ticked ? 'border-primary text-primary' : 'border-border'"
          aria-hidden="true"
        >
          <Check
            v-if="copy.ticked"
            class="size-3"
          />
        </span>
        <span class="truncate font-medium">{{ copy.name }}</span>
        <span class="ml-auto shrink-0 text-[10px] text-muted-foreground">{{ copy.detail }}</span>
      </p>
    </div>

    <Transition
      enter-active-class="transition duration-300 ease-out motion-reduce:transition-none"
      enter-from-class="translate-y-1 opacity-0"
    >
      <div
        v-if="deleted"
        class="space-y-1.5"
      >
        <p class="flex items-center gap-1.5 rounded-md border border-border px-2 py-1 text-muted-foreground">
          <Trash2
            class="size-3"
            aria-hidden="true"
          />
          Deleted "Weekly report (test)"
          <Check
            class="ml-auto size-3 text-green-600 dark:text-green-400"
            aria-hidden="true"
          />
        </p>
        <p class="flex w-fit items-center gap-1.5 rounded-xl bg-muted px-2.5 py-1.5 text-foreground">
          <Workflow
            class="size-3.5 text-muted-foreground"
            aria-hidden="true"
          />
          <span class="font-medium">Weekly report</span>
          <span class="text-muted-foreground">stays and is up to date</span>
        </p>
      </div>
    </Transition>
  </div>
</template>
