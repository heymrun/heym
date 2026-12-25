<script setup lang="ts">
import { User } from "lucide-vue-next";

import { cn } from "@/lib/utils";

interface Props {
  modelValue: boolean;
}

defineProps<Props>();

const emit = defineEmits<{
  "update:modelValue": [value: boolean];
}>();
</script>

<template>
  <!-- Keeps the focus in the search field, so typing can go on after the click. -->
  <button
    type="button"
    data-testid="workflow-owner-filter"
    title="Show only the workflows you own"
    :aria-pressed="modelValue"
    :class="cn(
      'inline-flex h-11 min-h-[44px] items-center gap-2 whitespace-nowrap rounded-xl border px-3 text-sm shadow-sm transition-all duration-200 focus-visible:border-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/15 md:h-9 md:min-h-0',
      modelValue
        ? 'border-primary/40 bg-primary/10 text-primary dark:bg-primary/20 dark:text-violet-300'
        : 'border-border bg-background hover:border-border/80',
    )"
    @mousedown.prevent
    @click="emit('update:modelValue', !modelValue)"
  >
    <User :class="cn('h-3.5 w-3.5', !modelValue && 'text-muted-foreground')" />
    Only mine
  </button>
</template>
