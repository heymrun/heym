<script setup lang="ts">
import { computed, ref, watch } from "vue";
import axios from "axios";
import { AlertTriangle, Loader2 } from "lucide-vue-next";

import Button from "@/components/ui/Button.vue";
import Dialog from "@/components/ui/Dialog.vue";
import Label from "@/components/ui/Label.vue";
import SearchableSelect from "@/components/ui/SearchableSelect.vue";
import { evalsApi } from "@/services/api";
import type { EvalSuite, HistoryCasePreview, HistorySourceNode } from "@/types/evals";

interface Props {
  open: boolean;
  suiteId: string;
}

const props = defineProps<Props>();

const emit = defineEmits<{
  (e: "close"): void;
  (e: "imported", suite: EvalSuite): void;
}>();

const sources = ref<HistorySourceNode[]>([]);
const loadingSources = ref(false);
const sourcesError = ref<string | null>(null);

const selectedWorkflowId = ref("");
const selectedNodeId = ref("");

const previews = ref<HistoryCasePreview[]>([]);
const skippedCount = ref(0);
const hasMore = ref(false);
const offset = ref(0);
const pageSize = 20;

const loadingPreviews = ref(false);
const previewsError = ref<string | null>(null);

const selectedTraceIds = ref<Set<string>>(new Set());
const isImporting = ref(false);
const importError = ref<string | null>(null);

let activePreviewRequest = 0;

function extractErrorMessage(err: unknown, fallback: string): string {
  if (axios.isAxiosError(err)) {
    const detail = (err.response?.data as { detail?: unknown } | undefined)?.detail;
    if (typeof detail === "string" && detail.trim()) return detail;
  }
  return fallback;
}

const workflowOptions = computed(() => {
  const seen = new Map<string, string>();
  for (const source of sources.value) {
    if (!seen.has(source.workflow_id)) {
      seen.set(source.workflow_id, source.workflow_name);
    }
  }
  return [...seen.entries()].map(([value, label]) => ({ value, label }));
});

const nodeOptions = computed(() =>
  sources.value
    .filter((source) => source.workflow_id === selectedWorkflowId.value)
    .map((source) => ({
      value: source.node_id,
      label: source.node_label,
      hint: source.node_type === "agent" ? "Agent" : "LLM",
    })),
);

const allSelected = computed(
  () =>
    previews.value.length > 0 &&
    previews.value.every((item) => selectedTraceIds.value.has(item.trace_id)),
);

const selectedCount = computed(() => selectedTraceIds.value.size);

const selectedToolWarningCount = computed(
  () =>
    previews.value.filter(
      (item) => item.used_tools && selectedTraceIds.value.has(item.trace_id),
    ).length,
);

function resetPreviews(): void {
  activePreviewRequest += 1;
  previews.value = [];
  skippedCount.value = 0;
  hasMore.value = false;
  offset.value = 0;
  previewsError.value = null;
  selectedTraceIds.value = new Set();
  importError.value = null;
}

async function loadSources(): Promise<void> {
  loadingSources.value = true;
  sourcesError.value = null;
  try {
    sources.value = await evalsApi.listHistorySources();
  } catch (err) {
    sources.value = [];
    sourcesError.value = extractErrorMessage(err, "Failed to load workflows.");
  } finally {
    loadingSources.value = false;
  }
}

async function loadPreviews(nextOffset = 0, append = false): Promise<void> {
  const workflowId = selectedWorkflowId.value;
  const nodeId = selectedNodeId.value;
  if (!workflowId || !nodeId) {
    resetPreviews();
    return;
  }
  const requestId = ++activePreviewRequest;
  loadingPreviews.value = true;
  previewsError.value = null;
  importError.value = null;
  try {
    const page = await evalsApi.previewHistoryCases(workflowId, nodeId, pageSize, nextOffset);
    if (requestId !== activePreviewRequest) return;
    previews.value = append ? [...previews.value, ...page.items] : page.items;
    skippedCount.value = append ? skippedCount.value + page.skipped_count : page.skipped_count;
    hasMore.value = page.has_more;
    offset.value = nextOffset + pageSize;
    if (!append) selectedTraceIds.value = new Set();
  } catch (err) {
    if (requestId !== activePreviewRequest) return;
    if (!append) {
      previews.value = [];
      skippedCount.value = 0;
      hasMore.value = false;
    }
    previewsError.value = extractErrorMessage(err, "Failed to load execution history.");
  } finally {
    if (requestId === activePreviewRequest) loadingPreviews.value = false;
  }
}

function selectWorkflow(value: string | undefined): void {
  selectedWorkflowId.value = value ?? "";
  const nodes = sources.value.filter((source) => source.workflow_id === selectedWorkflowId.value);
  selectedNodeId.value = nodes.length === 1 ? nodes[0].node_id : "";
  resetPreviews();
  if (selectedNodeId.value) void loadPreviews(0, false);
}

function selectNode(value: string | undefined): void {
  selectedNodeId.value = value ?? "";
  resetPreviews();
  if (selectedNodeId.value) void loadPreviews(0, false);
}

function toggleTrace(traceId: string): void {
  const next = new Set(selectedTraceIds.value);
  if (next.has(traceId)) next.delete(traceId);
  else next.add(traceId);
  selectedTraceIds.value = next;
}

function toggleAll(): void {
  if (allSelected.value) {
    selectedTraceIds.value = new Set();
    return;
  }
  selectedTraceIds.value = new Set(previews.value.map((item) => item.trace_id));
}

function formatDate(iso: string): string {
  return new Date(iso).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

async function importSelected(): Promise<void> {
  if (isImporting.value) return;
  const targetSuiteId = props.suiteId;
  const items = previews.value.filter((item) => selectedTraceIds.value.has(item.trace_id));
  if (!targetSuiteId || items.length === 0) return;

  isImporting.value = true;
  importError.value = null;
  let importedCount = 0;
  try {
    for (const item of items) {
      await evalsApi.addTestCase(targetSuiteId, {
        input: item.input,
        expected_output: item.expected_output,
        input_mode: "text",
        expected_mode: "text",
      });
      importedCount += 1;
    }
    const updated = await evalsApi.getSuite(targetSuiteId);
    if (props.suiteId === targetSuiteId) {
      emit("imported", updated);
      emit("close");
    }
  } catch (err) {
    if (importedCount > 0 && props.suiteId === targetSuiteId) {
      try {
        emit("imported", await evalsApi.getSuite(targetSuiteId));
      } catch {
        // Keep the primary import error visible.
      }
    }
    if (props.suiteId === targetSuiteId) {
      const prefix = importedCount > 0 ? `Imported ${importedCount} of ${items.length}. ` : "";
      importError.value = prefix + extractErrorMessage(err, "Failed to import selected cases.");
    }
  } finally {
    isImporting.value = false;
  }
}

watch(
  () => props.open,
  (isOpen) => {
    if (!isOpen) return;
    selectedWorkflowId.value = "";
    selectedNodeId.value = "";
    resetPreviews();
    void loadSources();
  },
  { immediate: true },
);

watch(
  () => props.suiteId,
  (nextId, prevId) => {
    if (prevId && nextId !== prevId && props.open) emit("close");
  },
);
</script>

<template>
  <Dialog
    :open="open"
    title="Import from History"
    size="xl"
    @close="!isImporting && emit('close')"
  >
    <div class="space-y-4">
      <p class="text-xs text-muted-foreground">
        Select recorded LLM or Agent executions to copy as plain test cases. Expected outputs remain
        editable baseline examples.
      </p>

      <div
        v-if="sourcesError"
        role="alert"
        class="rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive"
      >
        {{ sourcesError }}
      </div>

      <div class="grid gap-3 sm:grid-cols-2">
        <div>
          <Label class="mb-1.5 block text-xs font-medium text-muted-foreground">Workflow</Label>
          <SearchableSelect
            :model-value="selectedWorkflowId || undefined"
            :options="workflowOptions"
            :disabled="loadingSources || isImporting"
            :placeholder="loadingSources ? 'Loading workflows...' : 'Select workflow'"
            search-placeholder="Search workflows..."
            data-testid="import-history-workflow"
            @update:model-value="selectWorkflow"
          />
        </div>
        <div>
          <Label class="mb-1.5 block text-xs font-medium text-muted-foreground">Node</Label>
          <SearchableSelect
            :model-value="selectedNodeId || undefined"
            :options="nodeOptions"
            :disabled="!selectedWorkflowId || isImporting"
            placeholder="Select LLM or Agent node"
            search-placeholder="Search nodes..."
            data-testid="import-history-node"
            @update:model-value="selectNode"
          />
        </div>
      </div>

      <div
        v-if="previewsError"
        role="alert"
        class="rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive"
      >
        {{ previewsError }}
      </div>

      <div
        v-if="loadingPreviews && previews.length === 0"
        class="flex items-center justify-center gap-2 rounded-lg border border-border/60 py-10 text-sm text-muted-foreground"
      >
        <Loader2 class="h-4 w-4 animate-spin" />
        Loading recent executions...
      </div>

      <div
        v-else-if="selectedWorkflowId && selectedNodeId && previews.length === 0 && !previewsError"
        class="rounded-lg border border-dashed border-border px-4 py-8 text-center text-sm text-muted-foreground"
      >
        No eligible executions found for this node.
        <span
          v-if="skippedCount > 0"
          class="mt-1 block text-xs"
        >
          {{ skippedCount }} skipped (encrypted, failed, missing trace, or unsupported content).
        </span>
      </div>

      <div
        v-else-if="previews.length > 0"
        class="space-y-2"
      >
        <div class="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
          <label class="flex cursor-pointer items-center gap-2">
            <input
              type="checkbox"
              class="h-4 w-4 rounded border-border"
              :checked="allSelected"
              :disabled="isImporting"
              @change="toggleAll"
            >
            <span>Select all ({{ previews.length }})</span>
          </label>
          <span v-if="skippedCount > 0">
            {{ skippedCount }} skipped
          </span>
        </div>

        <div class="max-h-[45vh] space-y-2 overflow-y-auto pr-1">
          <label
            v-for="item in previews"
            :key="item.trace_id"
            class="flex cursor-pointer items-start gap-3 rounded-lg border border-border/60 bg-card p-3 transition-colors hover:bg-muted/30"
          >
            <input
              type="checkbox"
              class="mt-0.5 h-4 w-4 shrink-0 rounded border-border"
              :checked="selectedTraceIds.has(item.trace_id)"
              :disabled="isImporting"
              @change="toggleTrace(item.trace_id)"
            >
            <div class="min-w-0 flex-1 space-y-1.5">
              <div class="flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
                <span>{{ formatDate(item.started_at) }}</span>
                <span v-if="item.model">· {{ item.model }}</span>
                <span
                  v-if="item.used_tools"
                  class="inline-flex items-center gap-1 rounded bg-amber-500/15 px-1.5 py-0.5 font-medium text-amber-700 dark:text-amber-300"
                  data-testid="import-history-tool-warning"
                >
                  <AlertTriangle class="h-3 w-3" />
                  Used tools
                </span>
              </div>
              <div class="grid gap-2 sm:grid-cols-2">
                <div class="rounded bg-muted/40 p-2">
                  <div class="mb-0.5 text-[10px] font-medium uppercase text-muted-foreground">
                    Input
                  </div>
                  <div class="max-h-20 overflow-y-auto whitespace-pre-wrap break-words font-mono text-xs">
                    {{ item.input }}
                  </div>
                </div>
                <div class="rounded bg-muted/40 p-2">
                  <div class="mb-0.5 text-[10px] font-medium uppercase text-muted-foreground">
                    Expected output
                  </div>
                  <div class="max-h-20 overflow-y-auto whitespace-pre-wrap break-words font-mono text-xs">
                    {{ item.expected_output }}
                  </div>
                </div>
              </div>
            </div>
          </label>
        </div>

        <div
          v-if="hasMore"
          class="flex justify-center pt-1"
        >
          <Button
            variant="outline"
            size="sm"
            :disabled="loadingPreviews || isImporting"
            @click="loadPreviews(offset, true)"
          >
            <Loader2
              v-if="loadingPreviews"
              class="h-3.5 w-3.5 animate-spin"
            />
            Load more
          </Button>
        </div>
      </div>

      <div
        v-if="selectedToolWarningCount > 0"
        class="flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-800 dark:text-amber-200"
      >
        <AlertTriangle class="mt-0.5 h-3.5 w-3.5 shrink-0" />
        <span>
          {{ selectedToolWarningCount }} selected case{{ selectedToolWarningCount === 1 ? "" : "s" }}
          used tools during execution. Prompt Suites run without those tools, so results may differ.
        </span>
      </div>

      <div
        v-if="importError"
        role="alert"
        class="rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive"
      >
        {{ importError }}
      </div>

      <div class="flex flex-wrap items-center justify-end gap-2 pt-1">
        <Button
          variant="outline"
          :disabled="isImporting"
          @click="emit('close')"
        >
          Cancel
        </Button>
        <Button
          :loading="isImporting"
          :disabled="selectedCount === 0 || isImporting"
          data-testid="import-history-confirm"
          @click="importSelected"
        >
          Import{{ selectedCount > 0 ? ` (${selectedCount})` : "" }}
        </Button>
      </div>
    </div>
  </Dialog>
</template>
