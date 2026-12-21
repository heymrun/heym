import { computed, ref, watch } from "vue";
import axios from "axios";

import type { EvalSuite, HistoryCasePreview, HistorySourceNode } from "@/types/evals";
import { evalsApi } from "@/services/api";

export function useHistoryImport(
  props: { open: boolean; suiteId: string },
  onImported: (suite: EvalSuite) => void,
  onClose: () => void,
) {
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
  let activeSourceRequest = 0;
  const importedIds = new Set<string>();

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
    loadingPreviews.value = false;
    previews.value = [];
    skippedCount.value = 0;
    hasMore.value = false;
    offset.value = 0;
    previewsError.value = null;
    selectedTraceIds.value = new Set();
    importError.value = null;
  }

  async function loadSources(): Promise<void> {
    const requestId = ++activeSourceRequest;
    loadingSources.value = true;
    sourcesError.value = null;
    try {
      const result = await evalsApi.listHistorySources();
      if (requestId === activeSourceRequest) sources.value = result;
    } catch (err) {
      if (requestId !== activeSourceRequest) return;
      sources.value = [];
      sourcesError.value = extractErrorMessage(err, "Failed to load workflows.");
    } finally {
      if (requestId === activeSourceRequest) loadingSources.value = false;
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
      // Offset pages can overlap when a new execution arrives between requests.
      const unique = new Map<string, HistoryCasePreview>();
      if (append) {
        for (const item of previews.value) unique.set(item.trace_id, item);
      }
      for (const item of page.items) {
        if (!unique.has(item.trace_id) && !importedIds.has(item.trace_id)) {
          unique.set(item.trace_id, item);
        }
      }
      previews.value = [...unique.values()];
      skippedCount.value = append ? skippedCount.value + page.skipped_count : page.skipped_count;
      hasMore.value = page.has_more;
      offset.value = nextOffset + page.limit;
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
        importedIds.add(item.trace_id);
        const remainingSelected = new Set(selectedTraceIds.value);
        remainingSelected.delete(item.trace_id);
        selectedTraceIds.value = remainingSelected;
        importedCount += 1;
      }
      const updated = await evalsApi.getSuite(targetSuiteId);
      if (props.suiteId === targetSuiteId) {
        onImported(updated);
        onClose();
      }
    } catch (err) {
      if (importedCount > 0 && props.suiteId === targetSuiteId) {
        previews.value = previews.value.filter((item) => !importedIds.has(item.trace_id));
        try {
          const updated = await evalsApi.getSuite(targetSuiteId);
          if (props.suiteId === targetSuiteId) onImported(updated);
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
      activeSourceRequest += 1;
      loadingSources.value = false;
      sourcesError.value = null;
      importedIds.clear();
      selectedWorkflowId.value = "";
      selectedNodeId.value = "";
      resetPreviews();
      if (isOpen) void loadSources();
    },
    { immediate: true },
  );

  watch(
    () => props.suiteId,
    (nextId, prevId) => {
      if (prevId && nextId !== prevId && props.open) onClose();
    },
  );
  return {
    loadingSources,
    sourcesError,
    selectedWorkflowId,
    selectedNodeId,
    previews,
    skippedCount,
    hasMore,
    offset,
    loadingPreviews,
    previewsError,
    selectedTraceIds,
    isImporting,
    importError,
    workflowOptions,
    nodeOptions,
    allSelected,
    selectedCount,
    selectedToolWarningCount,
    loadPreviews,
    selectWorkflow,
    selectNode,
    toggleTrace,
    toggleAll,
    formatDate,
    importSelected,
  };
}
