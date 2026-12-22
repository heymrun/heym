<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { Globe, X } from "lucide-vue-next";

import type { BrowserView } from "@/types/chat";
import ChatBrowserPicture from "@/components/Chat/ChatBrowserPicture.vue";
import { shownAddress } from "@/lib/chatBrowser";

/** The browser of a `browse_web` step over the whole screen. It stays live, and Escape closes it. */
interface Props {
  view: BrowserView;
  src: string | null;
  live: boolean;
}

const props = defineProps<Props>();
const emit = defineEmits<{ close: [] }>();

const closeButton = ref<HTMLButtonElement | null>(null);
const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
const pageOverflow = document.body.style.overflow;

const address = computed((): string => shownAddress(props.view));
const doing = computed((): string => (props.live ? props.view.steps.at(-1)?.text ?? "" : ""));
// As large as the screen allows without cutting the page: the bar and the padding stay free.
const size = computed(() => ({
  width: `min(100%, calc((100dvh - 6rem) * ${props.view.width / props.view.height}))`,
}));

// Before every other listener: Escape closes this and not also the panel or the chat behind it.
function onKeydown(event: KeyboardEvent): void {
  if (event.key !== "Escape" && event.key !== "Tab") return;
  event.preventDefault();
  event.stopImmediatePropagation();
  if (event.key === "Escape") emit("close");
  else closeButton.value?.focus();
}

onMounted(() => {
  document.body.style.overflow = "hidden";
  window.addEventListener("keydown", onKeydown, true);
  closeButton.value?.focus();
});
onBeforeUnmount(() => {
  document.body.style.overflow = pageOverflow;
  window.removeEventListener("keydown", onKeydown, true);
  opener?.focus();
});
</script>

<template>
  <Teleport to="body">
    <div
      class="fixed inset-0 z-[200] flex flex-col bg-black/90 text-white backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-label="The browser, full screen"
      data-testid="chat-browser-lightbox"
      @click.self="emit('close')"
    >
      <header class="flex h-14 shrink-0 items-center gap-3 px-4 text-sm">
        <Globe class="h-4 w-4 shrink-0 text-white/70" />
        <span class="min-w-0 truncate font-mono text-xs">{{ address || "New page" }}</span>
        <span
          v-if="doing"
          class="hidden min-w-0 flex-1 truncate text-xs text-white/70 sm:block"
        >{{ doing }}</span>
        <span class="ml-auto flex shrink-0 items-center gap-1.5 text-xs">
          <span
            class="h-1.5 w-1.5 rounded-full"
            :class="live ? 'animate-pulse bg-emerald-400 motion-reduce:animate-none' : 'bg-white/50'"
          />
          {{ live ? "Live" : "Finished" }}
        </span>
        <button
          ref="closeButton"
          type="button"
          class="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg hover:bg-white/15 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white"
          aria-label="Close full screen"
          title="Close full screen"
          @click="emit('close')"
        >
          <X class="h-5 w-5" />
        </button>
      </header>
      <div
        class="flex min-h-0 flex-1 items-center justify-center px-4 pb-4"
        @click.self="emit('close')"
      >
        <ChatBrowserPicture
          class="rounded-lg shadow-2xl"
          :style="size"
          :view="view"
          :src="src"
          :live="live"
        />
      </div>
    </div>
  </Teleport>
</template>
