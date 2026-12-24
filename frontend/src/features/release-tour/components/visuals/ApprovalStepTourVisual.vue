<script setup lang="ts">
import { computed } from "vue";
import { Check, Hand, Mail, Sparkles } from "lucide-vue-next";

import { useCycleStep } from "@/features/release-tour/useCycleStep";

// Mock UI only. 0: the question waits · 1: the person asks for a change · 2: the new
// version waits · 3: it is approved and the next step runs.
const step = useCycleStep(4, 1900);

const approved = computed((): boolean => step.value === 3);
const text = computed((): string =>
  step.value < 2
    ? "We are very sorry about the delay with your order. We will look into it as soon as we can."
    : "Sorry for the delay. Order 42 ships on Friday.",
);
const flow = computed(() => [
  { label: "Write reply", icon: Sparkles, active: false },
  { label: "Approval", icon: Hand, active: !approved.value },
  { label: "Send mail", icon: Mail, active: approved.value },
]);
</script>

<template>
  <div class="flex h-full w-full flex-col gap-2.5 rounded-lg bg-card p-3 text-xs">
    <div class="flex shrink-0 items-center gap-1.5">
      <template
        v-for="(node, index) in flow"
        :key="node.label"
      >
        <span
          v-if="index > 0"
          class="h-px flex-1 bg-border"
        />
        <span
          class="inline-flex items-center gap-1.5 rounded-md border px-2 py-1 transition-colors duration-300 motion-reduce:transition-none"
          :class="node.active ? 'border-primary bg-primary/10 text-foreground' : 'border-border text-muted-foreground'"
        >
          <component
            :is="node.icon"
            class="size-3"
          />
          {{ node.label }}
        </span>
      </template>
    </div>

    <div class="flex min-h-0 flex-1 flex-col gap-2 rounded-md border border-border bg-background p-2.5">
      <p class="font-medium text-foreground">
        Send this reply to the customer?
      </p>
      <p class="min-h-0 flex-1 overflow-hidden text-muted-foreground">
        {{ text }}
      </p>

      <p
        v-if="approved"
        class="flex items-center gap-1.5 rounded-md bg-emerald-500/10 px-2 py-1.5 text-emerald-700 dark:text-emerald-300"
      >
        <Check class="size-3" />
        Approved. The run goes on.
      </p>
      <div
        v-else-if="step === 1"
        class="flex items-center gap-1.5"
      >
        <span class="min-w-0 flex-1 truncate rounded-md border border-primary bg-card px-2 py-1 text-foreground">
          Shorter, and name the day
        </span>
        <span class="shrink-0 rounded-full bg-primary px-2.5 py-1 text-primary-foreground">Send changes</span>
      </div>
      <div
        v-else
        class="flex items-center gap-1.5"
      >
        <span class="inline-flex items-center gap-1 rounded-full bg-primary px-2.5 py-1 text-primary-foreground">
          <Check class="size-3" />
          Approve
        </span>
        <span class="rounded-full border border-border px-2.5 py-1 text-foreground">Request changes</span>
        <span class="rounded-full border border-destructive/30 px-2.5 py-1 text-destructive">Reject</span>
      </div>
    </div>
  </div>
</template>
