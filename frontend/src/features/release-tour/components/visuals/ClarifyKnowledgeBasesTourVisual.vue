<script setup lang="ts">
import { onUnmounted, ref, watch } from "vue";
import { Database, Plus } from "lucide-vue-next";

import { useCycleStep } from "@/features/release-tour/useCycleStep";

// 0: the card asks and the second answer types itself · 1: Create Vector Store opens the form ·
// 2: the new store is selected and the answers can be sent.
const step = useCycleStep(3, 2400);

const ANSWER = "Refund and return questions from customers, in their own language";
const typed = ref("");
let timer: ReturnType<typeof setInterval> | undefined;

function typeAnswer(): void {
  clearInterval(timer);
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    typed.value = ANSWER;
    return;
  }
  typed.value = "";
  timer = setInterval(() => {
    typed.value = ANSWER.slice(0, typed.value.length + 1);
    if (typed.value.length === ANSWER.length) clearInterval(timer);
  }, 28);
}

watch(step, (value) => {
  if (value === 0) typeAnswer();
}, { immediate: true });

onUnmounted(() => clearInterval(timer));
</script>

<template>
  <div class="relative flex h-full w-full flex-col justify-between rounded-lg bg-card p-3 text-xs">
    <div class="space-y-1.5">
      <p class="font-semibold text-foreground">
        Which knowledge base should the workflow search?
      </p>
      <div class="flex flex-wrap gap-2">
        <span class="rounded-full border border-border px-2 py-1 text-muted-foreground">
          Company handbook
        </span>
        <span
          class="inline-flex items-center gap-1 rounded-full border px-2 py-1 transition-colors duration-300 motion-reduce:transition-none"
          :class="step > 0 ? 'border-primary bg-primary/10 text-foreground' : 'border-border text-muted-foreground'"
        >
          <Database
            v-if="step === 2"
            class="size-3"
          />
          <Plus
            v-else
            class="size-3"
          />
          {{ step === 2 ? "Support articles" : "Create Vector Store" }}
        </span>
      </div>
    </div>

    <div
      class="space-y-1.5"
      aria-hidden="true"
    >
      <p class="font-semibold text-foreground">
        What should it answer?
      </p>
      <p class="min-h-12 rounded-md border border-border bg-background px-2 py-1.5 text-foreground">
        {{ typed }}<span
          v-if="typed.length < ANSWER.length"
          class="ml-px inline-block h-3 w-px translate-y-0.5 bg-foreground"
        />
      </p>
    </div>

    <div
      class="flex items-center justify-between border-t border-border pt-2"
      aria-hidden="true"
    >
      <span class="text-muted-foreground">
        {{ step === 2 ? "Both questions answered" : "1 of 2 answered" }}
      </span>
      <span
        class="rounded-md px-2.5 py-1 font-medium transition-colors duration-300 motion-reduce:transition-none"
        :class="step === 2 ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground'"
      >
        Submit answers
      </span>
    </div>

    <Transition
      enter-active-class="transition duration-200 ease-out motion-reduce:transition-none"
      enter-from-class="opacity-0"
      leave-active-class="transition duration-150 ease-in motion-reduce:transition-none"
      leave-to-class="opacity-0"
    >
      <div
        v-if="step === 1"
        class="absolute inset-0 rounded-lg bg-background/70"
        aria-hidden="true"
      />
    </Transition>
    <Transition
      enter-active-class="transition duration-200 ease-out motion-reduce:transition-none"
      enter-from-class="scale-95 opacity-0"
      leave-active-class="transition duration-150 ease-in motion-reduce:transition-none"
      leave-to-class="opacity-0"
    >
      <div
        v-if="step === 1"
        class="absolute inset-x-5 top-1/2 -translate-y-1/2 space-y-1.5 rounded-lg border border-border bg-popover p-3 text-popover-foreground shadow-lg"
        aria-hidden="true"
      >
        <p class="font-semibold">
          New Vector Store
        </p>
        <p class="flex justify-between gap-2 text-muted-foreground">
          <span>Name</span>
          <span class="text-foreground">Support articles</span>
        </p>
        <p class="flex justify-between gap-2 text-muted-foreground">
          <span>Backend</span>
          <span class="text-foreground">Postgres (pgvector)</span>
        </p>
        <p class="flex justify-end">
          <span class="rounded-md bg-primary px-2.5 py-1 font-medium text-primary-foreground">Save</span>
        </p>
      </div>
    </Transition>
  </div>
</template>
