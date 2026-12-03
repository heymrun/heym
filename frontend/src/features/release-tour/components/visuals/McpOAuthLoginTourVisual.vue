<script setup lang="ts">
import { computed } from "vue";
import { KeyRound, Server } from "lucide-vue-next";

import { useCycleStep } from "@/features/release-tour/useCycleStep";

// Mock UI only. 0: OAuth Login beside Fetch tools · 1: the provider popup · 2–3: signed in.
const step = useCycleStep(4, 1600);

const signedIn = computed((): boolean => step.value >= 2);
const popup = computed((): boolean => step.value === 1);
const buttonLabel = computed((): string => (signedIn.value ? "Signed in" : "OAuth Login"));
</script>

<template>
  <div class="relative flex h-full flex-col justify-center gap-3 p-4">
    <div class="rounded-lg border border-border bg-card p-3 shadow-sm">
      <p class="mb-2 text-xs font-medium text-foreground">
        Research agent
      </p>
      <div class="mb-3 rounded-md border border-border bg-muted/40 px-2 py-1.5 font-mono text-[11px] text-muted-foreground">
        https://mcp.example.com/mcp
      </div>
      <div class="flex items-center gap-2">
        <span class="inline-flex items-center gap-1 rounded-md border border-border bg-background px-2 py-1 text-[11px] text-foreground">
          <Server class="h-3 w-3" />
          Fetch tools
        </span>
        <span
          class="inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11px]"
          :class="signedIn ? 'border-border bg-secondary text-secondary-foreground' : 'border-border bg-background text-foreground'"
        >
          <KeyRound class="h-3 w-3" />
          {{ buttonLabel }}
        </span>
      </div>
    </div>
    <p
      v-if="signedIn"
      class="text-center text-[11px] text-muted-foreground"
    >
      Credential · Research agent - search
    </p>
    <Transition
      enter-active-class="transition duration-300 ease-out"
      enter-from-class="opacity-0"
      enter-to-class="opacity-100"
      leave-active-class="transition duration-200 ease-in"
      leave-from-class="opacity-100"
      leave-to-class="opacity-0"
    >
      <div
        v-if="popup"
        class="absolute inset-0 bg-black/25"
      />
    </Transition>
    <Transition
      enter-active-class="transition duration-300 ease-out"
      enter-from-class="translate-x-3 translate-y-4 opacity-0"
      enter-to-class="translate-x-0 translate-y-0 opacity-100"
    >
      <div
        v-if="popup"
        class="absolute left-4 top-4 flex h-40 w-36 flex-col rounded-sm border border-border bg-popover p-3 shadow-lg"
      >
        <img
          src="/fav.svg"
          alt=""
          class="mx-auto mt-4 h-6 w-6"
        >
        <div class="flex flex-1 flex-col items-center justify-center text-center">
          <p class="text-xs font-medium leading-4 text-popover-foreground">
            Allow Heym
          </p>
          <p class="mt-1 text-[11px] leading-4 text-muted-foreground">
            Sign in to this server
          </p>
        </div>
        <div class="flex items-center justify-center gap-1">
          <span class="rounded-sm border border-border bg-secondary px-2 py-1 text-[11px] text-secondary-foreground">
            Cancel
          </span>
          <span class="rounded-sm bg-primary px-2 py-1 text-[11px] text-primary-foreground">
            Allow
          </span>
        </div>
      </div>
    </Transition>
  </div>
</template>
