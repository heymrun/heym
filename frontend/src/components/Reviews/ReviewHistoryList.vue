<script setup lang="ts">
import type { ReviewedEntry } from "@/lib/reviewHistory";

/** What people decided about a step of a run. */
defineProps<{ title: string; entries: ReviewedEntry[] }>();
</script>

<template>
  <div class="rounded border border-emerald-500/20 bg-emerald-500/5 p-3 text-xs">
    <div class="font-medium text-emerald-700 dark:text-emerald-300">
      {{ title }}
    </div>
    <ol class="mt-2 space-y-2">
      <li
        v-for="entry in entries"
        :key="entry.key"
        class="whitespace-pre-wrap break-words rounded border border-emerald-500/20 bg-background/60 p-2 text-muted-foreground"
      >
        <div class="font-medium text-emerald-700 dark:text-emerald-300">
          {{ entry.label }}
        </div>
        <div
          v-if="entry.summary"
          class="mt-1"
        >
          {{ entry.summary }}
        </div>
        <div
          v-if="entry.text"
          class="mt-1"
        >
          {{ entry.text }}
        </div>
      </li>
    </ol>
  </div>
</template>
