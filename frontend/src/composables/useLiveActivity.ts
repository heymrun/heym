import { computed, onUnmounted, ref, watch, type ComputedRef, type Ref } from "vue";
import { createEventHook } from "@vueuse/core";

import type { WaitingBrowser } from "@/types/chat";
import type { ActiveExecutionItem } from "@/types/workflow";
import { hitlApi, workflowApi } from "@/services/api";

const POLL_INTERVAL_MS = 10_000;

const moved = createEventHook<void>();

/** Something in this tab began or stopped waiting for the user: read the list without the next poll. */
export function refreshLiveActivity(): void {
  void moved.trigger();
}

export interface LiveActivity {
  executions: Ref<ActiveExecutionItem[]>;
  /** Browsers of Chat that wait for the user. */
  browsers: Ref<WaitingBrowser[]>;
  count: ComputedRef<number>;
  hasLoaded: Ref<boolean>;
  isInitialLoading: Ref<boolean>;
  refreshFailed: Ref<boolean>;
}

/** What runs for the user and what waits for them, read every few seconds while `enabled`. */
export function useLiveActivity(enabled: Ref<boolean>): LiveActivity {
  const executions = ref<ActiveExecutionItem[]>([]);
  const browsers = ref<WaitingBrowser[]>([]);
  const hasLoaded = ref(false);
  const isInitialLoading = ref(false);
  const refreshFailed = ref(false);
  const count = computed((): number => executions.value.length + browsers.value.length);

  let timer: number | null = null;
  let inFlight = false;
  let again = false;
  let generation = 0;

  async function refresh(): Promise<void> {
    if (!enabled.value) return;
    if (inFlight) {
      // What is on its way may be from before the change.
      again = true;
      return;
    }
    inFlight = true;
    const current = ++generation;
    isInitialLoading.value = !hasLoaded.value;
    try {
      const [running, waiting] = await Promise.all([
        workflowApi.getActiveExecutions(),
        hitlApi.waitingBrowsers(),
      ]);
      if (current !== generation) return;
      executions.value = running;
      browsers.value = waiting;
      hasLoaded.value = true;
      refreshFailed.value = false;
    } catch {
      if (current === generation) refreshFailed.value = true;
    } finally {
      inFlight = false;
      if (current === generation) isInitialLoading.value = false;
      if (again) {
        again = false;
        void refresh();
      }
    }
  }

  function stop(): void {
    if (timer !== null) window.clearInterval(timer);
    timer = null;
    again = false;
    generation += 1;
  }

  watch(
    enabled,
    (on) => {
      stop();
      if (!on) return;
      void refresh();
      timer = window.setInterval(() => void refresh(), POLL_INTERVAL_MS);
    },
    { immediate: true },
  );
  moved.on(() => void refresh());
  onUnmounted(stop);

  return { executions, browsers, count, hasLoaded, isInitialLoading, refreshFailed };
}
