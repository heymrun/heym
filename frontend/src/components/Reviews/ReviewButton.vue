<script setup lang="ts">
import { Loader2 } from "lucide-vue-next";

interface Props {
  tone?: "filled" | "outline" | "danger" | "quiet";
  busy?: boolean;
  /** The size of a page; a widget and the run panel have less room. */
  roomy?: boolean;
}

withDefaults(defineProps<Props>(), { tone: "outline" });

const TONES = {
  // Work's dark `primary` is violet text, so filled buttons have a color of their own there.
  filled:
    "bg-primary text-primary-foreground hover:bg-primary/90 dark:bg-primary-solid dark:text-primary-solid-foreground dark:hover:bg-primary-solid/90",
  outline: "border border-border bg-card text-foreground hover:bg-accent",
  danger: "border border-destructive/30 bg-destructive/10 text-destructive hover:bg-destructive/15",
  quiet: "text-muted-foreground hover:bg-accent hover:text-foreground",
};
</script>

<template>
  <button
    type="button"
    class="inline-flex shrink-0 items-center justify-center gap-1.5 whitespace-nowrap font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-50"
    :class="[TONES[tone], roomy ? 'h-11 rounded-xl px-5 text-sm md:h-10' : 'h-8 rounded-full px-3.5 text-xs']"
  >
    <Loader2
      v-if="busy"
      class="h-3.5 w-3.5 animate-spin motion-reduce:animate-none"
    />
    <slot
      v-else
      name="icon"
    />
    <slot />
  </button>
</template>
