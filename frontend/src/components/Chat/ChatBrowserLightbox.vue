<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { Globe, X } from "lucide-vue-next";

import type { BrowserDecision, BrowserView } from "@/types/chat";
import ChatBrowserApproval from "@/components/Chat/ChatBrowserApproval.vue";
import ChatBrowserAutoApprove from "@/components/Chat/ChatBrowserAutoApprove.vue";
import ChatBrowserPicture from "@/components/Chat/ChatBrowserPicture.vue";
import { browserState, shownAddress } from "@/lib/chatBrowser";

/** The browser of a `browse_web` step over the whole screen. It stays live, and Escape closes it. */
interface Props {
  view: BrowserView;
  src: string | null;
  live: boolean;
  canDecide?: boolean;
  decide?: (decision: BrowserDecision) => Promise<void>;
  changeAutoApprove?: (enabled: boolean) => Promise<void>;
}

const props = defineProps<Props>();
const emit = defineEmits<{ close: [] }>();

const root = ref<HTMLElement | null>(null);
const closeButton = ref<HTMLButtonElement | null>(null);
const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
const pageOverflow = document.body.style.overflow;

const address = computed((): string => shownAddress(props.view));
const state = computed(() => browserState(props.view, props.live));
const doing = computed((): string => (props.live ? props.view.steps.at(-1)?.text ?? "" : ""));
// As large as the space beside the bar and the question allows, without cutting the page.
const size = computed(() => ({
  width: `min(100cqw, calc(100cqh * ${props.view.width / props.view.height}))`,
}));

/** Keep the focus inside: the next control in the direction of Tab, around the ends. */
function moveFocus(back: boolean): void {
  const stops = Array.from(
    root.value?.querySelectorAll<HTMLElement>("button:not([disabled]),textarea:not([disabled]),[tabindex='0']") ?? [],
  );
  const at = stops.findIndex((stop) => stop === document.activeElement);
  const next = at < 0 ? 0 : (at + (back ? -1 : 1) + stops.length) % stops.length;
  stops[next]?.focus();
}

// Before every other listener: Escape closes this and not also the panel or the chat behind it.
function onKeydown(event: KeyboardEvent): void {
  if (event.key !== "Escape" && event.key !== "Tab") return;
  event.preventDefault();
  event.stopImmediatePropagation();
  if (event.key === "Escape") emit("close");
  else moveFocus(event.shiftKey);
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
      ref="root"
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
        <ChatBrowserAutoApprove
          v-if="live && view.autoApprove"
          class="ml-auto"
          :enabled="view.autoApprove.enabled"
          :change="changeAutoApprove"
        />
        <span
          class="flex shrink-0 items-center gap-1.5 text-xs"
          :class="{ 'ml-auto': !(live && view.autoApprove) }"
        >
          <span
            class="h-1.5 w-1.5 rounded-full"
            :class="{
              'animate-pulse bg-emerald-400 motion-reduce:animate-none': state === 'Live',
              'bg-amber-400': state === 'Paused',
              'bg-white/50': state === 'Finished',
            }"
          />
          {{ state }}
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
      <div class="flex min-h-0 flex-1 flex-col gap-4 px-4 pb-4 lg:flex-row lg:items-center">
        <div
          class="flex min-h-0 min-w-0 flex-1 items-center justify-center self-stretch [container-type:size]"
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
        <ChatBrowserApproval
          v-if="live && view.question"
          class="max-h-[60dvh] shrink-0 overflow-y-auto rounded-lg border border-border bg-card lg:w-80"
          :run-id="view.runId"
          :question="view.question"
          :can-decide="canDecide"
          :decide="decide"
        />
      </div>
    </div>
  </Teleport>
</template>
