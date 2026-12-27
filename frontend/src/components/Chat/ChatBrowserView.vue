<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { Globe, Maximize2 } from "lucide-vue-next";

import type { BrowserDecision, BrowserView } from "@/types/chat";
import ChatBrowserApproval from "@/components/Chat/ChatBrowserApproval.vue";
import ChatBrowserAutoApprove from "@/components/Chat/ChatBrowserAutoApprove.vue";
import ChatBrowserLightbox from "@/components/Chat/ChatBrowserLightbox.vue";
import ChatBrowserPicture from "@/components/Chat/ChatBrowserPicture.vue";
import { browserState, shownAddress } from "@/lib/chatBrowser";

/** The browser of a `browse_web` step: its address, whether it still works, and its newest picture. */
interface Props {
  view: BrowserView;
  /** Where this run's newest picture is; the frame number only makes the browser ask again. */
  frameUrl: string;
  live: boolean;
  /** Whether this person may answer when the browser waits for its user, and how. */
  canDecide?: boolean;
  decide?: (decision: BrowserDecision) => Promise<void>;
  /** Turns auto-approve of this run on or off, for the person who may. */
  changeAutoApprove?: (enabled: boolean) => Promise<void>;
}

const props = defineProps<Props>();

const shown = ref<string | null>(null);
const fullScreen = ref(false);
let loading: HTMLImageElement | null = null;
let left = false;

const address = computed((): string => shownAddress(props.view));
const state = computed(() => browserState(props.view, props.live));

/** Load the newest frame, then show it, so the picture never blinks. One request at a time. */
function load(): void {
  if (loading || left || props.view.number < 1) return;
  const wanted = `${props.frameUrl}?n=${props.view.number}`;
  if (wanted === shown.value) return;
  const image = new Image();
  loading = image;
  const settle = (loaded: boolean): void => {
    loading = null;
    if (left) return;
    if (loaded) shown.value = wanted;
    // A frame that came meanwhile replaces this one; a missing one is not asked for again.
    if (`${props.frameUrl}?n=${props.view.number}` !== wanted) load();
  };
  image.onload = () => settle(true);
  image.onerror = () => settle(false);
  image.src = wanted;
}

watch(() => [props.frameUrl, props.view.number], load, { immediate: true });
onBeforeUnmount(() => {
  left = true;
});
</script>

<template>
  <!-- A run that ended before this screen saw it, as in a replayed turn, has no picture to show. -->
  <figure
    v-if="live || shown"
    class="chat-browser-view w-full overflow-hidden rounded-lg border border-border bg-card text-xs"
    data-testid="chat-browser-view"
  >
    <figcaption class="flex flex-wrap items-center gap-x-2 gap-y-1 border-b border-border px-3 py-1.5 text-muted-foreground">
      <Globe class="h-3.5 w-3.5 shrink-0" />
      <span class="min-w-0 grow basis-20 truncate font-mono text-[11px]">{{ address || "New page" }}</span>
      <ChatBrowserAutoApprove
        v-if="live && view.autoApprove"
        :enabled="view.autoApprove.enabled"
        :change="changeAutoApprove"
      />
      <span class="flex shrink-0 items-center gap-1.5 text-[11px]">
        <span
          class="h-1.5 w-1.5 rounded-full"
          :class="{
            'animate-pulse bg-emerald-500 motion-reduce:animate-none': state === 'Live',
            'bg-amber-500': state === 'Paused',
            'bg-muted-foreground/50': state === 'Finished',
          }"
        />
        {{ state }}
      </span>
      <button
        v-if="shown"
        type="button"
        class="-mr-1.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-md hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        aria-label="Show the browser full screen"
        title="Full screen"
        @click="fullScreen = true"
      >
        <Maximize2 class="h-3.5 w-3.5" />
      </button>
    </figcaption>
    <ChatBrowserPicture
      :view="view"
      :src="shown"
      :live="live"
    />
    <ChatBrowserApproval
      v-if="live && view.question"
      class="border-t border-border"
      :run-id="view.runId"
      :question="view.question"
      :can-decide="canDecide"
      :decide="decide"
    />
    <ChatBrowserLightbox
      v-if="fullScreen"
      :view="view"
      :src="shown"
      :live="live"
      :can-decide="canDecide"
      :decide="decide"
      :change-auto-approve="changeAutoApprove"
      @close="fullScreen = false"
    />
  </figure>
</template>
