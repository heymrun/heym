<script setup lang="ts">
import { Database, Plus } from "lucide-vue-next";

import { useCycleStep } from "@/features/release-tour/useCycleStep";

const step = useCycleStep(3, 2100);
</script>

<template>
  <div class="w-full space-y-3 rounded-lg border border-border bg-card p-3 text-xs">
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
    <div
      class="min-h-12 rounded-md bg-muted/40 p-2 text-muted-foreground"
      aria-hidden="true"
    >
      <p
        v-if="step === 1"
        class="font-medium text-foreground"
      >
        New Vector Store
      </p>
      <p v-if="step === 1">
        Support articles · Postgres (pgvector)
      </p>
      <p
        v-else-if="step === 2"
        class="font-medium text-foreground"
      >
        Submit answers
      </p>
    </div>
  </div>
</template>
