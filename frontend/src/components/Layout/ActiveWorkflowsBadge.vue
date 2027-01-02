<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useMediaQuery } from "@vueuse/core";
import { CircleAlert, LoaderCircle } from "lucide-vue-next";
import { DropdownMenuRoot, DropdownMenuTrigger } from "radix-vue";
import { useRouter } from "vue-router";

import type { WaitingBrowser } from "@/types/chat";
import type { ActiveExecutionItem } from "@/types/workflow";
import ActiveWorkflowsDropdown from "@/components/Layout/ActiveWorkflowsDropdown.vue";
import { useLiveActivity } from "@/composables/useLiveActivity";
import { firstReviewUrl } from "@/lib/reviewUrl";

const router = useRouter();
const isDesktop = useMediaQuery("(min-width: 768px)");
const isOpen = ref(false);
const {
  executions,
  browsers,
  count: activeCount,
  hasLoaded,
  isInitialLoading,
  refreshFailed,
} = useLiveActivity(isDesktop);

const pendingReviewCount = computed(
  (): number => executions.value.filter((item) => item.status === "pending").length,
);
const pendingCount = computed((): number => pendingReviewCount.value + browsers.value.length);
const runningCount = computed((): number => activeCount.value - pendingCount.value);
const badgeTitle = computed((): string => {
  if (refreshFailed.value) {
    return activeCount.value > 0
      ? `${activeCount.value} active · Latest refresh failed`
      : "Active workflows unavailable";
  }
  if (activeCount.value === 0) {
    return "No active workflows";
  }
  const waiting = browsers.value.length;
  return [
    runningCount.value > 0 && `${runningCount.value} running`,
    pendingReviewCount.value > 0
      && `${pendingReviewCount.value} pending review${pendingReviewCount.value === 1 ? "" : "s"}`,
    waiting > 0 && `${waiting} browser${waiting === 1 ? " waits" : "s wait"} for you`,
  ].filter(Boolean).join(" · ");
});
const badgeAriaLabel = computed((): string => {
  const summary = badgeTitle.value;
  return `${summary}. Open live workflow list`;
});
const hasPendingOnly = computed(
  (): boolean => pendingCount.value > 0 && runningCount.value === 0,
);
const hasMixed = computed(
  (): boolean => pendingCount.value > 0 && runningCount.value > 0,
);
const pendingShare = computed(
  (): number => (pendingCount.value / activeCount.value) * 100,
);
const runningShare = computed((): number => 100 - pendingShare.value);
const mixedFillStyle = computed(() => ({
  background: `conic-gradient(from 180deg, rgb(16 185 129 / 0.14) 0 ${runningShare.value}%, rgb(245 158 11 / 0.16) ${runningShare.value}% 100%)`,
}));

function openLiveWorkflow(workflow: ActiveExecutionItem): void {
  isOpen.value = false;
  if (workflow.one_time) {
    const reviewUrl = firstReviewUrl(workflow.node_results);
    if (reviewUrl) window.open(reviewUrl, "_blank", "noopener");
    return;
  }
  if (workflow.status === "queued") {
    // Nothing is running yet, so there is no live run to attach to.
    void router.push({ name: "editor", params: { id: workflow.workflow_id } });
    return;
  }
  void router.push({
    name: "editor",
    params: {
      id: workflow.workflow_id,
      executionId: workflow.execution_id,
    },
  });
}

function openChat(browser: WaitingBrowser): void {
  isOpen.value = false;
  void router.push({ name: "chat-detail", params: { id: browser.conversation_id } });
}

watch([isDesktop, activeCount], ([desktop, count]) => {
  if (!desktop || count === 0) isOpen.value = false;
});
</script>

<template>
  <div
    v-if="isDesktop"
    class="relative flex items-center"
    data-testid="active-workflows-counter"
  >
    <span
      class="sr-only"
      role="status"
      aria-live="polite"
      aria-atomic="true"
    >
      {{ badgeTitle }}
    </span>

    <span
      v-if="isInitialLoading"
      class="flex h-9 w-9 items-center justify-center rounded-full border border-border/70 bg-muted/40 text-muted-foreground"
      aria-label="Loading active workflows"
      title="Loading active workflows"
      data-testid="active-workflows-badge-loading"
    >
      <LoaderCircle class="h-4 w-4 animate-spin" />
    </span>

    <span
      v-else-if="refreshFailed && !hasLoaded"
      class="flex h-9 w-9 items-center justify-center rounded-full border border-amber-500/30 bg-amber-500/10 text-amber-600 dark:text-amber-400"
      aria-label="Active workflows unavailable"
      title="Active workflows unavailable"
      data-testid="active-workflows-badge-error"
    >
      <CircleAlert class="h-4 w-4" />
    </span>

    <DropdownMenuRoot
      v-else-if="activeCount > 0"
      v-model:open="isOpen"
    >
      <DropdownMenuTrigger as-child>
        <button
          type="button"
          class="active-workflows-badge group relative flex items-center justify-center text-xs font-bold tabular-nums shadow-sm outline-none transition-all duration-200 hover:-translate-y-0.5 hover:shadow-md focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-offset-background"
          :class="hasPendingOnly
            ? 'border border-amber-500/40 bg-amber-500/12 text-amber-700 shadow-amber-500/10 hover:border-amber-500/55 hover:bg-amber-500/18 focus-visible:ring-amber-500/45 dark:text-amber-300'
            : hasMixed
              ? 'text-emerald-700 shadow-emerald-500/10 focus-visible:ring-emerald-500/45 dark:text-emerald-300'
              : 'border border-emerald-500/35 bg-emerald-500/12 text-emerald-700 shadow-emerald-500/10 hover:border-emerald-500/55 hover:bg-emerald-500/18 focus-visible:ring-emerald-500/45 dark:text-emerald-300'"
          :aria-label="badgeAriaLabel"
          :title="badgeTitle"
          data-testid="active-workflows-badge"
        >
          <template v-if="hasMixed">
            <span
              class="absolute inset-0 rounded-full"
              :style="mixedFillStyle"
              data-testid="active-workflows-badge-fill"
            />
            <svg
              class="pointer-events-none absolute inset-0 h-full w-full rotate-90"
              viewBox="0 0 36 36"
              fill="none"
              aria-hidden="true"
            >
              <circle
                cx="18"
                cy="18"
                r="17.25"
                pathLength="100"
                stroke-width="1.5"
                class="stroke-emerald-500/60"
                :stroke-dasharray="`${runningShare} ${pendingShare}`"
              />
              <circle
                cx="18"
                cy="18"
                r="17.25"
                pathLength="100"
                stroke-width="1.5"
                class="stroke-amber-500/65"
                :stroke-dasharray="`${pendingShare} ${runningShare}`"
                :stroke-dashoffset="-runningShare"
              />
            </svg>
          </template>
          <span class="relative">{{ activeCount }}</span>
          <span class="absolute -right-0.5 -top-0.5 flex h-2.5 w-2.5">
            <span
              class="absolute inline-flex h-full w-full animate-ping rounded-full opacity-60 motion-reduce:animate-none"
              :class="hasPendingOnly ? 'bg-amber-400' : 'bg-emerald-400'"
            />
            <span
              class="relative inline-flex h-2.5 w-2.5 rounded-full ring-2 ring-background"
              :class="hasPendingOnly ? 'bg-amber-500' : 'bg-emerald-500'"
            />
          </span>
        </button>
      </DropdownMenuTrigger>

      <ActiveWorkflowsDropdown
        :workflows="executions"
        :browsers="browsers"
        :refresh-failed="refreshFailed"
        @select="openLiveWorkflow"
        @open-chat="openChat"
      />
    </DropdownMenuRoot>
  </div>
</template>

<style scoped>
.active-workflows-badge {
  aspect-ratio: 1 / 1;
  block-size: 2.25rem;
  flex: 0 0 2.25rem;
  inline-size: 2.25rem;
  border-radius: 50%;
}
</style>
