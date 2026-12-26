<script setup lang="ts">
import { computed } from "vue";
import { Check, ChevronDown, CreditCard, KeyRound, SendHorizontal } from "lucide-vue-next";

import { useCycleStep } from "@/features/release-tour/useCycleStep";

// Mock UI only. 0: the credential on AI Studio · 1: Agent Platform with its project ·
// 2: the models of that location · 3: an answer from the project.
const step = useCycleStep(4, 1700);

const PROJECT = "my-company-ai";
const MODELS = [
  "Gemini Helium",
  "Gemini Hydrogen",
  "Gemini Neon",
  "Gemini Carbon",
  "Gemini Argon",
];

const onCloud = computed((): boolean => step.value > 0);
</script>

<template>
  <div class="flex h-full w-full flex-col justify-center gap-2 bg-card p-3 text-[11px] leading-4">
    <template v-if="step < 2">
      <div class="space-y-1">
        <p class="font-medium text-foreground">
          Endpoint
        </p>
        <p
          class="flex items-center justify-between rounded-md border bg-background px-2 py-1 text-foreground"
          :class="onCloud ? 'border-primary/60' : 'border-border'"
        >
          {{ onCloud ? "Agent Platform (Vertex AI)" : "Google AI Studio" }}
          <ChevronDown class="size-3 text-muted-foreground" />
        </p>
      </div>
      <div
        v-if="onCloud"
        class="grid grid-cols-2 gap-2"
      >
        <div class="min-w-0 space-y-1">
          <p class="font-medium text-foreground">
            Project ID
          </p>
          <p class="truncate rounded-md border border-border bg-background px-2 py-1 text-foreground">
            {{ PROJECT }}
          </p>
        </div>
        <div class="min-w-0 space-y-1">
          <p class="font-medium text-foreground">
            Location
          </p>
          <p class="flex items-center justify-between rounded-md border border-border bg-background px-2 py-1 text-foreground">
            Global
            <ChevronDown class="size-3 text-muted-foreground" />
          </p>
        </div>
      </div>
      <div class="space-y-1">
        <p class="font-medium text-foreground">
          API Key
        </p>
        <p class="flex items-center justify-between rounded-md border border-border bg-background px-2 py-1 text-foreground">
          ••••••••••••••••
          <KeyRound class="size-3 text-muted-foreground" />
        </p>
      </div>
      <p class="flex items-center gap-1.5 text-muted-foreground">
        <CreditCard class="size-3 shrink-0" />
        <span class="truncate">
          {{ onCloud ? `Google bills ${PROJECT}` : "Gemini with a key from AI Studio" }}
        </span>
      </p>
    </template>

    <template v-else-if="step === 2">
      <p class="flex items-center justify-between">
        <span class="font-medium text-foreground">Model</span>
        <span class="text-muted-foreground">Offered in Global</span>
      </p>
      <ul class="rounded-md border border-border bg-background p-1">
        <li
          v-for="(model, index) in MODELS"
          :key="model"
          class="flex items-center gap-1.5 rounded px-1.5 py-1"
          :class="index === 0 ? 'bg-accent text-accent-foreground' : 'text-muted-foreground'"
        >
          <Check
            class="size-3"
            :class="index === 0 ? '' : 'invisible'"
          />
          {{ model }}
        </li>
      </ul>
    </template>

    <template v-else>
      <p class="flex items-center justify-between border-b border-border pb-1.5 text-muted-foreground">
        <span class="font-medium text-foreground">Gemini Helium</span>
        <span class="truncate">{{ PROJECT }}</span>
      </p>
      <div class="flex min-h-0 flex-1 flex-col justify-center gap-2">
        <p class="ml-auto w-fit max-w-[90%] rounded-xl bg-primary px-2.5 py-1 text-primary-foreground">
          Summarize yesterday's runs
        </p>
        <p class="w-fit max-w-[90%] rounded-xl bg-muted px-2.5 py-1 text-foreground">
          All 42 runs finished. The invoice sync was the slowest, with 38 seconds.
        </p>
      </div>
      <p
        class="flex items-center justify-between rounded-md border border-border bg-background px-2 py-1.5 text-muted-foreground"
        aria-hidden="true"
      >
        Ask a follow-up...
        <SendHorizontal class="size-3" />
      </p>
    </template>
  </div>
</template>
