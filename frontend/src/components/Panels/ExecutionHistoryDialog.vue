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
  RefreshCw,
  Radio,
  Search,
  X,
} from "lucide-vue-next";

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
import {
  buildDisplayNodeResults,
  formatExecutionLogToolCallTitle,
  type DisplayNodeResult,
} from "@/lib/executionLog";
import { isOpenInNewTab } from "@/lib/paletteNavigate";
import { cn } from "@/lib/utils";
import { type UnlockedRunCandidate, withUnlockedMatches } from "@/lib/unlockedRunSearch";
import { followedSignals, localFollowSignals } from "@/features/collab/followSignals";
import { workflowApi } from "@/services/api";
import { useAuthStore } from "@/stores/auth";
import { useWorkflowStore } from "@/stores/workflow";
import type {
  ActiveExecutionItem,
  AllExecutionHistoryEntry,
  ExecutionHistoryEntry,
  NodeResult,
} from "@/types/workflow";

interface Props {
  open: boolean;
}

const props = defineProps<Props>();
const emit = defineEmits<{
  (e: "close"): void;
}>();

const authStore = useAuthStore();
const workflowStore = useWorkflowStore();

const isOwner = computed(() => {
  const ownerId = workflowStore.currentWorkflow?.owner_id;
  const userId = authStore.user?.id;
  return Boolean(ownerId && userId && ownerId === userId);
});
const router = useRouter();
const selectedId = ref<string | null>(null);
const expandedNodes = ref<Set<string>>(new Set());
const activeExecutions = ref<ActiveExecutionItem[]>([]);
const isCancellingId = ref<string | null>(null);
const selectedTriggerSource = ref<string | undefined>(undefined);
const selectedInstanceId = ref<string | undefined>(undefined);
const selectedStatus = ref<string | undefined>(undefined);
const searchActive = ref(false);
const searchQuery = ref("");
const searchInputRef = ref<HTMLInputElement | null>(null);
const listRef = ref<HTMLDivElement | null>(null);
/** Node section of the run detail: the log list or the span timeline. Kept while the dialog is open. */
const nodeView = ref<"logs" | "timeline">("logs");
let searchDebounceTimer: ReturnType<typeof setTimeout> | null = null;
const SEARCH_DEBOUNCE_MS = 500;

const HISTORY_AUTO_REFRESH_PRESETS = [
  { value: "off", label: "Off" },
  { value: "1", label: "1s" },
  { value: "5", label: "5s" },
  { value: "custom", label: "Custom" },
] as const;

const executionHistoryList = computed(
  () => workflowStore.executionHistoryList,
);
const executionHistoryTotal = computed(
  () => workflowStore.executionHistoryTotal,
);
const isHistoryLoading = computed(() => workflowStore.isHistoryLoading);
const isHistoryLoadingMore = computed(() => workflowStore.isHistoryLoadingMore);
const isHistoryDetailLoading = computed(
  () => workflowStore.isHistoryDetailLoading,
);
const selectedEntry = computed<ExecutionHistoryEntry | null>(() => {
  if (!selectedId.value) return null;
  return workflowStore.executionHistoryDetails.get(selectedId.value) ?? null;
});

const nodeResults = computed<NodeResult[]>(() => {
  if (!selectedEntry.value?.result?.node_results) return [];
  return selectedEntry.value.result.node_results.filter(
    (node) => node.status !== "skipped" && node.node_type !== "sticky"
  );
});

const displayNodeResults = computed<DisplayNodeResult[]>(() =>
  buildDisplayNodeResults(nodeResults.value),
);

const runScreenshots = computed<string[]>(() => collectRunImageSrcs(nodeResults.value));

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

const triggerSourceOptions = computed<Array<{ value: string | undefined; label: string }>>(() => {
  const sourceSet = new Set<string>();

  for (const entry of executionHistoryList.value) {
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

/** Options are derived from the loaded entries, so an instance that has left the
 * cluster still appears while its runs are on screen. The value is the id and
 * the label is the name: names are snapshots and two instances can share one. */
const instanceOptions = computed<Array<{ value: string | undefined; label: string }>>(() => {
  const names = new Map<string, string>();

  for (const entry of executionHistoryList.value) {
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

const unlockedCandidates = computed<UnlockedRunCandidate[]>(() =>
  [...workflowStore.executionHistoryDetails.values()]
    .filter((entry) => entry.unlocked)
    .map((entry) => ({
      item: {
        id: entry.id,
        workflow_id: entry.result?.workflow_id ?? workflowStore.currentWorkflow?.id ?? null,
        workflow_name: workflowStore.currentWorkflow?.name ?? "Workflow",
        run_type: "workflow" as const,
        started_at: entry.started_at,
        status: entry.status,
        execution_time_ms: entry.result?.execution_time_ms ?? 0,
        trigger_source: entry.trigger_source,
        recovered: entry.recovered,
        encrypted: true,
        executed_by_instance_id: entry.executed_by_instance_id,
        executed_by_instance_name: entry.executed_by_instance_name,
      },
      data: [entry.inputs, entry.result?.outputs, entry.result?.node_results],
    })),
);

/** The server cannot search encrypted content; runs unlocked here are matched in the browser. */
const filteredExecutionHistoryList = computed(() =>
  withUnlockedMatches(executionHistoryList.value, searchQuery.value, unlockedCandidates.value, {
    status: selectedStatus.value,
    triggerSource: selectedTriggerSource.value,
    instanceId: selectedInstanceId.value,
  }),
);
const displayedHistoryTotal = computed(
  () =>
    executionHistoryTotal.value +
    filteredExecutionHistoryList.value.length -
    executionHistoryList.value.length,
);
const hasActiveFilters = computed<boolean>(
  () =>
    Boolean(searchQuery.value.trim()) ||
    Boolean(selectedTriggerSource.value) ||
    Boolean(selectedInstanceId.value) ||
    Boolean(selectedStatus.value),
);

function isTypingTarget(target: EventTarget | null): boolean {
  if (!target) return false;
  const element = target as HTMLElement;
  return (
    element.tagName === "INPUT" ||
    element.tagName === "TEXTAREA" ||
    element.tagName === "SELECT" ||
    element.isContentEditable ||
    element.closest("input, textarea, select, [contenteditable]") !== null
  );
}

function getSearchValue(): string | undefined {
  const query = searchQuery.value.trim();
  return query.length > 0 ? query : undefined;
}

async function loadHistory(keepDetails = false): Promise<void> {
  activeExecutions.value = [];
  const currentId = workflowStore.currentWorkflow?.id ?? null;
  const [, allActive] = await Promise.allSettled([
    workflowStore.fetchExecutionHistory(selectedTriggerSource.value, {
      keepDetails,
      search: getSearchValue(),
      instanceId: selectedInstanceId.value,
      status: selectedStatus.value,
    }),
    workflowApi.getActiveExecutions(),
  ]);
  if (allActive.status === "fulfilled") {
    activeExecutions.value = currentId
      ? allActive.value.filter((entry) => entry.workflow_id === currentId)
      : [];
  }
}

async function resetSelectionToFirstEntry(): Promise<void> {
  const firstId = executionHistoryList.value[0]?.id ?? null;
  selectedId.value = firstId;
  expandedNodes.value = new Set();
  if (firstId) {
    await workflowStore.fetchExecutionHistoryEntry(firstId);
  }
}

async function reloadHistoryWithFilters(): Promise<void> {
  await loadHistory();
  await resetSelectionToFirstEntry();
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
    void reloadHistoryWithFilters();
  }, SEARCH_DEBOUNCE_MS);
}

function handleKeyDown(event: KeyboardEvent): void {
  if (!props.open || isTypingTarget(event.target)) return;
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
      searchActive.value = false;
      searchQuery.value = "";
      await loadHistory();
      await resetSelectionToFirstEntry();
    } else {
      document.removeEventListener("keydown", handleKeyDown);
      selectedTriggerSource.value = undefined;
      selectedInstanceId.value = undefined;
      selectedStatus.value = undefined;
      searchActive.value = false;
      searchQuery.value = "";
      nodeView.value = "logs";
      cancelScheduledSearchReload();
      delete document.body.dataset.heymOverlayEscapeTrap;
    }
  }
);

watch(selectedTriggerSource, async () => {
  if (!props.open) return;
  cancelScheduledSearchReload();
  await reloadHistoryWithFilters();
});

watch(selectedInstanceId, async () => {
  if (!props.open) return;
  cancelScheduledSearchReload();
  await reloadHistoryWithFilters();
});

watch(selectedStatus, async () => {
  if (!props.open) return;
  cancelScheduledSearchReload();
  await reloadHistoryWithFilters();
});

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

onUnmounted(() => {
  document.removeEventListener("keydown", handleKeyDown);
  cancelScheduledSearchReload();
  delete document.body.dataset.heymOverlayEscapeTrap;
});

function formatTime(value: string): string {
  return new Date(value).toLocaleString();
}

/** An encrypted run the user has not unlocked: its data sections stay hidden. */
const runLocked = computed(
  () => Boolean(selectedEntry.value?.encrypted && !selectedEntry.value.unlocked),
);

function onRunUnlocked(entry: AllExecutionHistoryEntry): void {
  workflowStore.applyUnlockedHistoryEntry(entry);
}

async function selectEntry(entryId: string): Promise<void> {
  selectedId.value = entryId;
  expandedNodes.value = new Set();
  await workflowStore.fetchExecutionHistoryEntry(entryId);
}

/**
 * Row click: Ctrl/Cmd+click opens this run's deep link in a new tab and leaves
 * the dialog alone; a plain click still selects the run.
 *
 * `window.open` stays synchronous so the browser counts it as a user gesture;
 * awaiting `selectEntry` first would get it popup-blocked.
 */
function handleEntryClick(event: MouseEvent, entryId: string): void {
  const workflowId = workflowStore.currentWorkflow?.id;
  if (workflowId && event.detail === 1 && isOpenInNewTab(event)) {
    const href = router.resolve({
      name: "editor",
      params: { id: workflowId, executionId: entryId },
    }).href;
    window.open(href, "_blank", "noopener");
    return;
  }
  void selectEntry(entryId);
}

/**
 * Ctrl/Cmd+double-click is still a modified gesture. The first click already
 * opened a tab, so do not bring the run onto this tab's canvas as well.
 */
function handleEntryDoubleClick(event: MouseEvent, entryId: string): void {
  if (isOpenInNewTab(event)) return;
  void openEntryOnCanvas(entryId);
}

watch(selectedId, (id): void => {
  if (props.open) localFollowSignals.historyExecutionId = id;
});

watch(
  () => props.open,
  (open): void => {
    if (!open) localFollowSignals.historyExecutionId = null;
  },
);

watch(
  () => followedSignals.value?.historyExecutionId ?? null,
  (id): void => {
    if (!props.open || !id || id === selectedId.value) return;
    void selectEntry(id);
  },
  { immediate: true },
);

async function cancelActiveExecution(item: ActiveExecutionItem): Promise<void> {
  isCancellingId.value = item.execution_id;
  try {
    await workflowApi.cancelExecution(item.workflow_id, item.execution_id);
  } catch {
    // 404 = already finished, treat as success
  } finally {
    isCancellingId.value = null;
    // Only abort the live SSE stream when the canvas is on this very execution; a
    // second run of the same workflow must survive.
    await workflowStore.stopExecutionIfCurrent(item.execution_id);
    await refreshHistory();
  }
}

function openActiveExecution(item: ActiveExecutionItem): void {
  void router.push({
    name: "editor",
    params: { id: item.workflow_id, executionId: item.execution_id },
  });
  emit("close");
}

async function refreshHistory(): Promise<void> {
  cancelScheduledSearchReload();
  const previousSelectedId = selectedId.value;
  await loadHistory(true);
  const newList = executionHistoryList.value;
  const stillExists =
    previousSelectedId !== null && newList.some((e) => e.id === previousSelectedId);
  if (!stillExists) {
    const firstId = newList[0]?.id ?? null;
    selectedId.value = firstId;
    expandedNodes.value = new Set();
    if (firstId && !workflowStore.executionHistoryDetails.has(firstId)) {
      await workflowStore.fetchExecutionHistoryEntry(firstId);
    }
  } else if (!workflowStore.executionHistoryDetails.has(previousSelectedId!)) {
    await workflowStore.fetchExecutionHistoryEntry(previousSelectedId!);
  }
}

async function clearHistory(): Promise<void> {
  try {
    await workflowStore.clearExecutionHistory();
    selectedId.value = null;
    selectedTriggerSource.value = undefined;
    selectedInstanceId.value = undefined;
    selectedStatus.value = undefined;
    searchActive.value = false;
    searchQuery.value = "";
    cancelScheduledSearchReload();
  } catch {
    // Error is handled/toasted by store
  }
}

async function deleteEntry(entryId: string): Promise<void> {
  if (!confirm("Delete this run? This cannot be undone.")) return;
  const visibleIds = filteredExecutionHistoryList.value.map((item) => item.id);
  const index = visibleIds.indexOf(entryId);
  const neighborId = visibleIds[index + 1] ?? visibleIds[index - 1] ?? null;
  try {
    await workflowStore.deleteExecutionHistoryEntry(entryId);
  } catch {
    return;
  }
  if (selectedId.value !== entryId) return;
  selectedId.value = neighborId;
  expandedNodes.value = new Set();
  if (neighborId) {
    await workflowStore.fetchExecutionHistoryEntry(neighborId);
  }
}

function toggleSearch(): void {
  searchActive.value = !searchActive.value;
  if (searchActive.value) {
    nextTick(() => searchInputRef.value?.focus());
  } else {
    const hadPendingSearchReload = cancelScheduledSearchReload();
    if (!searchQuery.value && !hadPendingSearchReload) return;

    searchQuery.value = "";
    void reloadHistoryWithFilters();
  }
}

function onSearchInput(event: Event): void {
  searchQuery.value = (event.target as HTMLInputElement).value;
  scheduleSearchReload();
}

function clearSearch(): void {
  searchQuery.value = "";
  cancelScheduledSearchReload();
  void reloadHistoryWithFilters();
  searchInputRef.value?.focus();
}

function onListScroll(event: Event): void {
  const el = event.currentTarget as HTMLElement;
  if (isHistoryLoadingMore.value || isHistoryLoading.value) return;
  if (executionHistoryList.value.length >= executionHistoryTotal.value) return;
  if (el.scrollTop + el.clientHeight >= el.scrollHeight - 60) {
    void workflowStore.fetchMoreExecutionHistory(selectedTriggerSource.value, {
      search: getSearchValue(),
      instanceId: selectedInstanceId.value,
      status: selectedStatus.value,
    });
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
  void reloadHistoryWithFilters();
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
  source?: string;
  mcp_server?: string;
  workflow_name?: string;
}

function formatToolCallTitle(tc: ToolCallEntry): string {
  return formatExecutionLogToolCallTitle(tc);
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

function getHitlReviewUrl(output: unknown): string | null {
  const o = output as Record<string, unknown> | undefined;
  const reviewUrl = o?.reviewUrl;
  return typeof reviewUrl === "string" ? reviewUrl : null;
}

function getHitlShareMarkdown(output: unknown): string | null {
  const o = output as Record<string, unknown> | undefined;
  const shareMarkdown = o?.shareMarkdown;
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
  for (const node of displayNodeResults.value) {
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

/** Double-click shortcut: select the run, then load it onto the canvas. */
async function openEntryOnCanvas(entryId: string): Promise<void> {
  await selectEntry(entryId);
  bringToCanvas();
}

function bringToCanvas(): void {
  // A locked encrypted run has no data to bring; it stays selected with its Unlock notice.
  if (runLocked.value) return;
  if (!selectedEntry.value || !workflowStore.currentWorkflow?.id) return;
  const nodeResultsFromHistory = selectedEntry.value.result?.node_results || [];
  const executionResultFromHistory = selectedEntry.value.result || undefined;
  workflowStore.loadHistoryInputs(selectedEntry.value.inputs, nodeResultsFromHistory, executionResultFromHistory);
  void router.push({
    name: "editor",
    params: {
      id: workflowStore.currentWorkflow.id,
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
    :close-on-escape="!searchActive || !searchQuery"
    @close="emit('close')"
    @escape="handleDialogEscape"
  >
    <template #header-actions>
      <ExecutionHistoryAskAiButton
        :workflow-id="workflowStore.currentWorkflow?.id"
        :workflow-name="workflowStore.currentWorkflow?.name ?? ''"
        :execution-id="selectedId"
        @navigate="emit('close')"
      />
    </template>

    <!-- Top bar: count, filter, actions -->
    <div class="flex flex-wrap items-center justify-between gap-x-2 gap-y-3 sm:grid sm:grid-cols-[auto_minmax(0,1fr)_auto] sm:gap-3 mb-3 sm:mb-4 shrink-0">
      <p class="order-1 self-center flex shrink-0 items-center gap-2 text-base leading-none text-muted-foreground">
        <template v-if="isHistoryLoading">
          <Loader2 class="w-3 h-3 animate-spin" />
          Loading...
        </template>
        <template v-else>
          {{ displayedHistoryTotal }} run(s)
        </template>
      </p>
      <div class="order-2 ml-auto flex items-center gap-0.5 sm:order-3 sm:col-start-3 sm:gap-1 shrink-0 flex-wrap justify-end">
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
          :disabled="isHistoryLoading"
          @click="refreshHistory"
        >
          <RefreshCw
            class="w-4 h-4"
            :class="{ 'animate-spin': isHistoryLoading }"
          />
        </Button>
        <Button
          v-if="executionHistoryTotal > 0 || hasActiveFilters"
          variant="ghost"
          size="sm"
          :class="searchActive ? 'bg-primary/10 text-primary' : ''"
          @click="toggleSearch"
        >
          <Search class="w-4 h-4" />
        </Button>
        <Button
          v-if="isOwner"
          variant="ghost"
          size="sm"
          class="gap-2"
          :disabled="executionHistoryTotal === 0 && !hasActiveFilters"
          @click="clearHistory"
        >
          <Trash2 class="w-4 h-4" />
          <span class="hidden lg:inline">Clear history</span>
        </Button>
      </div>
      <div class="order-3 w-full grid grid-cols-1 gap-2 min-[400px]:grid-cols-2 min-[400px]:max-sm:[&>*:last-child:nth-child(odd)]:col-span-2 sm:order-2 sm:col-span-1 sm:col-start-2 sm:row-start-1 sm:grid-cols-3 sm:min-w-0">
        <SearchableSelect
          v-if="executionHistoryTotal > 0 || hasActiveFilters"
          v-model="selectedStatus"
          :options="[...HISTORY_STATUS_OPTIONS]"
          placeholder=""
          search-placeholder="Search statuses..."
          class="min-w-0 w-full"
          hide-trigger-icon
          data-testid="execution-history-status-filter"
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
      class="flex flex-col gap-2 sm:gap-3 mb-3 sm:mb-4 sm:flex-row sm:items-center"
    >
      <div class="relative flex-1">
        <Search class="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground pointer-events-none" />
        <input
          ref="searchInputRef"
          :value="searchQuery"
          type="text"
          placeholder="Search by status, tag, inputs, outputs..."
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

    <!-- Empty state -->
    <div
      v-if="executionHistoryTotal === 0 && activeExecutions.length === 0 && !hasActiveFilters"
      class="text-sm text-muted-foreground text-center py-16"
    >
      No executions yet.
    </div>

    <!-- Two-column layout -->
    <div
      v-else
      class="flex flex-col sm:flex-row gap-3 sm:gap-4 min-h-0 h-[75vh] sm:h-[60vh]"
    >
      <!-- LEFT: run list -->
      <div class="w-full sm:w-52 md:w-64 lg:w-72 shrink-0 flex flex-col overflow-hidden border-b sm:border-b-0 sm:border-r border-border/40 pb-3 sm:pb-0 sm:pr-3 max-h-[30vh] sm:max-h-none">
        <!-- Active executions -->
        <div
          v-if="activeExecutions.length > 0"
          class="space-y-1 mb-2 shrink-0"
        >
          <div
            v-for="active in activeExecutions"
            :key="active.execution_id"
            class="p-2 rounded-md border border-blue-500/30 bg-blue-500/10"
          >
            <div class="flex items-center gap-1.5">
              <ActiveExecutionStatusLabel :item="active" />
              <Button
                v-if="activeExecutionStatus(active).canOpenLive"
                variant="outline"
                size="sm"
                class="ml-auto !h-7 !min-h-7 !rounded-md !px-2 text-[10px]"
                :data-testid="`open-live-execution-${active.execution_id}`"
                @click="openActiveExecution(active)"
              >
                <Radio class="mr-0.5 h-3 w-3" />
                Open live
              </Button>
            </div>
            <div class="mt-1 flex min-w-0 items-center justify-between gap-2">
              <div
                class="min-w-0 truncate text-[10px] text-muted-foreground"
                :title="formatTime(active.started_at)"
              >
                {{ formatTime(active.started_at) }}
              </div>
              <Button
                variant="destructive"
                size="sm"
                class="!h-7 !min-h-7 !rounded-md !px-2 text-[10px]"
                :disabled="isCancellingId === active.execution_id"
                @click="cancelActiveExecution(active)"
              >
                <Loader2
                  v-if="isCancellingId === active.execution_id"
                  class="w-3 h-3 animate-spin mr-0.5"
                />
                Cancel
              </Button>
            </div>
          </div>
          <div
            v-if="executionHistoryTotal > 0"
            class="border-t border-border/40 my-1"
          />
        </div>

        <!-- No filter matches -->
        <div
          v-if="filteredExecutionHistoryList.length === 0 && hasActiveFilters"
          class="text-xs text-muted-foreground text-center py-6"
        >
          No runs match the current filters.
        </div>

        <!-- Run list -->
        <div
          v-else
          ref="listRef"
          class="overflow-y-auto flex-1 space-y-1 pr-1"
          @scroll.passive="onListScroll"
        >
          <div
            v-for="entry in filteredExecutionHistoryList"
            :key="entry.id"
            class="group relative"
          >
            <button
              class="w-full text-left p-2.5 rounded-md border bg-muted/20 hover:bg-muted/40 transition-colors"
              :class="cn(selectedEntry?.id === entry.id && 'border-primary/60 bg-primary/10')"
              title="Double-click to bring this run to the canvas, Ctrl/Cmd+click to open it in a new tab"
              :data-testid="`execution-history-entry-${entry.id}`"
              @click="handleEntryClick($event, entry.id)"
              @dblclick="handleEntryDoubleClick($event, entry.id)"
            >
              <div
                class="flex items-center gap-1.5 min-w-0"
                :class="entry.can_delete && 'pr-6'"
              >
                <component
                  :is="getStatusIcon(entry.status)"
                  class="w-3.5 h-3.5 shrink-0"
                  :class="getStatusColor(entry.status)"
                />
                <span class="text-xs font-medium truncate flex-1">{{ formatTime(entry.started_at) }}</span>
              </div>
              <div class="flex flex-wrap items-center gap-x-1.5 gap-y-1 mt-0.5 pl-5">
                <span class="text-[10px] text-muted-foreground">
                  <template v-if="entry.status === 'pending'">Pending review</template>
                  <template v-else>{{ entry.execution_time_ms.toFixed(2) }}ms</template>
                </span>
                <span
                  v-if="getHistoryStatusBadgeClass(entry.status)"
                  class="px-1 py-0 text-[9px] font-semibold rounded uppercase"
                  :class="getHistoryStatusBadgeClass(entry.status)"
                >
                  {{ entry.status }}
                </span>
                <span
                  v-if="entry.trigger_source"
                  class="px-1 py-0 text-[9px] font-semibold rounded uppercase"
                  :class="getHistoryTriggerSourceBadgeClass(entry.trigger_source)"
                >
                  {{ entry.trigger_source }}
                </span>
                <ExecutionHistoryStarterBadge
                  :user-id="entry.executed_by_user_id"
                  :name="entry.executed_by_user_name"
                />
                <span
                  v-if="entry.executed_by_instance_name"
                  :title="entry.executed_by_instance_id ?? ''"
                  class="max-w-full truncate px-1 py-0 text-[9px] font-semibold rounded bg-sky-500/20 text-sky-400"
                >
                  {{ entry.executed_by_instance_name }}
                </span>
                <span
                  v-if="entry.recovered"
                  class="px-1 py-0.5 rounded bg-amber-500/20 text-amber-400 inline-flex items-center"
                  title="This run was automatically re-run after a server restart"
                >
                  <RotateCcw class="w-2.5 h-2.5" />
                </span>
                <span
                  v-if="entry.encrypted"
                  class="px-1 py-0.5 rounded bg-primary/15 text-primary dark:text-violet-300 inline-flex items-center"
                  title="Encrypted run"
                  data-testid="run-history-encrypted-badge"
                >
                  <Lock class="w-2.5 h-2.5" />
                </span>
              </div>
            </button>
            <button
              v-if="entry.can_delete"
              type="button"
              class="absolute right-1.5 top-1.5 rounded p-1 text-muted-foreground opacity-0 transition-opacity hover:bg-destructive/10 hover:text-destructive focus-visible:opacity-100 group-hover:opacity-100"
              title="Delete this run"
              aria-label="Delete this run"
              :data-testid="`execution-history-delete-${entry.id}`"
              @click.stop="deleteEntry(entry.id)"
            >
              <Trash2 class="w-3.5 h-3.5" />
            </button>
          </div>
          <div
            v-if="isHistoryLoadingMore"
            class="flex justify-center py-2"
          >
            <Loader2 class="w-4 h-4 animate-spin text-muted-foreground" />
          </div>
        </div>
      </div>

      <!-- RIGHT: execution detail -->
      <div class="flex-1 min-w-0 overflow-y-auto sm:min-h-0">
        <div
          v-if="isHistoryDetailLoading && !selectedEntry"
          class="flex items-center justify-center h-full text-sm text-muted-foreground gap-2"
        >
          <Loader2 class="w-4 h-4 animate-spin" />
          Loading details...
        </div>
        <div
          v-else-if="!selectedEntry"
          class="flex items-center justify-center h-full text-sm text-muted-foreground"
        >
          Select an execution to view details.
        </div>
        <div
          v-else
          class="space-y-2 sm:space-y-3 pr-1"
          :class="{ 'opacity-50 pointer-events-none': isHistoryDetailLoading }"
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
          <template v-if="!runLocked">
            <!-- Inputs -->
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
            <pre class="text-xs bg-muted/30 p-3 rounded-md max-h-40 overflow-auto whitespace-pre-wrap break-all">{{ JSON.stringify(selectedEntry?.inputs ?? {}, null, 2) }}</pre>

            <!-- Outputs -->
            <div class="flex items-center justify-between gap-2">
              <div class="text-sm font-semibold">
                Outputs
              </div>
              <Button
                variant="ghost"
                size="sm"
                class="h-6 px-2 gap-1"
                @click="copyToClipboard(selectedEntry?.result?.outputs ?? {}, 'outputs')"
              >
                <component
                  :is="copiedField === 'outputs' ? Check : Copy"
                  class="w-3 h-3"
                />
                <span class="text-xs">{{ copiedField === 'outputs' ? 'Copied' : 'Copy' }}</span>
              </Button>
            </div>
            <pre class="text-xs bg-muted/30 p-3 rounded-md max-h-40 overflow-auto whitespace-pre-wrap break-all">{{ JSON.stringify(selectedEntry?.result?.outputs ?? {}, null, 2) }}</pre>
          </template>

          <!-- Screenshots -->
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

          <!-- Steps -->
          <div
            v-if="nodeResults.length > 0 && !runLocked"
            class="space-y-2"
          >
            <div class="flex items-center justify-between gap-2">
              <div class="text-sm font-semibold">
                Steps
              </div>
              <div class="flex items-center gap-1">
                <ExecutionHistoryViewToggle v-model="nodeView" />
                <template v-if="nodeView === 'logs'">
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
              v-if="nodeView === 'timeline'"
              :node-results="selectedEntry?.result?.node_results ?? []"
              :total-time-ms="selectedEntry?.result?.execution_time_ms ?? 0"
              :nodes="workflowStore.nodes"
              :edges="workflowStore.edges"
              :started-at="selectedEntry?.started_at ?? null"
            />

            <div
              v-else
              class="space-y-1"
            >
              <div
                v-for="node in displayNodeResults"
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
                    <pre class="text-xs bg-red-500/10 text-red-400 p-2 rounded-md whitespace-pre-wrap break-all">{{ node.error }}</pre>
                  </div>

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
                        <div class="flex items-center gap-2 flex-wrap">
                          <span class="min-w-0 max-w-full break-all font-medium text-primary">
                            {{ formatToolCallTitle(tc) }}
                          </span>
                          <span
                            v-if="tc.source === 'mcp'"
                            class="text-[10px] px-1.5 py-0.5 rounded bg-violet-500/15 text-violet-700 dark:text-violet-300"
                          >
                            MCP{{ tc.mcp_server ? `: ${tc.mcp_server}` : '' }}
                          </span>
                          <span
                            v-else-if="tc.source === 'skill'"
                            class="text-[10px] px-1.5 py-0.5 rounded bg-violet-500/15 text-violet-700 dark:text-violet-300"
                          >
                            Skill
                          </span>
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
                    <pre class="text-xs bg-muted/30 p-2 rounded-md max-h-40 overflow-auto whitespace-pre-wrap break-all">{{ formatOutput(node.output) }}</pre>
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

    <ImageLightbox
      :src="imageLightboxSrc"
      :srcs="imageLightboxSrcs"
      alt="Execution screenshot"
      @update:src="imageLightboxSrc = $event"
      @close="closeImageLightbox"
    />
  </Dialog>
</template>
