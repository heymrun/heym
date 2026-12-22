<script setup lang="ts">
import { computed } from "vue";
import { Loader2 } from "lucide-vue-next";

import type { BrowserView } from "@/types/chat";
import { shownAddress } from "@/lib/chatBrowser";

/**
 * The page a `browse_web` step is on. A headless page has no mouse pointer, so it is drawn here from
 * the position each frame carries.
 */
interface Props {
  view: BrowserView;
  /** The loaded picture; null until there is one. */
  src: string | null;
  live: boolean;
}

const props = defineProps<Props>();

const address = computed((): string => shownAddress(props.view));
const pointerStyle = computed(() => ({
  left: `${(props.view.pointer.x / props.view.width) * 100}%`,
  top: `${(props.view.pointer.y / props.view.height) * 100}%`,
}));
</script>

<template>
  <div
    class="relative overflow-hidden bg-muted"
    :style="{ aspectRatio: `${view.width} / ${view.height}` }"
  >
    <img
      v-if="src"
      :src="src"
      :alt="address ? `The browser on ${address}` : 'The browser'"
      class="absolute inset-0 h-full w-full object-contain"
      draggable="false"
    >
    <p
      v-else
      class="absolute inset-0 flex items-center justify-center gap-2 text-muted-foreground"
      role="status"
    >
      <Loader2 class="h-3.5 w-3.5 animate-spin motion-reduce:animate-none" />
      Opening the browser…
    </p>
    <div
      v-if="src && live"
      class="pointer-events-none absolute h-0 w-0 transition-[left,top] duration-500 ease-out motion-reduce:transition-none"
      :style="pointerStyle"
      aria-hidden="true"
      data-testid="chat-browser-pointer"
    >
      <span
        v-if="view.pointer.clicks > 0"
        :key="view.pointer.clicks"
        class="browser-click absolute -left-4 -top-4 h-8 w-8 rounded-full border-2 border-primary bg-primary/25"
      />
      <svg
        viewBox="0 0 20 20"
        class="absolute left-0 top-0 h-5 w-5 fill-primary stroke-white drop-shadow"
        stroke-width="1.5"
        stroke-linejoin="round"
      >
        <path d="M1 1l6.2 16 2.3-6.7L16.2 8z" />
      </svg>
    </div>
  </div>
</template>

<style scoped>
.browser-click {
  animation: browser-click 700ms ease-out forwards;
}

@keyframes browser-click {
  from {
    opacity: 1;
    transform: scale(0.3);
  }
  to {
    opacity: 0;
    transform: scale(1.25);
  }
}

@media (prefers-reduced-motion: reduce) {
  .browser-click {
    animation: none;
    opacity: 0;
  }
}
</style>
