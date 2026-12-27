<script setup lang="ts">
import { DropdownMenuItem } from "radix-vue";
import { Activity, ArrowUpRight, PauseCircle } from "lucide-vue-next";

/** One line of the live activity list: something that runs, or with `pending` waits for the user. */
interface Props {
  name: string;
  detail: string;
  label: string;
  pending?: boolean;
}

defineProps<Props>();
const emit = defineEmits<{ (event: "select"): void }>();
</script>

<template>
  <DropdownMenuItem
    class="group flex h-14 cursor-pointer select-none items-center gap-3 rounded-xl px-3 outline-none transition-colors data-[highlighted]:text-foreground"
    :class="pending
      ? 'data-[highlighted]:bg-amber-500/10'
      : 'data-[highlighted]:bg-emerald-500/10'"
    :aria-label="label"
    @select="emit('select')"
  >
    <span
      class="relative flex h-8 w-8 shrink-0 items-center justify-center rounded-xl"
      :class="pending
        ? 'bg-amber-500/10 text-amber-600 dark:text-amber-400'
        : 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400'"
    >
      <PauseCircle
        v-if="pending"
        class="h-4 w-4"
      />
      <Activity
        v-else
        class="h-4 w-4"
      />
      <span
        class="absolute -right-0.5 -top-0.5 h-2 w-2 rounded-full ring-2 ring-popover"
        :class="pending ? 'bg-amber-500' : 'bg-emerald-500'"
      />
    </span>
    <span class="min-w-0 flex-1">
      <span
        class="block truncate text-sm font-medium"
        :title="name"
      >
        {{ name }}
      </span>
      <span class="mt-0.5 block text-[11px] text-muted-foreground">
        {{ detail }}
      </span>
    </span>
    <ArrowUpRight
      class="h-4 w-4 shrink-0 text-muted-foreground/60 transition-colors"
      :class="pending
        ? 'group-data-[highlighted]:text-amber-600 dark:group-data-[highlighted]:text-amber-400'
        : 'group-data-[highlighted]:text-emerald-600 dark:group-data-[highlighted]:text-emerald-400'"
    />
  </DropdownMenuItem>
</template>
