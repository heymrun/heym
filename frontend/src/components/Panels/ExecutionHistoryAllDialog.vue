<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import {
  ArrowDownToLine,
  ChevronDown,
  ChevronRight,
  Clock,
  Database,
  Loader2,
  Lock,
  LockOpen,
  Trash2,
  CheckCircle2,
  XCircle,
  RotateCcw,
  SkipForward,
  Circle,
  Copy,
  Check,
  ExternalLink,
  Search,
  X,
  RefreshCw,
  Radio,
} from "lucide-vue-next";

import type {
  ActiveExecutionItem,
  AllExecutionHistoryEntry,
  AllExecutionHistoryEntryLight,
  NodeResult,
  Workflow,
} from "@/types/workflow";

import ActiveExecutionStatusLabel from "@/components/Panels/ActiveExecutionStatusLabel.vue";
import { activeExecutionStatus } from "@/components/Panels/activeExecutionStatus";
import ExecutionHistoryAskAiButton from "@/components/Panels/ExecutionHistoryAskAiButton.vue";
import ExecutionHistoryStarterBadge from "@/components/Panels/ExecutionHistoryStarterBadge.vue";
import ExecutionHistoryTimeline from "@/components/Panels/ExecutionHistoryTimeline.vue";
import ExecutionHistoryViewToggle from "@/components/Panels/ExecutionHistoryViewToggle.vue";
import RunHistoryUnlockNotice from "@/components/Panels/RunHistoryUnlockNotice.vue";
import Button from "@/components/ui/Button.vue";
import Dialog from "@/components/ui/Dialog.vue";
import ImageLightbox from "@/components/ui/ImageLightbox.vue";
import SearchableSelect from "@/components/ui/SearchableSelect.vue";
import AutoRefreshControl from "@/components/ui/AutoRefreshControl.vue";
import {
  AUTO_REFRESH_MAX_SECONDS,
  HISTORY_AUTO_REFRESH_MIN_SECONDS,
} from "@/composables/useAutoRefresh";
import {
  getHistoryStatusBadgeClass,
  getHistoryTriggerSourceBadgeClass,
  HISTORY_STATUS_OPTIONS,
} from "@/lib/executionHistoryStatus";
import { collectRunImageSrcs, getOutputImageSrcs } from "@/lib/executionImages";
import { buildDisplayNodeResults, type DisplayNodeResult } from "@/lib/executionLog";
import { isOpenInNewTab } from "@/lib/paletteNavigate";
import { cn } from "@/lib/utils";
import { type UnlockedRunCandidate, withUnlockedMatches } from "@/lib/unlockedRunSearch";
import { workflowApi } from "@/services/api";
import { useWorkflowStore } from "@/stores/workflow";

interface Props {
  open: boolean;
  workflowId?: string;
  initialStatus?: string;
  initialExecutionId?: string;
}

const props = defineProps<Props>();
const emit = defineEmits<{
  (e: "close"): void;
}>();

const router = useRouter();
const workflowStore = useWorkflowStore();

const executionHistory = ref<AllExecutionHistoryEntryLight[]>([]);
const totalCount = ref(0);
const entryDetailsCache = ref<Map<string, AllExecutionHistoryEntry>>(new Map());
const selectedId = ref<string | null>(null);
const loading = ref(false);
const isRefreshing = ref(false);
const detailLoading = ref(false);
const clearing = ref(false);
const error = ref("");
const expandedNodes = ref<Set<string>>(new Set());
const detailContainerRef = ref<HTMLDivElement | null>(null);
const capturedMinHeight = ref<number | null>(null);
const searchActive = ref(false);
const searchQuery = ref("");
const selectedTriggerSource = ref<string | undefined>(undefined);
const selectedInstanceId = ref<string | undefined>(undefined);
/** Seeded from `initialStatus` (dashboard / board deep links) each time the dialog opens. */
const selectedStatus = ref<string | undefined>(undefined);
const searchInputRef = ref<HTMLInputElement | null>(null);
let searchDebounceTimer: ReturnType<typeof setTimeout> | null = null;
let skipNextStatusReload = false;
const SEARCH_DEBOUNCE_MS = 500;

const HISTORY_AUTO_REFRESH_PRESETS = [
  { value: "off", label: "Off" },
  { value: "1", label: "1s" },
  { value: "5", label: "5s" },
  { value: "custom", label: "Custom" },
] as const;
const activeExecutions = ref<ActiveExecutionItem[]>([]);
const isCancellingId = ref<string | null>(null);
const loadingMore = ref(false);
const listRef = ref<HTMLDivElement | null>(null);
/** Steps of a workflow run: the step list or the span timeline. Kept while the dialog is open. */
const nodeView = ref<"logs" | "timeline">("logs");
/** Graphs of workflows whose run timeline was opened, by workflow id (span inputs need the edges). */
const workflowGraphs = ref<Map<string, Pick<Workflow, "nodes" | "edges">>>(new Map());

const scopedActiveExecutions = computed<ActiveExecutionItem[]>(() => {
  if (!props.workflowId) return activeExecutions.value;
  return activeExecutions.value.filter((entry) => entry.workflow_id === props.workflowId);
});

const selectedEntry = computed<AllExecutionHistoryEntry | null>(() => {
  if (!selectedId.value) return null;
  return entryDetailsCache.value.get(selectedId.value) ?? null;
});

const nodeResults = computed<NodeResult[]>(() => {
  if (!selectedEntry.value?.node_results) return [];
  return selectedEntry.value.node_results.filter(
    (node) => node.status !== "skipped" && node.node_type !== "sticky"
  );
});

const isChatRun = computed<boolean>(() => {
  const runType = selectedEntry.value?.run_type;
  return runType === "dashboard_chat" || runType === "workflow_assistant";
});

/** Ask AI and the timeline apply to workflow runs only, not to chat or assistant runs. */
const isWorkflowRun = computed<boolean>(
  () =>
    Boolean(selectedEntry.value?.workflow_id) &&
    (selectedEntry.value?.run_type ?? "workflow") === "workflow",
);
const showTimeline = computed<boolean>(() => isWorkflowRun.value && nodeView.value === "timeline");
const selectedWorkflowGraph = computed<Pick<Workflow, "nodes" | "edges"> | null>(() => {
  const workflowId = selectedEntry.value?.workflow_id;
  return workflowId ? workflowGraphs.value.get(workflowId) ?? null : null;
});

/** Steps to show: node_results for workflow, or one synthetic step for chat. */
const stepsForDisplay = computed<NodeResult[]>(() => {
  if (!selectedEntry.value) return [];
  if (nodeResults.value.length > 0) return nodeResults.value;
  if (isChatRun.value && selectedEntry.value.outputs) {
    const out = selectedEntry.value.outputs as { text?: string };
    const errMsg = selectedEntry.value.status === "error" ? (out.text ?? "Error") : null;
    return [
      {
        node_id: "chat-response",
        node_label: "Assistant response",
        node_type: "chat",
        status: (selectedEntry.value.status === "error" ? "error" : "success") as NodeResult["status"],
        output: selectedEntry.value.outputs as Record<string, unknown>,
        execution_time_ms: selectedEntry.value.execution_time_ms,
        error: errMsg,
      },
    ];
  }
  return [];
});

const triggerSourceOptions = computed<Array<{ value: string | undefined; label: string }>>(() => {
  const sourceSet = new Set<string>();

  for (const entry of executionHistory.value) {
    const source = entry.trigger_source?.trim();
    if (source) {
      sourceSet.add(source);
    }
  }

  const selectedSource = selectedTriggerSource.value?.trim();
  if (selectedSource) {
    sourceSet.add(selectedSource);
  }

  return [
    { value: undefined, label: "All Tags" },
    ...Array.from(sourceSet)
      .sort((left, right) => left.localeCompare(right))
      .map((source) => ({ value: source, label: source })),
  ];
});

const displaySteps = computed<DisplayNodeResult[]>(() =>
  buildDisplayNodeResults(stepsForDisplay.value),
);

const runScreenshots = computed<string[]>(() => collectRunImageSrcs(stepsForDisplay.value));

const imageLightboxSrc = ref<string | null>(null);
const imageLightboxSrcs = ref<string[]>([]);

function openImageLightbox(src: string, gallery: readonly string[]): void {
  const unique = [...new Set(gallery.length > 0 ? gallery : [src])];
  if (!unique.includes(src)) {
    unique.unshift(src);
  }
  imageLightboxSrcs.value = unique;
  imageLightboxSrc.value = src;
}

function closeImageLightbox(): void {
  imageLightboxSrc.value = null;
  imageLightboxSrcs.value = [];
}

/** Options are derived from the loaded entries, so an instance that has left the
 * cluster still appears while its runs are on screen. The value is the id and
 * the label is the name: names are snapshots and two instances can share one. */
const instanceOptions = computed<Array<{ value: string | undefined; label: string }>>(() => {
  const names = new Map<string, string>();

  for (const entry of executionHistory.value) {
    const id = entry.executed_by_instance_id?.trim();
    if (!id || names.has(id)) continue;
    // History is newest first, so the first name seen for an id is the latest.
    names.set(id, entry.executed_by_instance_name?.trim() || id);
  }

  const selectedId = selectedInstanceId.value?.trim();
  if (selectedId && !names.has(selectedId)) {
    names.set(selectedId, selectedId);
  }

  return [
    { value: undefined, label: "All Instances" },
    ...Array.from(names.entries())
      .sort(([, left], [, right]) => left.localeCompare(right))
      .map(([id, name]) => ({ value: id, label: name })),
  ];
});

// Like the trigger-source filter beside it, this applies to the entries already
// loaded rather than to the whole table.
/** Unlocked runs stay unlocked while filters change; everything else is reloaded. */
function unlockedOnly(
  cache: Map<string, AllExecutionHistoryEntry>,
): Map<string, AllExecutionHistoryEntry> {
  return new Map([...cache].filter(([, entry]) => entry.unlocked));
}

const unlockedCandidates = computed<UnlockedRunCandidate[]>(() =>
  [...entryDetailsCache.value.values()]
    .filter((entry) => entry.unlocked)
    .filter((entry) => !props.workflowId || entry.workflow_id === props.workflowId)
    .map((entry) => ({
      item: {
        id: entry.id,
        workflow_id: entry.workflow_id,
        workflow_name: entry.workflow_name,
        run_type: entry.run_type ?? "workflow",
        started_at: entry.started_at,
        status: entry.status,
        execution_time_ms: entry.execution_time_ms,
        trigger_source: entry.trigger_source,
        recovered: entry.recovered,
        encrypted: true,
        executed_by_instance_id: entry.executed_by_instance_id,
        executed_by_instance_name: entry.executed_by_instance_name,
      },
      data: [entry.inputs, entry.outputs, entry.node_results],
    })),
);

const filteredExecutionHistory = computed<AllExecutionHistoryEntryLight[]>(() => {
  let entries = executionHistory.value;

  if (selectedTriggerSource.value) {
    entries = entries.filter((entry) => entry.trigger_source === selectedTriggerSource.value);
  }

  return withUnlockedMatches(entries, searchQuery.value, unlockedCandidates.value, {
    status: selectedStatus.value,
    triggerSource: selectedTriggerSource.value,
    instanceId: selectedInstanceId.value,
  });
});

/** Unlocked runs the server could not match by their content, counted with its total. */
const unlockedMatchCount = computed(
  () =>
    filteredExecutionHistory.value.filter(
      (entry) => !executionHistory.value.some((listed) => listed.id === entry.id),
    ).length,
);

const hasActiveFilters = computed<boolean>(
  () =>
    Boolean(searchQuery.value.trim()) ||
    Boolean(selectedTriggerSource.value) ||
    Boolean(selectedInstanceId.value) ||
    Boolean(selectedStatus.value),
);

async function ensureEntryLoaded(entryId: string): Promise<void> {
  if (entryDetailsCache.value.has(entryId)) return;
  detailLoading.value = true;
  try {
    const entry = await workflowApi.getHistoryEntry(entryId);
    const cache = new Map(entryDetailsCache.value);
    cache.set(entryId, entry);
    entryDetailsCache.value = cache;
  } catch {
    error.value = "Failed to load entry details";
  } finally {
    detailLoading.value = false;
  }
}

/** An encrypted run the user has not unlocked: its data sections stay hidden. */
const runLocked = computed(
  () => Boolean(selectedEntry.value?.encrypted && !selectedEntry.value.unlocked),
);

function onRunUnlocked(entry: AllExecutionHistoryEntry): void {
  const cache = new Map(entryDetailsCache.value);
  cache.set(entry.id, entry);
  entryDetailsCache.value = cache;
}

async function withPreferredRun(
  items: AllExecutionHistoryEntryLight[],
): Promise<AllExecutionHistoryEntryLight[]> {
  const preferred = props.initialExecutionId;
  if (!preferred || items.some((item) => item.id === preferred)) return items;
  try {
    const entry = await workflowApi.getHistoryEntry(preferred);
    const cache = new Map(entryDetailsCache.value);
    cache.set(entry.id, entry);
    entryDetailsCache.value = cache;
    return [
      {
        id: entry.id,
        workflow_id: entry.workflow_id,
        workflow_name: entry.workflow_name,
        run_type: entry.run_type ?? "workflow",
        started_at: entry.started_at,
        status: entry.status,
        execution_time_ms: entry.execution_time_ms,
        trigger_source: entry.trigger_source,
        recovered: entry.recovered,
        encrypted: entry.encrypted,
        executed_by_instance_id: entry.executed_by_instance_id,
        executed_by_instance_name: entry.executed_by_instance_name,
      },
      ...items,
    ];
  } catch {
    return items;
  }
}

function chooseSelectedId(items: AllExecutionHistoryEntryLight[]): string | null {
  const preferred = props.initialExecutionId;
  if (preferred && items.some((item) => item.id === preferred)) return preferred;
  return items[0]?.id ?? null;
}

async function loadHistory(): Promise<void> {
  loading.value = true;
  error.value = "";
  try {
    const [historyResult, activeResult] = await Promise.allSettled([
      workflowApi.getAllHistory(
        50,
        0,
        searchQuery.value || undefined,
        selectedStatus.value,
        selectedTriggerSource.value,
        props.workflowId,
        selectedInstanceId.value,
      ),
      workflowApi.getActiveExecutions(),
    ]);
    if (historyResult.status === "fulfilled") {
      const items = await withPreferredRun(historyResult.value.items);
      executionHistory.value = items;
      totalCount.value = historyResult.value.total;
      selectedId.value = chooseSelectedId(items);
      if (selectedId.value) {
        await ensureEntryLoaded(selectedId.value);
        if (props.initialExecutionId && selectedId.value === props.initialExecutionId) {
          await nextTick();
          document
            .querySelector(`[data-execution-id="${selectedId.value}"]`)
            ?.scrollIntoView({ block: "nearest" });
        }
      }
    } else {
      executionHistory.value = [];
      totalCount.value = 0;
      error.value = "Failed to load history";
    }
    activeExecutions.value =
      activeResult.status === "fulfilled" ? activeResult.value : [];
  } finally {
    loading.value = false;
  }
}

function cancelScheduledSearchReload(): boolean {
  if (!searchDebounceTimer) return false;

  clearTimeout(searchDebounceTimer);
  searchDebounceTimer = null;
  return true;
}

function scheduleSearchReload(): void {
  cancelScheduledSearchReload();
  searchDebounceTimer = setTimeout(() => {
    searchDebounceTimer = null;
    void loadHistory();
  }, SEARCH_DEBOUNCE_MS);
}

function handleKeyDown(event: KeyboardEvent): void {
  if (!props.open) return;
  const tag = (event.target as HTMLElement)?.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
  if (event.key === "s" || event.key === "S") {
    event.preventDefault();
    toggleSearch();
  }
}

watch(
  () => props.open,
  async (open) => {
    if (open) {
      document.addEventListener("keydown", handleKeyDown);
    } else {
      document.removeEventListener("keydown", handleKeyDown);
      searchActive.value = false;
      searchQuery.value = "";
      selectedTriggerSource.value = undefined;
      selectedInstanceId.value = undefined;
      selectedStatus.value = undefined;
      nodeView.value = "logs";
      cancelScheduledSearchReload();
      delete document.body.dataset.heymOverlayEscapeTrap;
      return;
    }
    capturedMinHeight.value = null;
    loading.value = true;
    error.value = "";
    expandedNodes.value = new Set();
    entryDetailsCache.value = unlockedOnly(entryDetailsCache.value);
    searchActive.value = false;
    searchQuery.value = "";
    selectedTriggerSource.value = undefined;
    const seededStatus = props.initialStatus || undefined;
    if (selectedStatus.value !== seededStatus) {
      // loadHistory below already applies it; skip the watcher's second reload.
      skipNextStatusReload = true;
      selectedStatus.value = seededStatus;
    }
    await loadHistory();
  }
);

watch(
  [() => props.open, searchActive, searchQuery],
  ([open, active, query]) => {
    if (open && active && query.length > 0) {
      document.body.dataset.heymOverlayEscapeTrap = "true";
      return;
    }

    delete document.body.dataset.heymOverlayEscapeTrap;
  },
  { immediate: true },
);

watch([showTimeline, () => selectedEntry.value?.workflow_id], async ([show, workflowId]) => {
  if (!show || !workflowId || workflowGraphs.value.has(workflowId)) return;
  try {
    const workflow = await workflowApi.get(workflowId);
    workflowGraphs.value = new Map(workflowGraphs.value).set(workflowId, {
      nodes: workflow.nodes,
      edges: workflow.edges,
    });
  } catch {
    // The timeline still draws without the graph; only span inputs and sub-agent nesting are missing.
  }
});

watch(selectedTriggerSource, async () => {
  if (!props.open) return;

  cancelScheduledSearchReload();
  entryDetailsCache.value = unlockedOnly(entryDetailsCache.value);
  expandedNodes.value = new Set();
  await loadHistory();
});

watch(selectedInstanceId, async () => {
  if (!props.open) return;

  cancelScheduledSearchReload();
  entryDetailsCache.value = unlockedOnly(entryDetailsCache.value);
  expandedNodes.value = new Set();
  await loadHistory();
});

watch(selectedStatus, async () => {
  if (skipNextStatusReload) {
    skipNextStatusReload = false;
    return;
  }
  if (!props.open) return;

  cancelScheduledSearchReload();
  entryDetailsCache.value = unlockedOnly(entryDetailsCache.value);
  expandedNodes.value = new Set();
  await loadHistory();
});

watch(filteredExecutionHistory, async (items) => {
  if (items.some((entry) => entry.id === selectedId.value)) {
    return;
  }

  const preferred = props.initialExecutionId;
  const nextId =
    preferred && items.some((entry) => entry.id === preferred)
      ? preferred
      : items[0]?.id ?? null;
  selectedId.value = nextId;
  expandedNodes.value = new Set();

  if (nextId) {
    await ensureEntryLoaded(nextId);
  }
});

onUnmounted(() => {
  document.removeEventListener("keydown", handleKeyDown);
  cancelScheduledSearchReload();
  delete document.body.dataset.heymOverlayEscapeTrap;
});

watch(
  [() => selectedEntry.value, () => detailLoading.value],
  ([entry, loading]) => {
    if (entry && !loading && capturedMinHeight.value === null) {
      nextTick(() => {
        if (detailContainerRef.value) {
          capturedMinHeight.value = detailContainerRef.value.offsetHeight;
        }
      });
    }
  },
  { flush: "post" }
);

function formatTime(value: string): string {
  return new Date(value).toLocaleString();
}

function isChatEntry(entry: AllExecutionHistoryEntryLight): boolean {
  return entry.run_type === "dashboard_chat" || entry.run_type === "workflow_assistant";
}

/** Workflow runs can be opened on their canvas; chat and assistant runs cannot. */
function entryTitle(entry: AllExecutionHistoryEntryLight): string {
  return isChatEntry(entry)
    ? "Click to select this run"
    : "Double-click to bring this run to the canvas, Ctrl/Cmd+click to open it in a new tab";
}

async function selectEntry(entryId: string): Promise<void> {
  selectedId.value = entryId;
  expandedNodes.value = new Set();
  await ensureEntryLoaded(entryId);
}

/**
 * Row click: Ctrl/Cmd+click opens the run's deep link in a new tab and leaves
 * the dialog alone; a plain click still selects the run. Chat and assistant
 * runs have no workflow, so they fall back to a plain select.
 *
 * `window.open` stays synchronous so the browser counts it as a user gesture;
 * awaiting `selectEntry` first would get it popup-blocked.
 */
function handleEntryClick(event: MouseEvent, entry: AllExecutionHistoryEntryLight): void {
  const runType = entry.run_type ?? "workflow";
  const workflowId = runType === "workflow" ? entry.workflow_id : null;
  if (workflowId && event.detail === 1 && isOpenInNewTab(event)) {
    const href = router.resolve({
      name: "editor",
      params: { id: workflowId, executionId: entry.id },
    }).href;
    window.open(href, "_blank", "noopener");
    return;
  }
  void selectEntry(entry.id);
}

/**
 * Ctrl/Cmd+double-click is still a modified gesture. The first click already
 * opened a tab, so do not bring the run onto this tab's canvas as well.
 */
function handleEntryDoubleClick(event: MouseEvent, entry: AllExecutionHistoryEntryLight): void {
  if (isOpenInNewTab(event)) return;
  void openEntryOnCanvas(entry.id);
}

async function refreshHistory(): Promise<void> {
  cancelScheduledSearchReload();
  isRefreshing.value = true;
  const previousSelectedId = selectedId.value;
  const previousCache = new Map(entryDetailsCache.value);
  error.value = "";
  try {
    const [historyResult, activeResult] = await Promise.allSettled([
      workflowApi.getAllHistory(
        50,
        0,
        searchQuery.value || undefined,
        selectedStatus.value,
        selectedTriggerSource.value,
        props.workflowId,
        selectedInstanceId.value,
      ),
      workflowApi.getActiveExecutions(),
    ]);
    if (historyResult.status === "fulfilled") {
      const newItems = historyResult.value.items;
      executionHistory.value = newItems;
      totalCount.value = historyResult.value.total;
      // Keep only cache entries that are still in the new list.
      const newCache = new Map<string, AllExecutionHistoryEntry>();
      for (const [k, v] of previousCache) {
        if (newItems.some((item) => item.id === k)) {
          newCache.set(k, v);
        }
      }
      entryDetailsCache.value = newCache;
      // Keep current selection if still present, else pick first.
      const stillExists =
        previousSelectedId !== null && newItems.some((item) => item.id === previousSelectedId);
      if (!stillExists) {
        const firstId = newItems[0]?.id ?? null;
        selectedId.value = firstId;
        expandedNodes.value = new Set();
        if (firstId) {
          await ensureEntryLoaded(firstId);
        }
      } else if (!newCache.has(previousSelectedId!)) {
        await ensureEntryLoaded(previousSelectedId!);
      }
    } else {
      error.value = "Failed to refresh history";
    }
    activeExecutions.value =
      activeResult.status === "fulfilled" ? activeResult.value : [];
  } finally {
    isRefreshing.value = false;
  }
}

async function clearAllHistory(): Promise<void> {
  if (!confirm("Are you sure you want to clear all execution history? (History for shared workflows will be retained.)")) return;
  cancelScheduledSearchReload();
  clearing.value = true;
  try {
    await workflowApi.clearAllHistory();
    await refreshHistory();
  } catch {
    error.value = "Failed to clear history";
  } finally {
    clearing.value = false;
  }
}

async function deleteEntry(entryId: string): Promise<void> {
  if (!confirm("Delete this run? This cannot be undone.")) return;
  const visibleIds = filteredExecutionHistory.value.map((item) => item.id);
  const index = visibleIds.indexOf(entryId);
  const neighborId = visibleIds[index + 1] ?? visibleIds[index - 1] ?? null;
  try {
    await workflowApi.deleteHistoryEntry(entryId);
  } catch {
    error.value = "Failed to delete the run";
    return;
  }
  error.value = "";
  executionHistory.value = executionHistory.value.filter((item) => item.id !== entryId);
  totalCount.value = Math.max(0, totalCount.value - 1);
  const cache = new Map(entryDetailsCache.value);
  cache.delete(entryId);
  entryDetailsCache.value = cache;
  if (selectedId.value !== entryId) return;
  selectedId.value = neighborId;
  expandedNodes.value = new Set();
  if (neighborId) {
    await ensureEntryLoaded(neighborId);
  }
}

async function cancelActiveExecution(item: ActiveExecutionItem): Promise<void> {
  isCancellingId.value = item.execution_id;
  try {
    await workflowApi.cancelExecution(item.workflow_id, item.execution_id);
  } catch {
    // 404 = already finished
  } finally {
    isCancellingId.value = null;
    // Only abort the live SSE stream when the canvas is on this very execution; a
    // second run of the same workflow must survive.
    await workflowStore.stopExecutionIfCurrent(item.execution_id);
    await loadHistory();
  }
}

function openActiveExecution(item: ActiveExecutionItem): void {
  void router.push({
    name: "editor",
    params: { id: item.workflow_id, executionId: item.execution_id },
  });
  emit("close");
}

function toggleSearch(): void {
  searchActive.value = !searchActive.value;
  if (searchActive.value) {
    nextTick(() => searchInputRef.value?.focus());
  } else {
    const hadPendingSearchReload = cancelScheduledSearchReload();
    if (!searchQuery.value && !hadPendingSearchReload) return;

    searchQuery.value = "";
    void loadHistory();
  }
}

function onSearchInput(event: Event): void {
  searchQuery.value = (event.target as HTMLInputElement).value;
  scheduleSearchReload();
}

function clearSearch(): void {
  searchQuery.value = "";
  cancelScheduledSearchReload();
  void loadHistory();
  searchInputRef.value?.focus();
}

async function loadMore(): Promise<void> {
  if (loadingMore.value || loading.value) return;
  if (executionHistory.value.length >= totalCount.value) return;
  loadingMore.value = true;
  try {
    const result = await workflowApi.getAllHistory(
      50,
      executionHistory.value.length,
      searchQuery.value || undefined,
      selectedStatus.value,
      selectedTriggerSource.value,
      props.workflowId,
      selectedInstanceId.value,
    );
    executionHistory.value = [...executionHistory.value, ...result.items];
    totalCount.value = result.total;
  } finally {
    loadingMore.value = false;
  }
}

function onListScroll(event: Event): void {
  const el = event.currentTarget as HTMLElement;
  if (loadingMore.value || loading.value) return;
  if (executionHistory.value.length >= totalCount.value) return;
  if (el.scrollTop + el.clientHeight >= el.scrollHeight - 60) {
    void loadMore();
  }
}

function handleDialogEscape(event: KeyboardEvent): void {
  // The lightbox closes itself on Escape; keep the history dialog open behind it.
  if (imageLightboxSrc.value) {
    event.preventDefault();
    return;
  }

  if (!searchActive.value || !searchQuery.value) {
    return;
  }

  cancelScheduledSearchReload();

  event.preventDefault();
  event.stopImmediatePropagation();
  searchQuery.value = "";
  searchActive.value = false;
  void loadHistory();
}

function toggleNode(nodeKey: string): void {
  const newSet = new Set(expandedNodes.value);
  if (newSet.has(nodeKey)) {
    newSet.delete(nodeKey);
  } else {
    newSet.add(nodeKey);
  }
  expandedNodes.value = newSet;
  if (newSet.has(nodeKey)) {
    nextTick(() => {
      const el = document.querySelector(`[data-node-key="${nodeKey}"]`);
      el?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
  }
}

function isNodeExpanded(nodeKey: string): boolean {
  return expandedNodes.value.has(nodeKey);
}

function getStatusIcon(status: string): typeof CheckCircle2 {
  switch (status) {
    case "success":
      return CheckCircle2;
    case "error":
    case "failed":
      return XCircle;
    case "pending":
      return Clock;
    case "skipped":
      return SkipForward;
    case "cached":
      return Database;
    default:
      return Circle;
  }
}

function getStatusColor(status: string): string {
  switch (status) {
    case "success":
      return "text-emerald-500";
    case "error":
    case "failed":
      return "text-red-500";
    case "pending":
      return "text-amber-500";
    case "skipped":
      return "text-gray-400";
    case "cached":
      return "text-sky-400";
    default:
      return "text-muted-foreground";
  }
}

function formatOutput(output: Record<string, unknown>): string {
  return JSON.stringify(output, null, 2);
}

interface ToolCallEntry {
  name: string;
  arguments: Record<string, unknown>;
  result: unknown;
}

function getToolCalls(output: unknown): ToolCallEntry[] | undefined {
  const o = output as Record<string, unknown> | undefined;
  const arr = o?.tool_calls;
  return Array.isArray(arr) ? (arr as ToolCallEntry[]) : undefined;
}

function getSkillsUsed(output: unknown): string[] | undefined {
  const o = output as Record<string, unknown> | undefined;
  const arr = o?.skills_used;
  return Array.isArray(arr) ? (arr as string[]) : undefined;
}

/** True when step is from chat run (tool/assistant step with request + response_summary). */
function isChatStepOutput(output: Record<string, unknown>): boolean {
  return typeof (output as { response_summary?: unknown }).response_summary !== "undefined";
}

function getStepRequest(output: Record<string, unknown>): Record<string, unknown> {
  const req = (output as { request?: Record<string, unknown> }).request;
  return req && typeof req === "object" ? req : {};
}

function getStepResponseSummary(output: Record<string, unknown>): string {
  const s = (output as { response_summary?: string }).response_summary;
  return typeof s === "string" ? s : "";
}

function getHitlReviewUrl(output: unknown): string | null {
  const reviewUrl = (output as { reviewUrl?: unknown } | undefined)?.reviewUrl;
  return typeof reviewUrl === "string" ? reviewUrl : null;
}

function getHitlShareMarkdown(output: unknown): string | null {
  const shareMarkdown = (output as { shareMarkdown?: unknown } | undefined)?.shareMarkdown;
  return typeof shareMarkdown === "string" ? shareMarkdown : null;
}

interface HITLResolvedPayload {
  decision: "accepted" | "edited" | "refused";
  summary?: string;
  reviewText?: string;
  originalDraft?: string;
  editedText?: string;
  refusalReason?: string;
  approvedMarkdown?: string;
  requestId?: string;
}

function normalizeHitlResolvedPayload(output: unknown): HITLResolvedPayload | null {
  const o = output as Record<string, unknown> | undefined;
  if (!o || typeof o.decision !== "string") return null;
  if (!["accepted", "edited", "refused"].includes(o.decision)) return null;
  return {
    decision: o.decision as HITLResolvedPayload["decision"],
    summary: typeof o.summary === "string" ? o.summary : undefined,
    reviewText: typeof o.reviewText === "string" ? o.reviewText : undefined,
    originalDraft: typeof o.originalDraft === "string" ? o.originalDraft : undefined,
    editedText: typeof o.editedText === "string" ? o.editedText : undefined,
    refusalReason: typeof o.refusalReason === "string" ? o.refusalReason : undefined,
    approvedMarkdown:
      typeof o.approvedMarkdown === "string" ? o.approvedMarkdown : undefined,
    requestId: typeof o.requestId === "string" ? o.requestId : undefined,
  };
}

function getHitlHistory(output: unknown): HITLResolvedPayload[] {
  const o = output as Record<string, unknown> | undefined;
  const rawHistory = o?.hitlHistory;
  if (Array.isArray(rawHistory)) {
    return rawHistory
      .map(entry => normalizeHitlResolvedPayload(entry))
      .filter((entry): entry is HITLResolvedPayload => entry !== null);
  }
  const single = normalizeHitlResolvedPayload(output);
  return single ? [single] : [];
}

function getHitlDecisionLabel(decision: HITLResolvedPayload["decision"]): string {
  switch (decision) {
    case "accepted":
      return "Accepted";
    case "edited":
      return "Edited";
    case "refused":
      return "Refused";
  }
}

function trimDuplicatedPrefix(value: string, prefix: string): string {
  let text = value.trimStart();
  const duplicatePrefix = prefix.trim();
  if (!text || !duplicatePrefix) return text;

  while (text.startsWith(duplicatePrefix)) {
    text = text.slice(duplicatePrefix.length).replace(/^[\s:.-]+/, "").trimStart();
  }

  return text;
}

function normalizeDuplicateLineKey(value: string): string {
  return value
    .trim()
    .replace(/[.!?。！？]+$/g, "")
    .replace(/\s+/g, " ")
    .toLocaleLowerCase();
}

function removeConsecutiveDuplicateLines(value: string): string {
  const lines = value.split(/\r?\n/);
  const dedupedLines: string[] = [];
  let previousNonEmptyKey = "";

  for (const line of lines) {
    const key = normalizeDuplicateLineKey(line);
    if (key && key === previousNonEmptyKey) {
      continue;
    }
    dedupedLines.push(line);
    if (key) {
      previousNonEmptyKey = key;
    }
  }

  return dedupedLines.join("\n").trim();
}

function getDedupedReviewText(value: string, summary?: string): string {
  return removeConsecutiveDuplicateLines(trimDuplicatedPrefix(value, summary || ""));
}

function getHitlDecisionText(payload: HITLResolvedPayload): string | null {
  let text: string | null = null;
  if (payload.decision === "edited") {
    text = payload.editedText || payload.reviewText || payload.approvedMarkdown || null;
  } else if (payload.decision === "accepted") {
    text = payload.reviewText || payload.approvedMarkdown || payload.originalDraft || null;
  } else {
    text = payload.refusalReason || payload.reviewText || null;
  }

  const dedupedText = getDedupedReviewText(text || "", payload.summary);
  return dedupedText || null;
}

function expandAll(): void {
  const newSet = new Set<string>();
  for (const node of displaySteps.value) {
    newSet.add(node.displayKey);
  }
  expandedNodes.value = newSet;
}

function collapseAll(): void {
  expandedNodes.value = new Set();
}

const copiedField = ref<string | null>(null);

async function copyToClipboard(content: unknown, field: string): Promise<void> {
  try {
    const text = typeof content === "string" ? content : JSON.stringify(content, null, 2);
    await navigator.clipboard.writeText(text);
    copiedField.value = field;
    setTimeout(() => {
      copiedField.value = null;
    }, 2000);
  } catch {
    // Clipboard API failed
  }
}

const pendingHitlUrl = computed<string | null>(() => {
  if (selectedEntry.value?.status !== "pending") return null;
  for (const node of nodeResults.value) {
    const url = getHitlReviewUrl(node.output);
    if (url) return url;
  }
  return null;
});

function openExternal(url: string): void {
  window.open(url, "_blank", "noopener");
}

/** Double-click shortcut: select the run, then open it on its workflow canvas. */
async function openEntryOnCanvas(entryId: string): Promise<void> {
  await selectEntry(entryId);
  bringToCanvas();
}

function bringToCanvas(): void {
  // A locked encrypted run has no data to bring; it stays selected with its Unlock notice.
  if (runLocked.value) return;
  if (!selectedEntry.value?.workflow_id) return;
  void router.push({
    name: "editor",
    params: {
      id: selectedEntry.value.workflow_id,
      executionId: selectedEntry.value.id,
    },
  });
  emit("close");
}
</script>

<template>
  <Dialog
    :open="open"
    title="Execution History"
    size="5xl"
    inline-header-actions
    content-class="!h-[min(90vh,calc(100dvh-2rem))] sm:!h-[min(85vh,calc(100dvh-3rem))]"
    :close-on-escape="!searchActive || !searchQuery"
    @close="emit('close')"
    @escape="handleDialogEscape"
  >
    <template
      v-if="isWorkflowRun && selectedEntry"
      #header-actions
    >
      <ExecutionHistoryAskAiButton
        :workflow-id="selectedEntry.workflow_id"
        :workflow-name="selectedEntry.workflow_name"
        :execution-id="selectedEntry.id"
        @navigate="emit('close')"
      />
    </template>

    <div class="space-y-3 sm:space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-x-2 gap-y-3 sm:grid sm:grid-cols-[auto_minmax(0,1fr)_auto] sm:gap-3">
        <p class="order-1 self-center shrink-0 text-base leading-none text-muted-foreground">
          {{ totalCount + unlockedMatchCount }} run(s)
        </p>
        <div class="order-2 ml-auto flex items-center gap-1 sm:gap-2 sm:order-3 sm:col-start-3 flex-wrap justify-end shrink-0">
          <AutoRefreshControl
            :active="open"
            :preset-options="[...HISTORY_AUTO_REFRESH_PRESETS]"
            :bounds="{
              minSeconds: HISTORY_AUTO_REFRESH_MIN_SECONDS,
              maxSeconds: AUTO_REFRESH_MAX_SECONDS,
            }"
            default-custom-seconds="10"
            @refresh="refreshHistory"
          />
          <Button
            variant="ghost"
            size="sm"
            :disabled="loading"
            @click="refreshHistory"
          >
            <RefreshCw
              class="w-4 h-4"
              :class="{ 'animate-spin': loading }"
            />
          </Button>
          <Button
            v-if="totalCount > 0 || hasActiveFilters"
            variant="ghost"
            size="sm"
            :class="searchActive ? 'bg-primary/10 text-primary' : ''"
            @click="toggleSearch"
          >
            <Search class="w-4 h-4" />
          </Button>
          <Button
            v-if="totalCount > 0 || selectedTriggerSource || searchQuery"
            variant="destructive"
            size="sm"
            :loading="clearing"
            @click="clearAllHistory"
          >
            <Trash2 class="w-4 h-4 sm:mr-1" />
            <span class="hidden lg:inline">Clear All</span>
          </Button>
        </div>
        <div class="order-3 w-full grid grid-cols-1 gap-2 min-[400px]:grid-cols-2 min-[400px]:max-sm:[&>*:last-child:nth-child(odd)]:col-span-2 sm:order-2 sm:col-span-1 sm:col-start-2 sm:row-start-1 sm:grid-cols-3 sm:min-w-0">
          <SearchableSelect
            v-if="totalCount > 0 || hasActiveFilters"
            v-model="selectedStatus"
            :options="[...HISTORY_STATUS_OPTIONS]"
            placeholder=""
            search-placeholder="Search statuses..."
            class="min-w-0 w-full"
            hide-trigger-icon
            data-testid="all-execution-history-status-filter"
          />
          <SearchableSelect
            v-if="triggerSourceOptions.length > 1 || selectedTriggerSource"
            v-model="selectedTriggerSource"
            :options="triggerSourceOptions"
            placeholder=""
            search-placeholder="Search tags..."
            class="min-w-0 w-full"
            hide-trigger-icon
          />
          <SearchableSelect
            v-if="instanceOptions.length > 1 || selectedInstanceId"
            v-model="selectedInstanceId"
            :options="instanceOptions"
            placeholder=""
            search-placeholder="Search instances..."
            class="min-w-0 w-full"
            hide-trigger-icon
          />
        </div>
      </div>

      <div
        v-if="searchActive"
        class="flex flex-col gap-2 sm:gap-3 sm:flex-row sm:items-center"
      >
        <div
          class="relative flex-1"
        >
          <Search class="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground pointer-events-none" />
          <input
            ref="searchInputRef"
            :value="searchQuery"
            type="text"
            placeholder="Search by workflow name, trigger, status..."
            class="w-full pl-9 pr-8 py-2 text-sm rounded-lg border border-border/50 bg-muted/30 focus:outline-none focus:ring-2 focus:ring-primary/30 focus:border-primary/50 transition-colors"
            @input="onSearchInput"
          >
          <button
            v-if="searchQuery"
            class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground transition-colors"
            type="button"
            @click="clearSearch"
          >
            <X class="w-4 h-4" />
          </button>
        </div>
      </div>

      <div
        v-if="loading && !isRefreshing"
        class="text-sm text-muted-foreground text-center py-8"
      >
        Loading history...
      </div>

      <div
        v-else-if="error && !isRefreshing"
        class="text-sm text-destructive text-center py-8"
      >
        {{ error }}
      </div>

      <div
        v-else-if="totalCount === 0 && scopedActiveExecutions.length === 0 && !hasActiveFilters && !isRefreshing"
        class="text-sm text-muted-foreground text-center py-8"
      >
        No executions yet.
      </div>

      <div
        v-else
        class="grid gap-3 sm:gap-4"
        :class="{ 'opacity-50 pointer-events-none': isRefreshing }"
      >
        <!-- Running executions -->
        <div
          v-if="scopedActiveExecutions.length > 0"
          class="space-y-1"
        >
          <div
            v-for="active in scopedActiveExecutions"
            :key="active.execution_id"
            class="flex flex-col sm:flex-row sm:items-center justify-between gap-2 sm:gap-3 p-2.5 rounded-md border border-blue-500/30 bg-blue-500/10"
          >
            <div class="min-w-0 flex-1">
              <div class="flex items-center gap-2">
                <ActiveExecutionStatusLabel
                  :item="active"
                  size="md"
                />
                <span class="text-sm text-muted-foreground truncate">
                  {{ formatTime(active.started_at) }}
                </span>
              </div>
              <div class="text-xs text-muted-foreground mt-0.5 pl-6">
                {{ active.workflow_name }} · In progress...
              </div>
            </div>
            <div class="flex shrink-0 items-center gap-1 sm:gap-1.5">
              <Button
                v-if="activeExecutionStatus(active).canOpenLive"
                variant="outline"
                size="sm"
                class="h-6 px-2 text-xs"
                :data-testid="`open-live-execution-${active.execution_id}`"
                @click="openActiveExecution(active)"
              >
                <Radio class="sm:mr-1 h-3 w-3" />
                <span class="hidden sm:inline">Open live canvas</span>
              </Button>
              <Button
                variant="destructive"
                size="sm"
                class="h-6 px-2 text-xs"
                :disabled="isCancellingId === active.execution_id"
                @click="cancelActiveExecution(active)"
              >
                <Loader2
                  v-if="isCancellingId === active.execution_id"
                  class="w-3 h-3 animate-spin mr-1"
                />
                Cancel
              </Button>
            </div>
          </div>
          <div
            v-if="totalCount > 0 || executionHistory.length > 0"
            class="border-t border-border/40 my-1"
          />
        </div>

        <div
          v-if="filteredExecutionHistory.length === 0 && hasActiveFilters"
          class="text-sm text-muted-foreground text-center py-4"
        >
          No runs match the current filters.
        </div>
        <div
          v-else-if="totalCount > 0"
          ref="listRef"
          class="space-y-2 max-h-48 overflow-auto pr-2"
          @scroll.passive="onListScroll"
        >
          <div
            v-for="entry in filteredExecutionHistory"
            :key="entry.id"
            class="group relative"
          >
            <button
              class="w-full text-left p-3 rounded-md border bg-muted/20 hover:bg-muted/40 transition-colors"
              :class="cn(selectedEntry?.id === entry.id && 'border-primary/60 bg-primary/10')"
              :title="entryTitle(entry)"
              :data-execution-id="entry.id"
              :data-testid="`all-execution-history-entry-${entry.id}`"
              @click="handleEntryClick($event, entry)"
              @dblclick="handleEntryDoubleClick($event, entry)"
            >
              <div class="flex items-center justify-between gap-2">
                <div class="flex items-center gap-2 min-w-0 flex-1">
                  <Clock class="w-4 h-4 text-muted-foreground shrink-0" />
                  <span class="text-sm font-medium truncate">{{ formatTime(entry.started_at) }}</span>
                  <span
                    v-if="getHistoryStatusBadgeClass(entry.status)"
                    class="px-1.5 py-0.5 text-[10px] font-semibold rounded uppercase shrink-0 hidden sm:inline"
                    :class="getHistoryStatusBadgeClass(entry.status)"
                  >
                    {{ entry.status }}
                  </span>
                  <span
                    v-if="entry.trigger_source"
                    class="px-1.5 py-0.5 text-[10px] font-semibold rounded uppercase shrink-0 hidden sm:inline"
                    :class="getHistoryTriggerSourceBadgeClass(entry.trigger_source)"
                  >
                    {{ entry.trigger_source }}
                  </span>
                  <ExecutionHistoryStarterBadge
                    :user-id="entry.executed_by_user_id"
                    :name="entry.executed_by_user_name"
                    size="md"
                    class="max-w-[45%] shrink-0"
                  />
                  <span
                    v-if="entry.executed_by_instance_name"
                    :title="entry.executed_by_instance_id ?? ''"
                    class="max-w-[45%] truncate px-1.5 py-0.5 text-[10px] font-semibold rounded bg-sky-500/20 text-sky-400 shrink-0"
                  >
                    {{ entry.executed_by_instance_name }}
                  </span>
                  <span
                    v-if="entry.recovered"
                    class="px-1 py-0.5 rounded bg-amber-500/20 text-amber-400 shrink-0 hidden sm:inline-flex items-center"
                    title="This run was automatically re-run after a server restart"
                  >
                    <RotateCcw class="w-3 h-3" />
                  </span>
                  <span
                    v-if="entry.encrypted"
                    class="px-1 py-0.5 rounded bg-primary/15 text-primary dark:text-violet-300 shrink-0 inline-flex items-center"
                    title="Encrypted run"
                    data-testid="run-history-encrypted-badge"
                  >
                    <Lock class="w-3 h-3" />
                  </span>
                </div>
                <component
                  :is="getStatusIcon(entry.status)"
                  class="w-5 h-5 shrink-0"
                  :class="getStatusColor(entry.status)"
                />
              </div>
              <div
                class="text-xs text-muted-foreground mt-1"
                :class="entry.can_delete && 'pr-9'"
              >
                <template v-if="entry.status === 'pending'">
                  {{ entry.workflow_name }} · Pending human review
                </template>
                <template v-else>
                  {{ entry.workflow_name }} · {{ entry.execution_time_ms.toFixed(2) }}ms
                </template>
              </div>
            </button>
            <button
              v-if="entry.can_delete"
              type="button"
              class="absolute bottom-2 right-3 rounded p-1 text-muted-foreground opacity-0 transition-opacity hover:bg-destructive/10 hover:text-destructive focus-visible:opacity-100 group-hover:opacity-100"
              title="Delete this run"
              aria-label="Delete this run"
              :data-testid="`all-execution-history-delete-${entry.id}`"
              @click.stop="deleteEntry(entry.id)"
            >
              <Trash2 class="w-3.5 h-3.5" />
            </button>
          </div>
          <div
            v-if="loadingMore"
            class="flex justify-center py-2"
          >
            <Loader2 class="w-4 h-4 animate-spin text-muted-foreground" />
          </div>
        </div>

        <div
          ref="detailContainerRef"
          class="border-t pt-3 sm:pt-4 flex flex-col"
          :style="capturedMinHeight ? { minHeight: `${capturedMinHeight}px` } : undefined"
        >
          <div
            v-if="detailLoading && selectedId"
            class="text-sm text-muted-foreground text-center py-8 flex-1 flex items-center justify-center"
          >
            Loading details...
          </div>
          <div
            v-else-if="selectedEntry"
            class="space-y-3"
          >
            <div
              v-if="selectedEntry?.recovered"
              class="flex items-center gap-2 px-3 py-2 rounded-md bg-amber-500/10 text-amber-400 text-xs"
            >
              <RotateCcw class="w-3.5 h-3.5 shrink-0" />
              <span v-if="selectedEntry?.status === 'skipped'">
                Skipped after a server restart because auto-recover is off for this workflow.
              </span>
              <span v-else-if="selectedEntry?.status === 'failed'">
                Recovery failed after a server restart.
              </span>
              <span v-else>
                Recovered run, automatically re-run after a server restart.
              </span>
            </div>
            <RunHistoryUnlockNotice
              v-if="selectedEntry.encrypted && !selectedEntry.unlocked"
              :key="selectedEntry.id"
              :entry-id="selectedEntry.id"
              @unlocked="onRunUnlocked"
            />
            <div
              v-else-if="selectedEntry.encrypted"
              class="flex items-center gap-2 px-3 py-2 rounded-md bg-primary/10 text-primary dark:text-violet-300 text-xs"
            >
              <LockOpen class="w-3.5 h-3.5 shrink-0" />
              <span>Unlocked encrypted run. This view was written to the audit log.</span>
            </div>
            <div class="text-sm font-semibold">
              Workflow
            </div>
            <div class="text-sm text-muted-foreground">
              {{ selectedEntry?.workflow_name }}
            </div>
            <template v-if="!runLocked">
              <div class="flex items-center justify-between gap-2">
                <div class="text-sm font-semibold">
                  Inputs
                </div>
                <div class="flex items-center gap-0.5 sm:gap-1 flex-wrap justify-end">
                  <Button
                    v-if="pendingHitlUrl"
                    variant="ghost"
                    size="sm"
                    class="h-6 px-2 gap-1 text-amber-500 hover:text-amber-400"
                    @click="openExternal(pendingHitlUrl)"
                  >
                    <ExternalLink class="w-3 h-3" />
                    <span class="text-xs">HITL Review</span>
                  </Button>
                  <Button
                    v-if="!isChatRun"
                    variant="ghost"
                    size="sm"
                    class="h-6 px-2 gap-1"
                    @click="bringToCanvas"
                  >
                    <ArrowDownToLine class="w-3 h-3" />
                    <span class="text-xs">Bring to Canvas</span>
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    class="h-6 px-2 gap-1"
                    @click="copyToClipboard(selectedEntry?.inputs ?? {}, 'inputs')"
                  >
                    <component
                      :is="copiedField === 'inputs' ? Check : Copy"
                      class="w-3 h-3"
                    />
                    <span class="text-xs">{{ copiedField === 'inputs' ? 'Copied' : 'Copy' }}</span>
                  </Button>
                </div>
              </div>
              <pre class="text-xs bg-muted/30 p-3 rounded-md max-h-32 overflow-auto whitespace-pre-wrap break-all">{{ JSON.stringify(selectedEntry?.inputs ?? {}, null, 2) }}</pre>
              <div class="flex items-center justify-between gap-2">
                <div class="text-sm font-semibold">
                  Outputs
                </div>
                <Button
                  variant="ghost"
                  size="sm"
                  class="h-6 px-2 gap-1"
                  @click="copyToClipboard(selectedEntry?.outputs ?? {}, 'outputs')"
                >
                  <component
                    :is="copiedField === 'outputs' ? Check : Copy"
                    class="w-3 h-3"
                  />
                  <span class="text-xs">{{ copiedField === 'outputs' ? 'Copied' : 'Copy' }}</span>
                </Button>
              </div>
              <pre class="text-xs bg-muted/30 p-3 rounded-md max-h-32 overflow-auto whitespace-pre-wrap break-all">{{ JSON.stringify(selectedEntry?.outputs ?? {}, null, 2) }}</pre>
            </template>

            <div
              v-if="runScreenshots.length > 0 && !runLocked"
              class="space-y-2"
            >
              <div class="text-sm font-semibold">
                Screenshots ({{ runScreenshots.length }})
              </div>
              <div class="flex flex-wrap gap-2">
                <img
                  v-for="(src, idx) in runScreenshots"
                  :key="idx"
                  :src="src"
                  :alt="`Screenshot ${idx + 1}`"
                  class="w-20 h-20 rounded-md border object-cover cursor-pointer hover:ring-2 hover:ring-primary/50 transition-all"
                  @click="openImageLightbox(src, runScreenshots)"
                >
              </div>
            </div>

            <div
              v-if="stepsForDisplay.length > 0 && !runLocked"
              class="space-y-2"
            >
              <div class="flex items-center justify-between gap-2">
                <div class="text-sm font-semibold">
                  Steps
                </div>
                <div class="flex items-center gap-1">
                  <ExecutionHistoryViewToggle
                    v-if="isWorkflowRun"
                    v-model="nodeView"
                  />
                  <template v-if="!showTimeline">
                    <Button
                      variant="ghost"
                      size="sm"
                      class="text-xs h-6 px-2"
                      @click="expandAll"
                    >
                      Expand All
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      class="text-xs h-6 px-2"
                      @click="collapseAll"
                    >
                      Collapse All
                    </Button>
                  </template>
                </div>
              </div>

              <ExecutionHistoryTimeline
                v-if="showTimeline"
                :node-results="selectedEntry?.node_results ?? []"
                :total-time-ms="selectedEntry?.execution_time_ms ?? 0"
                :nodes="selectedWorkflowGraph?.nodes ?? []"
                :edges="selectedWorkflowGraph?.edges ?? []"
                :started-at="selectedEntry?.started_at ?? null"
              />

              <div
                v-else
                class="space-y-1 max-h-64 overflow-auto pr-1"
              >
                <div
                  v-for="node in displaySteps"
                  :key="node.displayKey"
                  :data-node-key="node.displayKey"
                  class="border rounded-md overflow-hidden"
                >
                  <button
                    class="w-full flex items-center gap-2 p-2 text-left hover:bg-muted/30 transition-colors"
                    @click="toggleNode(node.displayKey)"
                  >
                    <component
                      :is="isNodeExpanded(node.displayKey) ? ChevronDown : ChevronRight"
                      class="w-4 h-4 text-muted-foreground shrink-0"
                    />
                    <component
                      :is="getStatusIcon(node.status)"
                      class="w-4 h-4 shrink-0"
                      :class="getStatusColor(node.status)"
                    />
                    <span class="text-sm font-medium truncate flex-1">
                      {{ node.node_label }}
                    </span>
                    <span
                      v-if="node.isRetryAttempt && node.retryAttempt && node.retryMaxAttempts"
                      class="text-[10px] font-medium px-1.5 py-0.5 rounded bg-amber-500/10 text-amber-600 shrink-0"
                    >
                      attempt {{ node.retryAttempt }}/{{ node.retryMaxAttempts }} failed
                    </span>
                    <span class="text-xs text-muted-foreground shrink-0">
                      {{ node.node_type }}
                    </span>
                    <span class="text-xs text-muted-foreground shrink-0">
                      {{ node.execution_time_ms.toFixed(2) }}ms
                    </span>
                  </button>

                  <div
                    v-if="isNodeExpanded(node.displayKey)"
                    class="border-t bg-muted/10 p-3 space-y-2"
                  >
                    <div
                      v-if="node.error"
                      class="space-y-1"
                    >
                      <div class="text-xs font-medium text-red-500">
                        Error
                      </div>
                      <div
                        v-if="Array.isArray((node.output as Record<string, unknown>)?.guardrail_violated_categories) && ((node.output as Record<string, unknown>).guardrail_violated_categories as string[]).length > 0"
                        class="text-xs font-medium mb-1"
                      >
                        Blocked by: {{ ((node.output as Record<string, unknown>).guardrail_violated_categories as string[]).join(", ") }}
                      </div>
                      <pre
                        class="text-xs bg-red-500/10 text-red-400 p-2 rounded-md whitespace-pre-wrap break-all"
                      >{{ node.error }}</pre>
                    </div>

                    <!-- Chat run steps: request + response summary -->
                    <template v-if="isChatStepOutput(node.output)">
                      <div
                        v-if="Object.keys(getStepRequest(node.output)).length > 0"
                        class="space-y-1"
                      >
                        <div class="text-xs font-medium text-muted-foreground">
                          Request
                        </div>
                        <pre
                          class="text-xs bg-muted/30 p-2 rounded-md max-h-24 overflow-auto whitespace-pre-wrap break-all"
                        >{{ formatOutput(getStepRequest(node.output)) }}</pre>
                      </div>
                      <div class="space-y-1">
                        <div class="text-xs font-medium text-muted-foreground">
                          Response
                        </div>
                        <pre
                          class="text-xs bg-muted/30 p-2 rounded-md max-h-40 overflow-auto whitespace-pre-wrap break-all"
                        >{{ getStepResponseSummary(node.output) }}</pre>
                      </div>
                    </template>
                    <!-- Workflow node output (raw) -->
                    <div
                      v-else
                      class="space-y-2"
                    >
                      <div
                        v-if="getSkillsUsed(node.output)?.length"
                        class="space-y-1"
                      >
                        <div class="text-xs font-medium text-muted-foreground">
                          Skills Used
                        </div>
                        <div class="flex flex-wrap gap-1">
                          <span
                            v-for="(s, i) in getSkillsUsed(node.output)"
                            :key="i"
                            class="text-[10px] px-1.5 py-0.5 rounded bg-violet-500/15 text-violet-700 dark:text-violet-300"
                          >
                            {{ s }}
                          </span>
                        </div>
                      </div>
                      <div
                        v-if="getToolCalls(node.output)?.length"
                        class="space-y-1"
                      >
                        <div class="text-xs font-medium text-muted-foreground">
                          Tool Calls
                        </div>
                        <div class="space-y-1.5">
                          <div
                            v-for="(tc, i) in getToolCalls(node.output)!"
                            :key="i"
                            class="rounded border border-border/50 bg-muted/20 p-2 text-xs"
                          >
                            <div class="min-w-0 font-medium text-primary break-all">
                              {{ tc.name }}({{ JSON.stringify(tc.arguments) }})
                            </div>
                            <div class="mt-1 min-w-0 text-muted-foreground break-all whitespace-pre-wrap max-h-40 overflow-auto">
                              → {{ typeof tc.result === 'object' ? JSON.stringify(tc.result, null, 2) : tc.result }}
                            </div>
                          </div>
                        </div>
                      </div>
                      <div
                        v-if="getHitlHistory(node.output).length"
                        class="rounded border border-emerald-500/20 bg-emerald-500/5 p-3 text-xs"
                      >
                        <div class="font-medium text-emerald-600 dark:text-emerald-300">
                          Human review history
                        </div>
                        <div class="mt-2 space-y-2">
                          <div
                            v-for="(entry, entryIndex) in getHitlHistory(node.output)"
                            :key="entry.requestId || `${node.node_id}-hitl-${entryIndex}`"
                            class="rounded border border-emerald-500/20 bg-background/60 p-2"
                          >
                            <div class="font-medium text-emerald-600 dark:text-emerald-300">
                              {{ getHitlDecisionLabel(entry.decision) }}
                            </div>
                            <div
                              v-if="entry.summary"
                              class="mt-1 whitespace-pre-wrap text-muted-foreground"
                            >
                              {{ entry.summary }}
                            </div>
                            <div
                              v-if="getHitlDecisionText(entry)"
                              class="mt-1 whitespace-pre-wrap text-muted-foreground"
                            >
                              {{ getHitlDecisionText(entry) }}
                            </div>
                          </div>
                        </div>
                      </div>
                      <div class="space-y-1">
                        <div class="flex items-center justify-between gap-2">
                          <div class="text-xs font-medium text-muted-foreground">
                            Output
                          </div>
                          <div
                            v-if="getHitlReviewUrl(node.output)"
                            class="flex gap-1"
                          >
                            <Button
                              v-if="getHitlShareMarkdown(node.output)"
                              variant="ghost"
                              size="sm"
                              class="h-6 px-2 gap-1"
                              @click="copyToClipboard(getHitlShareMarkdown(node.output), `share-${node.node_id}`)"
                            >
                              <Copy class="w-3 h-3" />
                              <span class="text-xs">Copy Share Text</span>
                            </Button>
                            <Button
                              variant="ghost"
                              size="sm"
                              class="h-6 px-2 gap-1"
                              @click="copyToClipboard(getHitlReviewUrl(node.output), `review-${node.node_id}`)"
                            >
                              <Copy class="w-3 h-3" />
                              <span class="text-xs">Copy Review Link</span>
                            </Button>
                            <Button
                              variant="ghost"
                              size="sm"
                              class="h-6 px-2 gap-1"
                              @click="openExternal(getHitlReviewUrl(node.output)!)"
                            >
                              <ExternalLink class="w-3 h-3" />
                              <span class="text-xs">Open</span>
                            </Button>
                          </div>
                        </div>
                        <pre
                          class="text-xs bg-muted/30 p-2 rounded-md max-h-40 overflow-auto whitespace-pre-wrap break-all"
                        >{{ formatOutput(node.output) }}</pre>
                        <div
                          v-if="getOutputImageSrcs(node.output).length > 0"
                          class="mt-2 flex flex-wrap gap-1.5"
                        >
                          <img
                            v-for="(src, idx) in getOutputImageSrcs(node.output)"
                            :key="idx"
                            :src="src"
                            :alt="`Screenshot ${idx + 1}`"
                            class="w-16 h-16 rounded border object-cover cursor-pointer hover:ring-2 hover:ring-primary/50 transition-all"
                            @click="openImageLightbox(src, runScreenshots)"
                          >
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <ImageLightbox
      :src="imageLightboxSrc"
      :srcs="imageLightboxSrcs"
      alt="Execution screenshot"
      @update:src="imageLightboxSrc = $event"
      @close="closeImageLightbox"
    />
  </Dialog>
</template>
