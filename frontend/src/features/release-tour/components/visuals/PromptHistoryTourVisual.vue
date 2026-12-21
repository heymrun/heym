<script setup lang="ts">
import { Check } from "lucide-vue-next";

import { useCycleStep } from "@/features/release-tour/useCycleStep";

const step = useCycleStep(3, 1600);
</script>

<template>
  <div class="mx-auto w-full max-w-sm space-y-2 rounded-xl border border-border bg-card p-3 text-xs">
    <div class="font-medium">
      Import from History
    </div>
    <div
      class="flex items-center gap-2 rounded-lg border p-2 transition-colors"
      :class="step ? 'border-primary bg-primary/10' : 'border-border'"
    >
      <div class="size-4 shrink-0 rounded border border-primary">
        <Check
          v-if="step"
          class="size-3.5 text-primary"
        />
      </div>
      <div class="min-w-0">
        <div class="truncate">
          When will my order arrive?
        </div>
        <div class="truncate text-muted-foreground">
          Delivery is due on Friday.
        </div>
      </div>
    </div>
    <div class="flex justify-end">
      <span
        class="rounded-md bg-primary px-3 py-1.5 text-primary-foreground transition-opacity"
        :class="{ 'opacity-50': !step }"
      >
        {{ step === 2 ? "1 case added" : step ? "Import (1)" : "Import" }}
      </span>
    </div>
  </div>
</template>
