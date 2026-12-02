<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import axios from "axios";
import { ChevronDown, History, Pin, RotateCcw, X } from "lucide-vue-next";

import { buildEphemeralPinnedOutputs } from "@/lib/historyRerunPins";
import { parseWebhookJson } from "@/lib/webhookBody";
import { useToast } from "@/composables/useToast";
import { useWorkflowStore } from "@/stores/workflow";

const workflowStore = useWorkflowStore();
const { showToast } = useToast();

const preparing = ref(false);
const menuOpen = ref(false);
const menuContainerRef = ref<HTMLElement | null>(null);

const isVisible = computed<boolean>(
  () => workflowStore.broughtHistoryExecutionId !== null,
);

const hasFailedNodes = computed<boolean>(
  () => workflowStore.broughtHistoryHasFailedNodes,
);

const isBusy = computed<boolean>(
  () => preparing.value || workflowStore.isExecuting || workflowStore.isSaving,
);

function closeMenu(): void {
  menuOpen.value = false;
}

function handleDocumentPointerDown(event: PointerEvent): void {
  if (!menuOpen.value) return;
  const target = event.target as Node | null;
  if (target && menuContainerRef.value?.contains(target)) return;
  menuOpen.value = false;
}

function handleDocumentKeyDown(event: KeyboardEvent): void {
  if (event.key === "Escape" && menuOpen.value) {
    event.preventDefault();
    event.stopPropagation();
    menuOpen.value = false;
  }
}

onMounted(() => {
  document.addEventListener("pointerdown", handleDocumentPointerDown);
  document.addEventListener("keydown", handleDocumentKeyDown);
});

onUnmounted(() => {
  document.removeEventListener("pointerdown", handleDocumentPointerDown);
  document.removeEventListener("keydown", handleDocumentKeyDown);
});

async function runWorkflowWithOptions(
  pinnedOutputs?: Record<string, unknown>,
): Promise<void> {
  if (isBusy.value || workflowStore.nodes.length === 0) return;
  closeMenu();
  preparing.value = true;
  try {
    const validation = workflowStore.validateWorkflow();
    const targets = validation.isValid
      ? await workflowStore.validateExecuteTargetsExist()
      : validation;
    if (!targets.isValid) {
      showToast(
        targets.errors
          .map((error) => `${error.nodeLabel}: ${error.message}`)
          .join("\n"),
        "error",
      );
      return;
    }

    if (workflowStore.currentWorkflow?.webhook_body_mode === "generic") {
      const parsed = parseWebhookJson(workflowStore.runInputJson);
      if (parsed.error) {
        showToast(parsed.error, "error");
        return;
      }
    }

    const body = workflowStore.buildExecutionRequestBody();
    const hasPins =
      pinnedOutputs !== undefined && Object.keys(pinnedOutputs).length > 0;
    await workflowStore.executeWorkflow(body, undefined, {
      triggerSource: "RERUN",
      ...(hasPins ? { pinnedOutputs } : {}),
    });
  } catch (error: unknown) {
    const detail = axios.isAxiosError(error)
      ? error.response?.data?.detail
      : undefined;
    showToast(
      typeof detail === "string"
        ? detail
        : error instanceof Error
          ? error.message
          : "Unable to re-run workflow",
      "error",
    );
  } finally {
    preparing.value = false;
  }
}

async function handleRerun(): Promise<void> {
  await runWorkflowWithOptions();
}

function handleRerunWithDataClick(): void {
  if (isBusy.value) return;
  if (hasFailedNodes.value) {
    menuOpen.value = !menuOpen.value;
    return;
  }
  void executeRerunWithData(true);
}

async function executeRerunWithData(rerunFailedNodes: boolean): Promise<void> {
  const pinnedOutputs = buildEphemeralPinnedOutputs({
    nodes: workflowStore.nodes,
    historyNodeResults: workflowStore.broughtHistoryNodeResults,
    dirtyNodeIds: workflowStore.dirtyNodeIdsSinceHistoryBring,
    rerunFailedNodes,
  });
  await runWorkflowWithOptions(pinnedOutputs);
}

function handleDismiss(): void {
  closeMenu();
  workflowStore.dismissBroughtHistoryBar();
}
</script>

<template>
  <Transition
    enter-active-class="transition-all duration-150 ease-out"
    leave-active-class="transition-all duration-120 ease-in"
    enter-from-class="opacity-0 translate-y-2"
    leave-to-class="opacity-0 translate-y-2"
  >
    <div
      v-if="isVisible"
      data-testid="history-rerun-bar"
      class="absolute bottom-4 left-1/2 -translate-x-1/2 z-30 max-w-[calc(100%-2rem)]"
      @pointerdown.stop
      @mousedown.stop
      @click.stop
      @dblclick.stop
      @keydown.stop
    >
      <div
        class="flex items-center gap-1.5 rounded-full border border-border bg-card/95 backdrop-blur-sm px-2.5 py-1.5 shadow-lg"
      >
        <div
          class="hidden sm:flex items-center gap-1.5 pl-1 pr-1 text-xs font-medium text-muted-foreground whitespace-nowrap"
        >
          <History class="w-3.5 h-3.5 shrink-0" />
          <span>History run</span>
        </div>

        <button
          type="button"
          data-testid="history-rerun-button"
          class="inline-flex h-7 items-center gap-1.5 rounded-full bg-orange-500 px-3 text-xs font-medium text-white shadow-sm transition-colors hover:bg-orange-600 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-orange-500/50 disabled:pointer-events-none disabled:opacity-50 whitespace-nowrap"
          title="Re-run workflow with inputs from this history run"
          :disabled="isBusy"
          @click="handleRerun"
        >
          <RotateCcw class="w-3.5 h-3.5 shrink-0" />
          <span>Re-run</span>
        </button>

        <div
          ref="menuContainerRef"
          class="relative"
        >
          <button
            type="button"
            data-testid="history-rerun-with-data-button"
            class="inline-flex h-7 items-center gap-1.5 rounded-full border border-border bg-background px-3 text-xs font-medium text-foreground shadow-sm transition-colors hover:bg-accent hover:text-accent-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40 disabled:pointer-events-none disabled:opacity-50 whitespace-nowrap"
            :aria-expanded="hasFailedNodes ? menuOpen : undefined"
            :aria-haspopup="hasFailedNodes ? 'menu' : undefined"
            title="Re-run using recorded outputs pinned for this run only"
            :disabled="isBusy"
            @click="handleRerunWithDataClick"
          >
            <Pin class="w-3.5 h-3.5 shrink-0" />
            <span>Re-run with Data</span>
            <ChevronDown
              v-if="hasFailedNodes"
              class="w-3.5 h-3.5 shrink-0 text-muted-foreground transition-transform"
              :class="menuOpen && 'rotate-180'"
            />
          </button>

          <Transition
            enter-active-class="transition-all duration-120 ease-out"
            leave-active-class="transition-all duration-100 ease-in"
            enter-from-class="opacity-0 translate-y-1"
            leave-to-class="opacity-0 translate-y-1"
          >
            <div
              v-if="menuOpen && hasFailedNodes"
              data-testid="history-rerun-error-menu"
              role="menu"
              class="absolute bottom-full right-0 mb-2 w-64 rounded-lg border border-border bg-popover p-1.5 text-popover-foreground shadow-lg z-40"
            >
              <p
                class="px-2 py-1 text-[11px] font-medium text-muted-foreground"
              >
                Failed nodes detected — re-run them?
              </p>
              <button
                type="button"
                role="menuitem"
                data-testid="history-rerun-failed-yes"
                class="flex w-full flex-col items-start gap-0.5 rounded-md px-2 py-1.5 text-left transition-colors hover:bg-accent hover:text-accent-foreground"
                @click="executeRerunWithData(true)"
              >
                <span class="flex items-center gap-1.5 text-xs font-medium">
                  Re-run failed nodes
                  <span
                    class="rounded bg-orange-500/15 px-1.5 py-0.5 text-[10px] font-medium text-orange-600 dark:text-orange-400"
                  >
                    Recommended
                  </span>
                </span>
                <span class="text-[11px] text-muted-foreground">
                  Pin successful outputs; re-execute failed nodes
                </span>
              </button>
              <button
                type="button"
                role="menuitem"
                data-testid="history-rerun-failed-no"
                class="flex w-full flex-col items-start gap-0.5 rounded-md px-2 py-1.5 text-left transition-colors hover:bg-accent hover:text-accent-foreground"
                @click="executeRerunWithData(false)"
              >
                <span class="text-xs font-medium">
                  Don't re-run failed nodes
                </span>
                <span class="text-[11px] text-muted-foreground">
                  Pin all recorded outputs, including failed nodes
                </span>
              </button>
            </div>
          </Transition>
        </div>

        <button
          type="button"
          data-testid="history-rerun-dismiss-button"
          class="inline-flex h-7 w-7 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-accent hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40"
          aria-label="Dismiss history re-run bar"
          title="Dismiss"
          @click="handleDismiss"
        >
          <X class="w-3.5 h-3.5" />
        </button>
      </div>
    </div>
  </Transition>
</template>
