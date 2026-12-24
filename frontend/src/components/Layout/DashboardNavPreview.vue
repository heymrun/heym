<script setup lang="ts">
import { useThemeStore } from "@/stores/theme";

/** What a tab of the dashboard menu opens: a picture of its page and one sentence. */
defineProps<{ tab: string; text: string }>();

const theme = useThemeStore();
</script>

<template>
  <img
    :src="`/features/nav/${tab}-${theme.isDark ? 'dark' : 'light'}.webp`"
    alt=""
    width="768"
    height="480"
    class="block h-auto w-full border-b border-border"
  >
  <p class="px-4 py-3 text-sm">
    {{ text }}
  </p>
</template>
