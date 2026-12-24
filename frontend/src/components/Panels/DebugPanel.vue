<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from "vue";
import { useMediaQuery } from "@vueuse/core";
import { useVueFlow } from "@vue-flow/core";
import axios from "axios";
import DOMPurify from "dompurify";
import { jsonrepair } from "jsonrepair";
import { marked } from "marked";
import { AlertCircle, Bot, CheckCircle2, ChevronDown, ChevronUp, ChevronsUp, Clock, Copy, Download, ExternalLink, GripHorizontal, LayoutGrid, Loader2, LocateFixed, Maximize2, Mic, MicOff, Minimize2, Paperclip, Pencil, RefreshCcw, RotateCcw, Send, Sparkles, Square, Terminal, Timer, Trash2, Upload, X } from "lucide-vue-next";

import type { FileAttachmentPayload } from "@/types/chat";
import type { CredentialListItem, LLMModel } from "@/types/credential";
import type { DataTable, DataTableListItem } from "@/types/dataTable";
import type {
  AgentProgressEntry,
  AgentSkill,
  AgentSkillFile,
  NodeResult,
  PlaywrightStep,
  WorkflowEdge,
  WorkflowNode,
} from "@/types/workflow";
import type { AssistantStreamHandlers, WorkflowWithInputs } from "@/services/api";

import ChatAnnotateLayer from "@/components/Chat/ChatAnnotateLayer.vue";
import ChatAnnotationQuotes from "@/components/Chat/ChatAnnotationQuotes.vue";
import ChatAnnotationTray from "@/components/Chat/ChatAnnotationTray.vue";
import ChatAttachmentChips from "@/components/Chat/ChatAttachmentChips.vue";
import ChatScrollDownButton from "@/components/Chat/ChatScrollDownButton.vue";
import Button from "@/components/ui/Button.vue";
import ClarifyCard from "@/components/ui/ClarifyCard.vue";
import CopyMessageButton from "@/components/ui/CopyMessageButton.vue";
import Dialog from "@/components/ui/Dialog.vue";
import ImageLightbox from "@/components/ui/ImageLightbox.vue";
import JsonTree from "@/components/ui/JsonTree.vue";
import SearchableSelect from "@/components/ui/SearchableSelect.vue";
import Textarea from "@/components/ui/Textarea.vue";
import UserAvatar from "@/components/ui/UserAvatar.vue";
import HeymIcon from "@/components/Nodes/HeymIcon.vue";
import type { ClarifyAnswer, ClarifyQuestion } from "@/types/clarify";
import {
  extractClarifyBlock,
  serializeAnswers,
  stripClarifyBlock,
} from "@/utils/parseClarify";
import ExecutionTimeline from "@/components/Panels/ExecutionTimeline.vue";
import NodeEditFocusCard from "@/features/assistant-node-edit/components/NodeEditFocusCard.vue";
import { followedSignals, localFollowSignals } from "@/features/collab/followSignals";
import { useAssistantMirror } from "@/features/collab/useAssistantMirror";
import NodeEditQuickActions from "@/features/assistant-node-edit/components/NodeEditQuickActions.vue";
import {
  mergeEditedNodeData,
  pickEditedNode,
  type NodeEditActionId,
  type NodeEditQuickAction,
} from "@/features/assistant-node-edit/nodeEdit";
import YoloModeToggle from "@/features/assistant-yolo/components/YoloModeToggle.vue";
import YoloStepList from "@/features/assistant-yolo/components/YoloStepList.vue";
import YoloTestInputsCard from "@/features/assistant-yolo/components/YoloTestInputsCard.vue";
import {
  useAssistantYoloLoop,
  type YoloMessageFields,
} from "@/features/assistant-yolo/useAssistantYoloLoop";
import {
  MAX_YOLO_PATCH_RETRIES,
  applyYoloToolEnd,
  applyYoloToolStart,
  buildYoloPatchReport,
  closeRunningSteps,
  extractYoloDirective,
  isFileTool,
  stripYoloBlock,
  visibleYoloDraft,
  type YoloInputDraft,
  type YoloInputState,
  type YoloStep,
} from "@/features/assistant-yolo/yoloProtocol";
import type { TimelineEntry, TimelineSelectPayload } from "@/components/Panels/executionTimeline";
import { buildExecutionLogForAssistant, formatExecutionLogToolCallTitle, getLatestNodeResultForNode, isHitlWaitNodeResult } from "@/lib/executionLog";
import {
  buildDelegatedSubAgentLabelSet,
  buildSubAgentLabelToParentId,
  buildTimelineEntries,
  formatModelRoutingLabel,
  isDelegatedSubAgentRow,
  readSpanModelRouting,
} from "@/components/Panels/executionTimeline";
import {
  collectRunImageSrcs,
  getOutputImageSrcs,
  maskImageDataForDisplay,
} from "@/lib/executionImages";
import { looksLikeMarkdown } from "@/lib/markdown";
import { convertMarkdownTables } from "@/lib/markdownTables";
import { NODE_DOC_SLUGS } from "@/lib/nodeDocSlugs";
import { cn, formatFileSize } from "@/lib/utils";
import { buildMeasuredNodeSizeMap, getWorkflowNodeLayoutSize } from "@/lib/workflowLayout";
import { normalizeWorkflowEdges } from "@/lib/workflowEdges";
import { aiApi, codexFollowupApi, credentialsApi, dataTablesApi, hitlApi, workflowApi } from "@/services/api";
import { onDismissOverlays } from "@/composables/useOverlayBackHandler";
import { useAiAssistantPanelFrame } from "@/composables/useAiAssistantPanelFrame";
import { useAssistantInputResize } from "@/composables/useAssistantInputResize";
import { useChatFollow } from "@/composables/useChatFollow";
import { pastedFiles, useFileAttachment } from "@/composables/useFileAttachment";
import { useFileDrop } from "@/composables/useFileDrop";
import {
  appendChatAnnotations,
  extractChatAnnotations,
  type ChatAnnotation,
} from "@/lib/chatAnnotations";
import { useAiDefaults } from "@/composables/useAiDefaults";
import { useThinkingWord } from "@/composables/useThinkingWord";
import { streamingWorkflowProgress } from "@/lib/workflowDraftProgress";
import {
  describeWorkflowPatch,
  holdsWorkflow,
  readPatchReply,
  stripWorkflowPatch,
  type WorkflowPatchResult,
} from "@/lib/workflowPatch";
import { useAuthStore } from "@/stores/auth";
import { useWorkflowStore } from "@/stores/workflow";
import { playSuccessSound } from "@/utils/audio";
import { sanitizeGeneratedCredentialFields } from "@/utils/generatedCredentialFields";
import {
  dataTableListItemFrom,
  sanitizeGeneratedDataTableFields,
  withCreatedDataTables,
} from "@/utils/generatedDataTableFields";
import { randomUUID } from "@/lib/uuid";

const { fitView, getNodes, updateNodeInternals } = useVueFlow();

const workflowStore = useWorkflowStore();
const authStore = useAuthStore();
const aiDefaults = useAiDefaults();
const isMobile = useMediaQuery("(max-width: 767px)");

interface Props {
  embedded?: boolean;
  openAi?: boolean;
  aiOnly?: boolean;
  mobileAiSheet?: boolean;
}

const props = withDefaults(defineProps<Props>(), {
  embedded: false,
  openAi: false,
  aiOnly: false,
  mobileAiSheet: false,
});
const emit = defineEmits<{ (event: "ai-close"): void }>();

const panelHeight = ref(212);
const isResizing = ref(false);
const isCollapsed = ref(false);
const minHeight = 104;
const maxHeight = 500;
const collapsedHeight = 104;
const scrollContainer = ref<HTMLDivElement | null>(null);

const executionResult = computed(() => workflowStore.executionResult);
const nodeResults = computed(() => workflowStore.nodeResults);
const isExecuting = computed(() => workflowStore.isExecuting);

/** A run-level failure (e.g. a workflow timeout) that isn't tied to a single
 *  node, so it would otherwise leave the log empty. */
const workflowLevelError = computed<string | null>(() => {
  const r = executionResult.value;
  if (!r || r.status !== "error") return null;
  const outputs = r.outputs as Record<string, unknown> | undefined;
  return outputs && typeof outputs.error === "string" ? outputs.error : null;
});
const agentProgressLogs = computed(() => workflowStore.agentProgressLogs);
const selectedNode = computed(() => workflowStore.selectedNode);
const logsCopied = ref(false);
const showTimeline = ref(false);

/** Every agent currently in flight, not just the last one to start: an
 *  orchestrator can fan out to several sub-agents at once. */
const runningAgentNodes = computed(() =>
  workflowStore.nodes.filter((node) => node.type === "agent" && node.data.status === "running"),
);

function liveAgentEntriesFor(nodeId: string): AgentProgressEntry[] {
  return agentProgressLogs.value.get(nodeId) ?? [];
}

const liveAgentEntryCount = computed(() =>
  runningAgentNodes.value.reduce((total, node) => total + liveAgentEntriesFor(node.id).length, 0),
);

async function copyLogsAsJson(): Promise<void> {
  const jsonData = getLogsAsJsonData();

  try {
    await navigator.clipboard.writeText(JSON.stringify(jsonData, null, 2));
    logsCopied.value = true;
    setTimeout(() => {
      logsCopied.value = false;
    }, 2000);
  } catch {
    // Clipboard write failed
  }
}

function openInJsonEditor(): void {
  const jsonData = getLogsAsJsonData();
  const jsonString = JSON.stringify(jsonData, null, 2);
  const blob = new Blob([jsonString], { type: "application/json" });
  const file = new File([blob], "execution-logs.json", { type: "application/json" });

  const formData = new FormData();
  formData.append("file", file);

  fetch("https://jsonhero.io/api/create.json", {
    method: "POST",
    body: formData,
  })
    .then(res => res.json())
    .then((data: { docId: string }) => {
      window.open(`https://jsonhero.io/j/${data.docId}`, "_blank");
    })
    .catch(() => {
      const encodedJson = encodeURIComponent(jsonString);
      window.open(`https://jsoneditoronline.org/?json=${encodedJson}`, "_blank");
    });
}

function scrollToBottom(): void {
  nextTick(() => {
    if (scrollContainer.value) {
      scrollContainer.value.scrollTop = scrollContainer.value.scrollHeight;
    }
  });
}

watch(
  () => nodeResults.value.length,
  () => {
    if (isExecuting.value) {
      scrollToBottom();
    }
  }
);

watch(
  () => isExecuting.value,
  (newValue) => {
    if (newValue && panelHeight.value < 300) {
      panelHeight.value = 500;
      isCollapsed.value = false;
    }
    if (newValue) {
      workflowStore.setDebugPanelHeight(panelHeight.value);
    }
  }
);

watch(
  () => executionResult.value,
  () => {
    if (isExecuting.value) {
      scrollToBottom();
    }
  }
);

watch(
  () => liveAgentEntryCount.value,
  () => {
    if (isExecuting.value) {
      scrollToBottom();
    }
  }
);

/** When a run finishes, the store sets nodeResults/executionResult then isExecuting=false in one tick.
 *  Watchers that require isExecuting===true never fire for that final paint — scroll here instead. */
watch(
  () => isExecuting.value,
  (executing, wasExecuting) => {
    if (wasExecuting === true && executing === false) {
      nextTick(() => {
        scrollToBottom();
        requestAnimationFrame(() => {
          if (scrollContainer.value) {
            scrollContainer.value.scrollTop = scrollContainer.value.scrollHeight;
          }
        });
      });
    }
  },
  { flush: "post" },
);

const NODE_RESULT_SCROLL_TOP_OFFSET_PX = 10; // 0.75rem — keep entry from sitting flush against the panel top
const NODE_RESULT_SCROLL_DURATION_MS = 400; // approximate smooth-scroll duration in Chromium/WebKit
const NODE_RESULT_SCROLL_FLASH_AT_RATIO = 0.65;
const NODE_RESULT_SCROLL_FLASH_MS = 700;
const NODE_RESULT_SCROLL_FLASH_CLASSES = [
  "debug-scroll-flash-success",
  "debug-scroll-flash-error",
  "debug-scroll-flash-warn",
] as const;
let nodeResultScrollFlashStartTimer: ReturnType<typeof setTimeout> | null = null;
let nodeResultScrollFlashEndTimer: ReturnType<typeof setTimeout> | null = null;

function scrollFlashClassForStatus(status: string): (typeof NODE_RESULT_SCROLL_FLASH_CLASSES)[number] {
  if (status === "success") return "debug-scroll-flash-success";
  if (status === "error" || status === "failed") return "debug-scroll-flash-error";
  // HITL (pending) and running share the yellow flash
  return "debug-scroll-flash-warn";
}

function clearNodeResultScrollFlashTimers(): void {
  if (nodeResultScrollFlashStartTimer !== null) {
    clearTimeout(nodeResultScrollFlashStartTimer);
    nodeResultScrollFlashStartTimer = null;
  }
  if (nodeResultScrollFlashEndTimer !== null) {
    clearTimeout(nodeResultScrollFlashEndTimer);
    nodeResultScrollFlashEndTimer = null;
  }
}

function scrollToNodeResultEntry(el: HTMLElement): void {
  const container = scrollContainer.value;
  if (!container) return;
  const containerRect = container.getBoundingClientRect();
  const targetRect = el.getBoundingClientRect();
  const nextTop =
    targetRect.top - containerRect.top + container.scrollTop - NODE_RESULT_SCROLL_TOP_OFFSET_PX;
  container.scrollTo({ top: Math.max(0, nextTop), behavior: "smooth" });
}

function flashScrolledNodeResult(el: HTMLElement, status: string): void {
  const flashClass = scrollFlashClassForStatus(status);
  el.classList.remove(...NODE_RESULT_SCROLL_FLASH_CLASSES);
  // Restart CSS animation when selecting nodes quickly
  void el.offsetWidth;
  el.classList.add(flashClass);
  nodeResultScrollFlashEndTimer = setTimeout(() => {
    el.classList.remove(flashClass);
    nodeResultScrollFlashEndTimer = null;
  }, NODE_RESULT_SCROLL_FLASH_MS);
}

watch(
  () => selectedNode.value,
  (node) => {
    if (!node || isCollapsed.value || isExecuting.value) return;

    nextTick(() => {
      if (!scrollContainer.value) return;
      const entries = scrollContainer.value.querySelectorAll(
        `[data-testid="debug-node-result-${node.id}"]`,
      );
      if (entries.length === 0) return;
      const target = entries[entries.length - 1] as HTMLElement;
      clearNodeResultScrollFlashTimers();
      scrollToNodeResultEntry(target);
      const flashDelayMs = Math.round(
        NODE_RESULT_SCROLL_DURATION_MS * NODE_RESULT_SCROLL_FLASH_AT_RATIO,
      );
      nodeResultScrollFlashStartTimer = setTimeout(() => {
        nodeResultScrollFlashStartTimer = null;
        flashScrolledNodeResult(target, target.dataset.status ?? "running");
      }, flashDelayMs);
    });
  },
);

const delegatedSubAgentLabelSet = computed(() =>
  buildDelegatedSubAgentLabelSet(workflowStore.nodes),
);

function isHiddenFromDefaultExecutionLog(r: NodeResult): boolean {
  return isDelegatedSubAgentRow(r, delegatedSubAgentLabelSet.value);
}

const extendedExecutionRows = computed((): NodeResult[] => {
  if (
    executionResult.value?.node_results &&
    executionResult.value.node_results.length > 0 &&
    !isExecuting.value
  ) {
    return executionResult.value.node_results;
  }
  return nodeResults.value;
});

const graphOnlyExecutionRows = computed((): NodeResult[] =>
  extendedExecutionRows.value.filter((r) => !isHiddenFromDefaultExecutionLog(r)),
);

const rawRowsForExecutionPanel = computed((): NodeResult[] => {
  const node = selectedNode.value;
  if (!node || node.type !== "agent" || node.data?.isOrchestrator) {
    return graphOnlyExecutionRows.value;
  }
  const label =
    typeof node.data?.label === "string" && node.data.label.trim() !== ""
      ? node.data.label.trim()
      : "";
  return extendedExecutionRows.value.filter(
    (r) => r.node_id === node.id || (label !== "" && r.node_label === label),
  );
});

const displayResults = computed(() => {
  const results = rawRowsForExecutionPanel.value;
  const seenCounts = new Map<string, number>();
  return results
    .filter(
      (r) =>
        r.node_type !== "condition" &&
        r.node_type !== "sticky" &&
        r.status !== "skipped" &&
        !isHitlWaitNodeResult(r),
    )
    .map((r, index) => {
      const occurrence = (seenCounts.get(r.node_id) || 0) + 1;
      seenCounts.set(r.node_id, occurrence);
      const rawOutput = r.output;
      const pendingPayload = getHitlPendingPayload(rawOutput);
      const resolvedPayload = getHitlResolvedPayload(rawOutput);
      const requestId =
        pendingPayload?.requestId ||
        (typeof (rawOutput as Record<string, unknown> | undefined)?.requestId === "string"
          ? String((rawOutput as Record<string, unknown>).requestId)
          : undefined);
      return {
        ...r,
        output: maskImageDataForDisplay(r.output),
        rawOutput,
        occurrence,
        displayKey:
          requestId ||
          `${r.node_id}-${r.status}-${r.execution_time_ms}-${resolvedPayload?.decision || "none"}-${index}`,
      };
    });
});

// Sub-agent label → parent orchestrator node_id (for timeline hierarchy)
const subAgentLabelToParentId = computed((): Map<string, string> =>
  buildSubAgentLabelToParentId(workflowStore.nodes),
);

const timelineResults = computed((): TimelineEntry[] =>
  buildTimelineEntries(extendedExecutionRows.value, isHiddenFromDefaultExecutionLog),
);

function toggleTimeline(): void {
  if (isCollapsed.value) {
    // Panel is collapsed: opening the timeline must first expand the panel, so a
    // Timer click from the collapsed header always reveals the timeline area.
    // Cap the expansion so a small monitor isn't forced to full height.
    isCollapsed.value = false;
    showTimeline.value = true;
    panelHeight.value = Math.min(maxHeight, 400);
    workflowStore.setDebugPanelHeight(panelHeight.value);
    return;
  }
  const next = !showTimeline.value;
  showTimeline.value = next;
  if (next && panelHeight.value < 400) {
    panelHeight.value = maxHeight;
    workflowStore.setDebugPanelHeight(panelHeight.value);
  }
}

function selectCanvasNodeFromTimeline(payload: TimelineSelectPayload): void {
  if (isMobile.value) {
    return;
  }
  if (!workflowStore.nodes.some((n) => n.id === payload.nodeId)) {
    return;
  }
  workflowStore.selectNode(payload.nodeId);
  if (payload.resultListIndex !== null) {
    workflowStore.setTimelinePickedNodeResultIndex(payload.resultListIndex);
  }
  workflowStore.openPropertiesPanel(undefined, { skipPrimaryExpand: true });
}

function getExecutionLogForAssistantRequest():
  | ReturnType<typeof buildExecutionLogForAssistant>
  | undefined {
  if (isExecuting.value) {
    return undefined;
  }
  return buildExecutionLogForAssistant(extendedExecutionRows.value, executionResult.value) ?? undefined;
}

function getLogsAsJsonData(): object {
  const log = buildExecutionLogForAssistant(
    displayResults.value as NodeResult[],
    executionResult.value,
  );
  if (log) {
    return log;
  }

  return {
    execution_status: executionResult.value?.status || "running",
    execution_time_ms: executionResult.value?.execution_time_ms || null,
    final_outputs: executionResult.value?.outputs || null,
    node_results: [],
  };
}

const sanitizedFinalOutputs = computed(() => {
  if (!executionResult.value?.outputs) return null;
  return maskImageDataForDisplay(executionResult.value.outputs);
});

interface FileUploadMint {
  curl: string;
  upload_url: string;
  expires_at: string;
  max_size_mb: number;
  allowed_types: string[];
}

const fileUploadMint = computed<FileUploadMint | null>(() => {
  const r = executionResult.value;
  if (!r || r.status !== "awaiting_file_upload") return null;
  const o = r.outputs as Partial<FileUploadMint> | undefined;
  if (!o?.curl || !o?.upload_url) return null;
  return {
    curl: o.curl,
    upload_url: o.upload_url,
    expires_at: o.expires_at ?? "",
    max_size_mb: o.max_size_mb ?? 100,
    allowed_types: o.allowed_types ?? [],
  };
});

const uploadCurlCopied = ref(false);

async function copyUploadCurl(): Promise<void> {
  if (!fileUploadMint.value) return;
  try {
    await navigator.clipboard.writeText(fileUploadMint.value.curl);
    uploadCurlCopied.value = true;
    setTimeout(() => {
      uploadCurlCopied.value = false;
    }, 2000);
  } catch {
    // clipboard unavailable; ignore
  }
}

const isFinalOutputExpanded = ref(false);
const finalOutputJsonTreeKey = ref(0);
const finalOutputJsonAutoDepth = ref(1);
const finalOutputExpandedPanelRef = ref<HTMLElement | null>(null);
const finalOutputCopied = ref(false);

function resetFinalOutputJsonTreeState(): void {
  finalOutputJsonAutoDepth.value = 1;
  finalOutputJsonTreeKey.value += 1;
}

function expandAllFinalOutputJson(): void {
  finalOutputJsonAutoDepth.value = 512;
  finalOutputJsonTreeKey.value += 1;
}

function collapseAllFinalOutputJson(): void {
  finalOutputJsonAutoDepth.value = 0;
  finalOutputJsonTreeKey.value += 1;
}

function formatFinalOutputForPre(value: unknown): string {
  if (value === null || value === undefined) {
    return String(value);
  }
  if (typeof value === "string") {
    return value;
  }
  if (typeof value === "object") {
    return JSON.stringify(value, null, 2);
  }
  return String(value);
}

async function copyFinalOutputToClipboard(): Promise<void> {
  if (sanitizedFinalOutputs.value === null || sanitizedFinalOutputs.value === undefined) {
    return;
  }
  const text = JSON.stringify(sanitizedFinalOutputs.value, null, 2);
  try {
    await navigator.clipboard.writeText(text);
    finalOutputCopied.value = true;
    setTimeout(() => {
      finalOutputCopied.value = false;
    }, 2000);
  } catch {
    // Clipboard unavailable
  }
}

watch(isFinalOutputExpanded, async (open) => {
  if (open) {
    resetFinalOutputJsonTreeState();
    await nextTick();
    finalOutputExpandedPanelRef.value?.focus({ preventScroll: true });
  }
});

watch(
  () => executionResult.value?.status,
  (status) => {
    if (status !== "success") {
      isFinalOutputExpanded.value = false;
    }
  },
);

function stopExecution(): void {
  workflowStore.stopExecution();
}

const statusColors = {
  success: "text-green-500",
  error: "text-red-500",
  failed: "text-red-500",
  pending: "text-amber-500",
  awaiting_file_upload: "text-blue-500",
  running: "text-yellow-500",
  skipped: "text-gray-400",
};

const statusIcons = {
  success: CheckCircle2,
  error: AlertCircle,
  failed: AlertCircle,
  pending: Clock,
  awaiting_file_upload: Upload,
  running: Loader2,
  skipped: Clock,
};

function startResize(e: MouseEvent): void {
  isResizing.value = true;
  const startY = e.clientY;
  const startHeight = panelHeight.value;

  function onMouseMove(e: MouseEvent): void {
    const delta = startY - e.clientY;
    const newHeight = startHeight + delta;
    panelHeight.value = Math.min(maxHeight, Math.max(minHeight, newHeight));
    isCollapsed.value = panelHeight.value <= collapsedHeight;
  }

  function onMouseUp(): void {
    isResizing.value = false;
    if (panelHeight.value <= collapsedHeight + 20) {
      panelHeight.value = collapsedHeight;
      isCollapsed.value = true;
    }
    workflowStore.setDebugPanelHeight(panelHeight.value);
    document.removeEventListener("mousemove", onMouseMove);
    document.removeEventListener("mouseup", onMouseUp);
  }

  document.addEventListener("mousemove", onMouseMove);
  document.addEventListener("mouseup", onMouseUp);
}

let touchStartY = 0;
let touchStartHeight = 0;

function startResizeTouch(e: TouchEvent): void {
  if (!e.touches || e.touches.length === 0) return;
  isResizing.value = true;
  touchStartY = e.touches[0].clientY;
  touchStartHeight = panelHeight.value;
}

function onResizeTouch(e: TouchEvent): void {
  if (!isResizing.value || !e.touches || e.touches.length === 0) return;
  const delta = touchStartY - e.touches[0].clientY;
  const newHeight = touchStartHeight + delta;
  panelHeight.value = Math.min(maxHeight, Math.max(minHeight, newHeight));
  isCollapsed.value = panelHeight.value <= collapsedHeight;
}

function onResizeTouchEnd(): void {
  if (!isResizing.value) return;
  isResizing.value = false;
  if (panelHeight.value <= collapsedHeight + 20) {
    panelHeight.value = collapsedHeight;
    isCollapsed.value = true;
  }
  workflowStore.setDebugPanelHeight(panelHeight.value);
}

function toggleCollapse(): void {
  if (isCollapsed.value) {
    panelHeight.value = maxHeight;
    isCollapsed.value = false;
  } else {
    panelHeight.value = collapsedHeight;
    isCollapsed.value = true;
  }
  workflowStore.setDebugPanelHeight(panelHeight.value);
  setTimeout(() => fitView({ padding: 0.1 }), 300);
}

watch(isCollapsed, (collapsed): void => {
  localFollowSignals.debugOpen = !collapsed;
}, { immediate: true });

watch(
  () => followedSignals.value?.debugOpen,
  (open): void => {
    if (open === undefined || open === !isCollapsed.value) return;
    panelHeight.value = open ? maxHeight : collapsedHeight;
    isCollapsed.value = !open;
    workflowStore.setDebugPanelHeight(panelHeight.value);
  },
);

function clearExecutionLog(): void {
  workflowStore.clearExecution();
}

interface ToolCallEntry {
  name: string;
  arguments: Record<string, unknown>;
  result: unknown;
  elapsed_ms?: number;
  source?: string;
  mcp_server?: string;
  workflow_name?: string;
}

function formatToolCallTitle(tc: ToolCallEntry): string {
  return formatExecutionLogToolCallTitle(tc);
}

function callSubWorkflowInputsPayload(tc: ToolCallEntry): unknown {
  if (tc.name !== "call_sub_workflow") return undefined;
  if (!tc.arguments || !Object.prototype.hasOwnProperty.call(tc.arguments, "inputs")) {
    return undefined;
  }
  return tc.arguments.inputs;
}

function formatCallSubWorkflowInputs(tc: ToolCallEntry): string {
  const inp = callSubWorkflowInputsPayload(tc);
  if (inp === undefined) return "";
  if (typeof inp === "string") return inp;
  try {
    return JSON.stringify(inp, null, 2);
  } catch {
    return String(inp);
  }
}

function hasCallSubWorkflowInputs(tc: ToolCallEntry): boolean {
  const inp = callSubWorkflowInputsPayload(tc);
  return inp !== undefined;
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

function getOutputText(output: unknown): string | null {
  const o = output as Record<string, unknown> | undefined;
  const t = o?.text;
  return typeof t === "string" ? t : null;
}

function stringifyCompact(value: unknown): string {
  if (typeof value === "string") return value;
  if (value === null || value === undefined) return "";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function getConsoleLogOutputText(output: unknown): string | null {
  const o = output as Record<string, unknown> | undefined;
  if (!o || !Object.prototype.hasOwnProperty.call(o, "logMessage")) {
    return null;
  }
  return stringifyCompact(o.logMessage);
}

function getMarkdownDisplayText(output: unknown): string | null {
  if (typeof output === "string") {
    return output;
  }
  return getOutputText(output);
}

interface ResultOutputDisplayTarget {
  node_type: string;
  output: unknown;
}

function getMarkdownDisplayTextForResult(result: ResultOutputDisplayTarget): string | null {
  if (result.node_type === "consoleLog") {
    const logged = getConsoleLogOutputText(result.output);
    if (logged !== null) return logged;
  }
  return getMarkdownDisplayText(result.output);
}

function resultHasMarkdownView(result: ResultOutputDisplayTarget): boolean {
  const text = getMarkdownDisplayTextForResult(result);
  return text !== null && looksLikeMarkdown(text);
}

function getGenericResultOutputText(output: unknown): string {
  const text = getOutputText(output);
  if (getToolCalls(output)?.length && text !== null) {
    return text;
  }
  return JSON.stringify(output);
}

function getGenericResultOutputTextForResult(result: ResultOutputDisplayTarget): string {
  if (result.node_type === "consoleLog") {
    const logged = getConsoleLogOutputText(result.output);
    if (logged !== null) return logged;
  }
  return getGenericResultOutputText(result.output);
}

function renderExecutionMarkdown(content: string): string {
  if (!content) return "";
  const html = marked(content, {
    breaks: true,
    gfm: true,
  }) as string;
  return DOMPurify.sanitize(html);
}

interface HITLPendingPayload {
  summary: string;
  draftText: string;
  reviewUrl: string;
  requestId: string;
  shareText?: string;
  shareMarkdown?: string;
  hitlHistory?: HITLResolvedPayload[];
}

function getHitlPendingPayload(output: unknown): HITLPendingPayload | null {
  const o = output as Record<string, unknown> | undefined;
  if (!o || o.decision !== null) return null;
  if (
    typeof o.summary !== "string" ||
    typeof o.draftText !== "string" ||
    typeof o.reviewUrl !== "string" ||
    typeof o.requestId !== "string"
  ) {
    return null;
  }
  return {
    summary: o.summary,
    draftText: o.draftText,
    reviewUrl: o.reviewUrl,
    requestId: o.requestId,
    shareText: typeof o.shareText === "string" ? o.shareText : undefined,
    shareMarkdown: typeof o.shareMarkdown === "string" ? o.shareMarkdown : undefined,
    hitlHistory: getHitlHistory(o),
  };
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

function getHitlDisplayDraftText(payload: HITLPendingPayload): string {
  return getDedupedReviewText(payload.draftText, payload.summary);
}

interface CodexPendingPayload {
  summary: string;
  question: string;
  answerUrl: string;
  requestId: string;
  shareText: string | null;
}

function getCodexPendingPayload(output: unknown): CodexPendingPayload | null {
  if (!output || typeof output !== "object") return null;
  const o = output as Record<string, unknown>;
  if (o.status !== "needs_input") return null;
  const answerUrl = typeof o.answerUrl === "string" ? o.answerUrl : "";
  const question = typeof o.question === "string" ? o.question : "";
  if (!answerUrl && !question) return null;
  return {
    summary: typeof o.summary === "string" ? o.summary : "",
    question,
    answerUrl,
    requestId: typeof o.requestId === "string" ? o.requestId : "",
    shareText: typeof o.shareText === "string" ? o.shareText : null,
  };
}

const codexAnswerTextByRequestId = ref<Record<string, string>>({});
const codexSubmittingRequestId = ref<string | null>(null);
const codexSubmittedRequestIds = ref<Set<string>>(new Set());
const codexErrorByRequestId = ref<Record<string, string>>({});

function getCodexAnswerText(requestId: string): string {
  return codexAnswerTextByRequestId.value[requestId] ?? "";
}
function setCodexAnswerText(requestId: string, value: string): void {
  codexAnswerTextByRequestId.value = { ...codexAnswerTextByRequestId.value, [requestId]: value };
}
function isCodexSubmitting(requestId: string): boolean {
  return codexSubmittingRequestId.value === requestId;
}
function isCodexSubmitted(requestId: string): boolean {
  return codexSubmittedRequestIds.value.has(requestId);
}
function getCodexError(requestId: string): string | null {
  return codexErrorByRequestId.value[requestId] || null;
}
function codexTokenFromUrl(url: string): string {
  const path = url.split("?")[0].replace(/\/+$/, "");
  const parts = path.split("/").filter(Boolean);
  return parts[parts.length - 1] || "";
}
async function submitCodexAnswer(payload: CodexPendingPayload): Promise<void> {
  const token = codexTokenFromUrl(payload.answerUrl);
  const answerText = getCodexAnswerText(payload.requestId).trim();
  if (!token) return;
  if (!answerText) {
    codexErrorByRequestId.value = {
      ...codexErrorByRequestId.value,
      [payload.requestId]: "Enter an answer first.",
    };
    return;
  }
  if (codexSubmittingRequestId.value || isCodexSubmitted(payload.requestId)) return;
  codexSubmittingRequestId.value = payload.requestId;
  codexErrorByRequestId.value = { ...codexErrorByRequestId.value, [payload.requestId]: "" };
  try {
    await codexFollowupApi.answer(token, { answer_text: answerText });
    const next = new Set(codexSubmittedRequestIds.value);
    next.add(payload.requestId);
    codexSubmittedRequestIds.value = next;
  } catch {
    codexErrorByRequestId.value = {
      ...codexErrorByRequestId.value,
      [payload.requestId]: "Failed to submit answer. Try the answer page.",
    };
  } finally {
    codexSubmittingRequestId.value = null;
  }
}

function shouldShowGenericResultOutput(rawOutput: unknown): boolean {
  return (
    !getHitlPendingPayload(rawOutput) &&
    getHitlHistory(rawOutput).length === 0 &&
    !getCodexPendingPayload(rawOutput)
  );
}

const resultViewModes = ref<Record<string, "markdown" | "tree" | "plain">>({});

function modelRoutingLabel(result: { metadata?: Record<string, unknown> }): string | null {
  return formatModelRoutingLabel(readSpanModelRouting(result));
}

function modelRoutingTitle(result: { metadata?: Record<string, unknown> }): string {
  const routing = readSpanModelRouting(result);
  if (!routing) return "";
  return routing.calls
    .map((call, index) => `${index + 1}. ${call.model}${call.fallback ? " (fallback)" : ""}`)
    .join("\n");
}

function isValidJson(value: unknown): boolean {
  if (value === null || value === undefined) return false;
  if (typeof value === "object") {
    return true;
  }
  if (typeof value === "string") {
    const trimmed = value.trim();
    if (!trimmed) return false;
    try {
      const parsed = JSON.parse(trimmed);
      return parsed !== null && typeof parsed === "object";
    } catch {
      return false;
    }
  }
  return false;
}

function parseJsonValue(value: unknown): unknown {
  if (value === null || value === undefined) return value;
  if (typeof value === "object") return value;
  if (typeof value === "string") {
    try {
      return JSON.parse(value);
    } catch {
      return value;
    }
  }
  return value;
}

type ResultViewMode = "markdown" | "tree" | "plain";

function getDefaultResultViewMode(result: ResultOutputDisplayTarget): ResultViewMode {
  if (resultHasMarkdownView(result)) return "markdown";
  if (isValidJson(result.output)) return "tree";
  return "plain";
}

function hasResultViewModeControls(result: ResultOutputDisplayTarget): boolean {
  return resultHasMarkdownView(result) || isValidJson(result.output);
}

function getResultViewMode(displayKey: string, result: ResultOutputDisplayTarget): ResultViewMode {
  const stored = resultViewModes.value[displayKey];
  if (stored === "markdown" && !resultHasMarkdownView(result)) {
    return getDefaultResultViewMode(result);
  }
  if (stored === "tree" && !isValidJson(result.output)) {
    return getDefaultResultViewMode(result);
  }
  return stored ?? getDefaultResultViewMode(result);
}

function setResultViewMode(displayKey: string, mode: ResultViewMode): void {
  resultViewModes.value = { ...resultViewModes.value, [displayKey]: mode };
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

function getHitlResolvedPayload(output: unknown): HITLResolvedPayload | null {
  return normalizeHitlResolvedPayload(output);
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

const hitlSubmittingRequestId = ref<string | null>(null);
const hitlSubmittingAction = ref<"accept" | "edit" | "refuse" | null>(null);
const hitlSubmittedRequestIds = ref<Set<string>>(new Set());
const hitlEditRequestId = ref<string | null>(null);
const hitlEditTextByRequestId = ref<Record<string, string>>({});
const hitlErrorByRequestId = ref<Record<string, string>>({});

function getHitlReviewToken(reviewUrl: string): string | null {
  try {
    const url = new URL(reviewUrl, window.location.origin);
    const parts = url.pathname.split("/").filter(Boolean);
    const reviewIndex = parts.indexOf("review");
    if (reviewIndex < 0 || reviewIndex + 1 >= parts.length) {
      return null;
    }
    return parts[reviewIndex + 1] || null;
  } catch {
    return null;
  }
}

function setHitlError(requestId: string, message: string | null): void {
  const next = { ...hitlErrorByRequestId.value };
  if (message) {
    next[requestId] = message;
  } else {
    delete next[requestId];
  }
  hitlErrorByRequestId.value = next;
}

function getHitlError(requestId: string): string | null {
  return hitlErrorByRequestId.value[requestId] || null;
}

function isHitlSubmitting(requestId: string): boolean {
  return hitlSubmittingRequestId.value === requestId;
}

function isHitlSubmittingAction(
  requestId: string,
  action: "accept" | "edit" | "refuse",
): boolean {
  return hitlSubmittingRequestId.value === requestId && hitlSubmittingAction.value === action;
}

function isHitlSubmitted(requestId: string): boolean {
  return hitlSubmittedRequestIds.value.has(requestId);
}

function openHitlEdit(payload: HITLPendingPayload): void {
  setHitlError(payload.requestId, null);
  hitlEditTextByRequestId.value = {
    ...hitlEditTextByRequestId.value,
    [payload.requestId]:
      hitlEditTextByRequestId.value[payload.requestId] ?? payload.draftText,
  };
  hitlEditRequestId.value = payload.requestId;
}

function cancelHitlEdit(requestId: string): void {
  if (hitlEditRequestId.value === requestId) {
    hitlEditRequestId.value = null;
  }
}

function getHitlEditText(requestId: string, fallback: string): string {
  return hitlEditTextByRequestId.value[requestId] ?? fallback;
}

function setHitlEditText(requestId: string, value: string): void {
  hitlEditTextByRequestId.value = {
    ...hitlEditTextByRequestId.value,
    [requestId]: value,
  };
}

function addSubmittedHitlRequest(requestId: string): void {
  const next = new Set(hitlSubmittedRequestIds.value);
  next.add(requestId);
  hitlSubmittedRequestIds.value = next;
}

async function refreshCurrentExecutionHistory(): Promise<void> {
  const historyId = executionResult.value?.execution_history_id;
  if (!historyId) return;

  const entry = await workflowStore.fetchExecutionHistoryEntry(historyId, true);
  if (entry) {
    workflowStore.applyExecutionHistoryEntry(entry);
  }
}

function getHitlSubmitError(error: unknown): string {
  if (axios.isAxiosError<{ detail?: string }>(error)) {
    return error.response?.data?.detail || "Failed to submit human review decision.";
  }
  return "Failed to submit human review decision.";
}

async function submitHitlDecision(
  payload: HITLPendingPayload,
  action: "accept" | "edit" | "refuse",
): Promise<void> {
  if (hitlSubmittingRequestId.value || isHitlSubmitted(payload.requestId)) return;

  const token = getHitlReviewToken(payload.reviewUrl);
  if (!token) {
    setHitlError(payload.requestId, "Review link is not available yet.");
    return;
  }

  const editedText = getHitlEditText(payload.requestId, payload.draftText).trim();
  if (action === "edit" && !editedText) {
    setHitlError(payload.requestId, "Edited text is required.");
    return;
  }

  hitlSubmittingRequestId.value = payload.requestId;
  hitlSubmittingAction.value = action;
  setHitlError(payload.requestId, null);

  try {
    await hitlApi.decide(token, {
      action,
      edited_text: action === "edit" ? editedText : undefined,
    });
    addSubmittedHitlRequest(payload.requestId);
    if (hitlEditRequestId.value === payload.requestId) {
      hitlEditRequestId.value = null;
    }
    localStorage.setItem(
      "heym-hitl-resolution",
      JSON.stringify({
        requestId: payload.requestId,
        at: Date.now(),
      }),
    );
    await refreshCurrentExecutionHistory();
  } catch (error: unknown) {
    setHitlError(payload.requestId, getHitlSubmitError(error));
  } finally {
    hitlSubmittingRequestId.value = null;
    hitlSubmittingAction.value = null;
  }
}

async function copyText(value: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(value);
  } catch {
    // Clipboard write failed
  }
}

function openExternal(url: string): void {
  window.open(url, "_blank", "noopener");
}

interface TimingBreakdown {
  llm_ms: number;
  tools_ms: number;
  mcp_list_ms: number;
}

function getTimingBreakdown(output: unknown): TimingBreakdown | undefined {
  const o = output as Record<string, unknown> | undefined;
  const tb = o?.timing_breakdown;
  if (tb && typeof tb === "object" && "llm_ms" in tb) {
    return tb as TimingBreakdown;
  }
  return undefined;
}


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

function handleDebugPanelWindowKeyDown(e: KeyboardEvent): void {
  // AI Assistant: Ctrl+I / Cmd+I toggles the panel, even while typing.
  if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "i") {
    e.preventDefault();
    e.stopImmediatePropagation();
    toggleAiPanel();
    return;
  }
  if (e.key === "Escape" && isFinalOutputExpanded.value) {
    e.preventDefault();
    e.stopImmediatePropagation();
    isFinalOutputExpanded.value = false;
    return;
  }
  if (e.key === "Escape" && imageLightboxSrc.value) {
    e.stopPropagation();
    closeImageLightbox();
  }
}

/** All screenshots from the run, in execution order. The strip lightbox cycles this full list. */
const allScreenshotsFromRun = computed((): string[] =>
  collectRunImageSrcs(
    executionResult.value ? executionResult.value.node_results : nodeResults.value,
  ),
);

interface SkillGeneratedFile {
  filename: string;
  mime_type: string;
  size_bytes: number;
  download_url: string;
}

function extractGeneratedFiles(output: unknown): SkillGeneratedFile[] {
  const files: SkillGeneratedFile[] = [];
  const visited = new WeakSet<object>();

  function tryPushGeneratedFilesArray(raw: unknown): void {
    if (!Array.isArray(raw)) return;
    for (const item of raw) {
      if (!item || typeof item !== "object") continue;
      const f = item as Record<string, unknown>;
      if (
        typeof f.filename === "string" &&
        typeof f.mime_type === "string" &&
        typeof f.size_bytes === "number" &&
        typeof f.download_url === "string"
      ) {
        files.push({
          filename: f.filename,
          mime_type: f.mime_type,
          size_bytes: f.size_bytes,
          download_url: f.download_url,
        });
      }
    }
  }

  function walk(value: unknown, depth: number): void {
    if (depth > 6) return;

    if (Array.isArray(value)) {
      for (const item of value) {
        walk(item, depth + 1);
      }
      return;
    }

    if (!value || typeof value !== "object") return;

    const obj = value as Record<string, unknown>;
    if (visited.has(obj)) return;
    visited.add(obj);

    // Skill output sometimes places `_generated_files` at the root, but sometimes
    // it's nested under e.g. `tool_calls[].result._generated_files`.
    if (Object.prototype.hasOwnProperty.call(obj, "_generated_files")) {
      tryPushGeneratedFilesArray(obj._generated_files);
    }

    for (const v of Object.values(obj)) {
      walk(v, depth + 1);
    }
  }

  walk(output, 0);
  return files;
}

const skillGeneratedFiles = computed(() => {
  const results = executionResult.value ? executionResult.value.node_results : nodeResults.value;
  const files: SkillGeneratedFile[] = [];
  for (const r of results) {
    if (r.status === "skipped") continue;
    files.push(...extractGeneratedFiles(r.output));
  }

  const seen = new Set<string>();
  return files.filter((f) => {
    if (seen.has(f.download_url)) return false;
    seen.add(f.download_url);
    return true;
  });
});

const downloadDialogOpen = ref(false);

function handleDownloadDialogKeyDown(e: KeyboardEvent): void {
  if (e.key === "Escape" && downloadDialogOpen.value) {
    e.stopPropagation();
    downloadDialogOpen.value = false;
  }
}

function onDownloadGeneratedFiles(): void {
  const files = skillGeneratedFiles.value;
  if (files.length === 1) {
    window.open(files[0].download_url, "_blank", "noopener");
    return;
  }
  if (files.length > 1) {
    downloadDialogOpen.value = true;
  }
}

function downloadGeneratedFile(file: SkillGeneratedFile): void {
  window.open(file.download_url, "_blank", "noopener");
  downloadDialogOpen.value = false;
}

interface ChatMessage extends YoloMessageFields {
  id: string;
  role: "user" | "assistant";
  content: string;
  workflowJson?: {
    nodes: WorkflowNode[];
    edges: WorkflowEdge[];
  };
  /** Set when the reply changed parts of the workflow; `workflowJson` is the canvas with them. */
  workflowPatch?: WorkflowPatchResult;
  hasParseError?: boolean;
  /** Why the reply's changes did not fit the canvas. */
  patchError?: string;
  clarify?: ClarifyQuestion[];
  clarifyAnswered?: boolean;
  /** Set on replies to a node-focused Agent turn: only this node is updated. */
  nodeEditTargetId?: string;
  /** Files the user sent with this message. */
  attachments?: FileAttachmentPayload[];
  /** How the assistant read attached files before it answered. */
  fileSteps?: YoloStep[];
}

interface SelectOption {
  value: string;
  label: string;
}

interface SpeechRecognitionResultAlternative {
  transcript: string;
}

interface SpeechRecognitionResultItem {
  isFinal: boolean;
  0: SpeechRecognitionResultAlternative;
}

interface SpeechRecognitionResultList {
  length: number;
  [index: number]: SpeechRecognitionResultItem;
}

interface SpeechRecognitionEvent extends Event {
  results: SpeechRecognitionResultList;
}

interface SpeechRecognition extends EventTarget {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((event: SpeechRecognitionEvent) => void) | null;
  onerror: ((event: Event) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
}

interface SpeechRecognitionWindow extends Window {
  webkitSpeechRecognition?: new () => SpeechRecognition;
  SpeechRecognition?: new () => SpeechRecognition;
}

const aiPanelOpen = ref(false);
const aiPanelRef = ref<HTMLElement | null>(null);
const {
  frame: aiPanelFrame,
  dragging: aiPanelDragging,
  resizing: aiPanelResizing,
  onHeaderPointerDown: onAiPanelHeaderPointerDown,
  onResizePointerDown: onAiPanelResizePointerDown,
  resetFrame: resetAiPanelFrame,
  movedFromDefault: aiPanelMovedFromDefault,
} = useAiAssistantPanelFrame(() => !props.mobileAiSheet);
const aiPanelFrameStyle = computed(() => {
  if (props.mobileAiSheet || !aiPanelFrame.value) return undefined;
  return {
    left: `${aiPanelFrame.value.left}px`,
    top: `${aiPanelFrame.value.top}px`,
    width: `${aiPanelFrame.value.width}px`,
    height: `${aiPanelFrame.value.height}px`,
    maxWidth: "none",
    maxHeight: "none",
    right: "auto",
    bottom: "auto",
  };
});
const aiStreaming = ref(false);
/** While the AI Builder writes a workflow, which workflow and nodes it has written so far. */
const streamingBuilderProgress = computed((): string | null => {
  if (!aiStreaming.value || canvasMode.value === "ask") return null;
  const last = aiMessages.value[aiMessages.value.length - 1];
  return last?.role === "assistant" ? streamingWorkflowProgress(last.content) : null;
});
const aiAbortController = ref<AbortController | null>(null);
const canvasMode = ref<"agent" | "ask">("agent");
/** Off on every page load: YOLO runs are real, so the choice is not remembered. */
const yoloMode = ref(false);
const yoloLoop = useAssistantYoloLoop<ChatMessage>({
  applyWorkflow: applyYoloWorkflow,
  sendReport: (text, label) => {
    void sendAiMessage(text, { report: { label } });
  },
  readInputs: readYoloInputs,
  writeInputs: writeYoloInputs,
  buildRequestBody: () => workflowStore.buildExecutionRequestBody(),
  runWorkflow: (body) => workflowStore.executeWorkflow(body),
  stopWorkflow: () => workflowStore.stopExecution(),
  isExecuting: () => workflowStore.isExecuting,
  saveConflictBlockedRun: () => workflowStore.staleSaveBlockedARun,
  executionResult: () => workflowStore.executionResult,
  nodeResults: () => workflowStore.nodeResults,
  onVerified: playSuccessSound,
  onAwaitingUser: playSuccessSound,
});
const yoloLoopActive = yoloLoop.isActive;

const aiCredentials = ref<CredentialListItem[]>([]);
/** Full credential list (owned + shared) for stripping shared IDs when applying AI-generated workflows */
const allCredentialsForSanitize = ref<CredentialListItem[]>([]);
/** Tables the user can reach, for checking dataTableId on AI-generated nodes */
const dataTablesForSanitize = ref<DataTableListItem[]>([]);
/** Tables question cards created here; kept apart so a list reload cannot drop them */
const createdDataTables = ref<DataTableListItem[]>([]);
const aiModels = ref<LLMModel[]>([]);
const selectedCredentialId = ref("");
const selectedModel = ref("");
const loadingModels = ref(false);
const aiCredentialOptions = computed<SelectOption[]>(() =>
  aiCredentials.value.map((credential) => ({
    value: credential.id,
    label: credential.is_shared ? `${credential.name} - shared` : credential.name,
  })),
);
const aiModelOptions = computed<SelectOption[]>(() =>
  aiModels.value.map((model) => ({
    value: model.id,
    label: model.name,
  })),
);

const aiMessages = ref<ChatMessage[]>([]);
const streamingYoloText = computed((): string | null => {
  if (!aiStreaming.value || !yoloLoopActive.value) return null;
  return visibleYoloDraft(lastAssistantMessage()?.content ?? "");
});
const aiLoading = computed(() =>
  aiStreaming.value && !(streamingYoloText.value ?? lastAssistantMessage()?.content),
);
const thinkingWord = useThinkingWord(aiLoading);
const aiConversationId = ref(randomUUID());
const aiInputMessage = ref("");
const aiMessagesContainer = ref<HTMLDivElement | null>(null);
// The thread follows a reply only while the reader is at its end; the arrow brings them back.
const {
  away: aiScrolledAway,
  onScroll: onAiMessagesScroll,
  onReaderInput: onAiReaderInput,
  follow: followAiMessages,
  toEnd: scrollAiToLatest,
} = useChatFollow(aiMessagesContainer);
/** Passages marked in earlier messages, each with a note; they go with the next typed message. */
const aiAnnotations = ref<ChatAnnotation[]>([]);
const aiTextareaRef = ref<HTMLTextAreaElement | null>(null);
const aiInputAreaRef = ref<HTMLElement | null>(null);
const {
  height: aiInputHeight,
  resizing: aiInputResizing,
  onHandlePointerDown: onAiInputResizePointerDown,
  resetHeight: resetAiInputHeight,
} = useAssistantInputResize(aiTextareaRef, aiInputAreaRef, aiPanelRef, aiInputMessage);
// Attached files go to Drive, and the assistant reads them in the file sandbox as Chat does.
const {
  attachedFiles: aiFiles,
  attachmentErrors: aiFileErrors,
  attachmentLoading: aiFilesLoading,
  attachmentPayloads: aiFilePayloads,
  addFiles: addAiFiles,
  removeAttachment: removeAiFile,
  dismissAttachmentErrors: dismissAiFileErrors,
  clearAttachments: clearAiFiles,
} = useFileAttachment(undefined, { zips: false });
const aiFileInputRef = ref<HTMLInputElement | null>(null);
const {
  draggingFiles: draggingAiFiles,
  onDragOver: onAiDragOver,
  onDragLeave: onAiDragLeave,
  onDrop: onAiDrop,
} = useFileDrop(
  (files) => void addAiFiles(files),
  () => !mirroredAssistant.value,
);
const canSendAiMessage = computed<boolean>(
  () =>
    (aiInputMessage.value.trim().length > 0
      || aiAnnotations.value.length > 0
      || aiFiles.value.length > 0)
    && !aiFilesLoading.value
    && Boolean(selectedCredentialId.value && selectedModel.value),
);
const availableWorkflows = ref<WorkflowWithInputs[]>([]);
const speechRecognition = ref<SpeechRecognition | null>(null);
const isSpeechSupported = ref(false);
const isListening = ref(false);
const isFixingTranscription = ref(false);

const lastWorkflowJson = computed(() => {
  if (aiMessages.value.length === 0) return null;
  const lastMessage = aiMessages.value[aiMessages.value.length - 1];
  return lastMessage.workflowJson || null;
});

const currentWorkflowContext = computed(() => {
  const currentWorkflow = workflowStore.currentWorkflow;
  const hasWorkflowMetadata = Boolean(
    currentWorkflow?.id ||
      currentWorkflow?.name?.trim() ||
      currentWorkflow?.description?.trim(),
  );

  if (!hasWorkflowMetadata && workflowStore.nodes.length === 0 && workflowStore.edges.length === 0) {
    return undefined;
  }

  const filteredNodes = workflowStore.nodes.map((node) => {
    if (node.type !== "agent") return node;
    const filteredSkills = (node.data.skills ?? []).map((skill: AgentSkill) => ({
      ...skill,
      files: (skill.files ?? []).filter((file: AgentSkillFile) => file.path.endsWith(".md")),
    }));
    return {
      ...node,
      data: {
        ...node.data,
        skills: filteredSkills,
      },
    };
  });

  return {
    id: currentWorkflow?.id,
    name: currentWorkflow?.name,
    description: currentWorkflow?.description ?? null,
    nodes: filteredNodes,
    edges: workflowStore.edges,
  };
});

/** Messages to draw; a reply that has nothing to show yet stays hidden behind the thinking indicator. */
// Canvas collaboration: while following someone, their assistant transcript is shown read-only.
const {
  mirrored: mirroredAssistant,
  transcript: mirroredTranscript,
  author: mirrorAuthor,
} = useAssistantMirror({
  open: aiPanelOpen,
  mode: canvasMode,
  draft: aiInputMessage,
  messages: aiMessages,
});

const renderedAiMessages = computed<ChatMessage[]>(() => {
  if (mirroredAssistant.value) return mirroredTranscript.value.map((msg) => ({ ...msg }));
  const waiting = aiLoading.value ? lastAssistantMessage() : null;
  return aiMessages.value.filter((msg) =>
    msg.role !== "assistant"
    || (msg !== waiting && msg.content.length > 0)
    || Boolean(msg.fileSteps?.length)
    || Boolean(msg.yoloSteps?.length)
    || Boolean(msg.yoloInputs)
    || Boolean(msg.clarify),
  );
});

const conversationHistory = computed(() => {
  return aiMessages.value
    .filter((m) => m.role === "user" || m.role === "assistant")
    .map((m) => ({
      role: m.role,
      content: m.content,
      ...(m.attachments?.length ? { attachments: m.attachments } : {}),
    }));
});

watch([renderedAiMessages, aiLoading], () => void followAiMessages(), { deep: true });

function setupSpeechRecognition(): void {
  const recognitionWindow = window as SpeechRecognitionWindow;
  const SpeechRecognitionConstructor = recognitionWindow.SpeechRecognition || recognitionWindow.webkitSpeechRecognition;
  if (!SpeechRecognitionConstructor) {
    isSpeechSupported.value = false;
    return;
  }
  isSpeechSupported.value = true;
  const recognition = new SpeechRecognitionConstructor();
  recognition.lang = "tr-TR";
  recognition.continuous = true;
  recognition.interimResults = true;
  recognition.onresult = (event: SpeechRecognitionEvent) => {
    const transcripts = Array.from(event.results).map(result => result[0]?.transcript ?? "");
    const transcript = transcripts.join("").trim();
    if (transcript) {
      aiInputMessage.value = transcript;
    }
  };
  recognition.onerror = () => {
    isListening.value = false;
  };
  recognition.onend = () => {
    if (isListening.value && speechRecognition.value) {
      speechRecognition.value.start();
    } else {
      isListening.value = false;
    }
  };
  speechRecognition.value = recognition;
}

async function fixTranscriptionIfNeeded(): Promise<void> {
  const text = aiInputMessage.value.trim();
  if (!text || !selectedCredentialId.value || !selectedModel.value) return;

  isFixingTranscription.value = true;
  try {
    const response = await aiApi.fixTranscription({
      credentialId: selectedCredentialId.value,
      model: selectedModel.value,
      text: text,
    });
    aiInputMessage.value = response.fixed_text;
  } catch {
    // keep original text
  } finally {
    isFixingTranscription.value = false;
  }
}

function toggleSpeechInput(): void {
  if (!speechRecognition.value) return;
  if (isListening.value) {
    isListening.value = false;
    speechRecognition.value.stop();
    fixTranscriptionIfNeeded();
    return;
  }
  aiInputMessage.value = "";
  isListening.value = true;
  speechRecognition.value.start();
}

async function loadAiCredentials(): Promise<void> {
  try {
    aiCredentials.value = await credentialsApi.listLLM();
    if (aiCredentials.value.length > 0 && !selectedCredentialId.value) {
      const firstOwned = aiCredentials.value.find((c) => !c.is_shared);
      const fallbackId = (firstOwned ?? aiCredentials.value[0]).id;
      selectedCredentialId.value =
        aiDefaults.preferredStatus(aiCredentials.value) === "ok"
          ? (aiDefaults.resolveCredentialId(aiCredentials.value, {}) ?? fallbackId)
          : fallbackId;
    }
  } catch {
    aiCredentials.value = [];
  }
}

async function loadAllCredentialsForSanitize(): Promise<void> {
  try {
    allCredentialsForSanitize.value = await credentialsApi.list();
  } catch {
    allCredentialsForSanitize.value = [];
  }
}

async function loadDataTablesForSanitize(): Promise<void> {
  try {
    dataTablesForSanitize.value = await dataTablesApi.list();
  } catch {
    dataTablesForSanitize.value = [];
  }
}

/** A table the question card just created: usable at once, whatever a list load returns. */
function rememberCreatedDataTable(table: DataTable): void {
  createdDataTables.value = [
    ...createdDataTables.value.filter((created) => created.id !== table.id),
    dataTableListItemFrom(table),
  ];
}

async function loadAiModels(): Promise<void> {
  if (!selectedCredentialId.value) {
    aiModels.value = [];
    selectedModel.value = "";
    return;
  }

  loadingModels.value = true;
  try {
    aiModels.value = await credentialsApi.getModels(selectedCredentialId.value);
    if (aiModels.value.length > 0) {
      selectedModel.value =
        aiDefaults.resolveModel(selectedCredentialId.value, aiModels.value, {}) ??
        aiModels.value[aiModels.value.length - 1].id;
    }
  } catch {
    aiModels.value = [];
    selectedModel.value = "";
  } finally {
    loadingModels.value = false;
  }
}

watch(selectedCredentialId, loadAiModels);

async function loadAvailableWorkflows(): Promise<void> {
  try {
    const workflows = await workflowApi.listWithInputs();
    const currentId = workflowStore.currentWorkflow?.id;
    availableWorkflows.value = workflows.filter((wf) => wf.id !== currentId);
  } catch {
    availableWorkflows.value = [];
  }
}

let unsubDismissOverlays: (() => void) | null = null;

onMounted(() => {
  unsubDismissOverlays = onDismissOverlays(() => {
    isFinalOutputExpanded.value = false;
  });
  workflowStore.setDebugPanelHeight(panelHeight.value);
  setupSpeechRecognition();
  void loadAiCredentials();
  void loadAllCredentialsForSanitize();
  void loadDataTablesForSanitize();
  loadAvailableWorkflows();
  window.addEventListener("keydown", handleDebugPanelWindowKeyDown, true);
  window.addEventListener("keydown", handleDownloadDialogKeyDown, true);
});

onUnmounted(() => {
  yoloLoop.abandon();
  unsubDismissOverlays?.();
  unsubDismissOverlays = null;
  window.removeEventListener("keydown", handleDebugPanelWindowKeyDown, true);
  window.removeEventListener("keydown", handleDownloadDialogKeyDown, true);
  clearNodeResultScrollFlashTimers();
  if (isResizing.value) {
    isResizing.value = false;
    workflowStore.setDebugPanelHeight(panelHeight.value);
  }
});

function toggleAiPanel(): void {
  if (aiPanelOpen.value) {
    aiPanelOpen.value = false;
    return;
  }
  openAiPanel();
}

function openAiPanel(): void {
  aiPanelOpen.value = true;
  if (aiCredentials.value.length === 0) {
    void loadAiCredentials();
  }
  void loadAllCredentialsForSanitize();
  void loadDataTablesForSanitize();
  nextTick(() => {
    aiTextareaRef.value?.focus();
  });
}

watch(
  () => props.openAi,
  (open) => {
    if (open && !aiPanelOpen.value) openAiPanel();
  },
  { immediate: true },
);

watch(aiPanelOpen, (open) => {
  // The panel opens at its latest message.
  if (open) void followAiMessages(true);
  if (!open) workflowStore.focusAssistantOnNode(null);
  if (!open && props.aiOnly) emit("ai-close");
});

const aiFocusNodeResult = computed<NodeResult | null>(() => {
  const node = workflowStore.aiFocusNode;
  if (!node) return null;
  return getLatestNodeResultForNode(
    executionResult.value ? executionResult.value.node_results : nodeResults.value,
    node.id,
  );
});

watch(
  () => workflowStore.aiFocusRequest,
  () => {
    if (!workflowStore.aiFocusNodeId) return;
    nodeFocusMessageCount.value = aiMessages.value.length;
    selectedNodeQuickAction.value = null;
    if (!yoloLoopActive.value) canvasMode.value = "agent";
    openAiPanel();
  },
);

/** Message count when the node was focused; the quick actions go away once a message is sent. */
const nodeFocusMessageCount = ref(0);
const showNodeQuickActions = computed<boolean>(() =>
  Boolean(workflowStore.aiFocusNode)
    && aiMessages.value.length <= nodeFocusMessageCount.value
    && !aiInputMessage.value.trim() && !aiStreaming.value && !yoloLoopActive.value,
);

watch(showNodeQuickActions, (show) => {
  if (show) void followAiMessages();
});

const selectedNodeQuickAction = ref<NodeEditActionId | null>(null);

function applyNodeEditQuickAction(action: NodeEditQuickAction): void {
  selectedNodeQuickAction.value = action.id;
  if (action.id !== "other" && !yoloLoopActive.value) canvasMode.value = "agent";
  aiInputMessage.value = action.prefill;
  nextTick(() => {
    const textarea = aiTextareaRef.value;
    if (!textarea) return;
    textarea.focus();
    textarea.setSelectionRange(textarea.value.length, textarea.value.length);
  });
}

/** Send a failed node to the assistant in Agent mode, which changes the workflow to fix it. */
function fixErrorWithAi(result: {
  node_label: string;
  node_type: string;
  error: string | null;
}): void {
  aiPanelOpen.value = true;
  canvasMode.value = "agent";
  // The cause may sit in another node, so an earlier focus on one node must not limit the fix.
  workflowStore.focusAssistantOnNode(null);
  if (aiCredentials.value.length === 0) {
    void loadAiCredentials();
  }
  void loadAllCredentialsForSanitize();
  aiInputMessage.value = `Fix this error in the workflow:\n\nNode: ${result.node_label} (${result.node_type})\nError: ${result.error}`;
  nextTick(() => {
    void sendAiMessage();
  });
}

/** A sub-workflow's nodes run too, but only this workflow's are on the canvas. */
function isOnCanvas(nodeId: string): boolean {
  return workflowStore.nodes.some((node) => node.id === nodeId);
}

function normalizeAgentToolParameters(nodes: WorkflowNode[]): void {
  for (const node of nodes) {
    const tools = node.data?.tools;
    if (!Array.isArray(tools)) continue;
    for (const tool of tools) {
      const params = tool.parameters;
      if (params != null && typeof params === "object") {
        try {
          (tool as { parameters: string }).parameters = JSON.stringify(params);
        } catch {
          (tool as { parameters: string }).parameters = '{"type":"object","properties":{},"required":[]}';
        }
      }
    }
  }
}

function tryParseWorkflowJson(raw: string): { nodes: WorkflowNode[]; edges: WorkflowEdge[] } | null {
  function validate(parsed: unknown): { nodes: WorkflowNode[]; edges: WorkflowEdge[] } | null {
    if (parsed && typeof parsed === "object" && "nodes" in parsed && Array.isArray((parsed as { nodes: unknown }).nodes)) {
      const p = parsed as { nodes: WorkflowNode[]; edges?: WorkflowEdge[] };
      const nodes = p.nodes;
      const edges = p.edges || [];
      normalizeAgentToolParameters(nodes);
      return { nodes, edges };
    }
    return null;
  }

  try {
    const parsed = JSON.parse(raw);
    return validate(parsed);
  } catch {
    // Try fixing common LLM JSON errors (trailing commas)
    const fixed = raw.replace(/,(\s*[}\]])/g, "$1");
    try {
      const parsed = JSON.parse(fixed);
      return validate(parsed);
    } catch {
      // Use jsonrepair for malformed JSON (unescaped quotes, bad escapes, etc.)
      try {
        const repaired = jsonrepair(raw);
        const parsed = JSON.parse(repaired);
        return validate(parsed);
      } catch {
        // ignore
      }
    }
  }
  return null;
}

function extractWorkflowJson(content: string): { nodes: WorkflowNode[]; edges: WorkflowEdge[] } | null {
  const jsonStart = content.indexOf("```json");
  if (jsonStart === -1) return null;

  const afterJson = content.slice(jsonStart + 7);
  const firstNewline = afterJson.search(/\n/);
  const bodyStart = firstNewline >= 0 ? firstNewline + 1 : 0;
  const body = afterJson.slice(bodyStart);

  const backtickPositions: number[] = [];
  let pos = 0;
  while ((pos = body.indexOf("```", pos)) >= 0) {
    backtickPositions.push(pos);
    pos += 3;
  }

  let best: { result: { nodes: WorkflowNode[]; edges: WorkflowEdge[] }; totalTools: number } | null = null;
  for (let i = 0; i < backtickPositions.length; i++) {
    const raw = body.slice(0, backtickPositions[i]).trim();
    const result = tryParseWorkflowJson(raw);
    if (result) {
      const totalTools = result.nodes
        .filter((n) => n.type === "agent")
        .reduce((sum, n) => sum + ((n.data?.tools as unknown[] | undefined)?.length ?? 0), 0);
      if (!best || totalTools >= best.totalTools) {
        best = { result, totalTools };
      }
    }
  }

  if (!best) {
    const raw = body.trim();
    const result = tryParseWorkflowJson(raw);
    if (result) best = { result, totalTools: 0 };
  }

  if (best) return best.result;
  return null;
}

interface SendAiMessageOptions {
  /** Set when the YOLO loop sends a run report instead of the user typing. */
  report?: { label: string };
}

interface StreamAssistantReplyOptions {
  useYolo: boolean;
  idSuffix?: string;
}

function lastAssistantMessage(): ChatMessage | null {
  const last = aiMessages.value[aiMessages.value.length - 1];
  return last?.role === "assistant" ? last : null;
}

async function sendAiMessage(
  overrideText?: string,
  options: SendAiMessageOptions = {},
): Promise<void> {
  // Annotations go with what the user types, not with card answers or run reports.
  const typed = overrideText === undefined;
  const message = appendChatAnnotations(
    (overrideText ?? aiInputMessage.value).trim(),
    typed ? aiAnnotations.value : [],
  );
  if (typed && aiFilesLoading.value) return;
  const attachments = typed ? aiFilePayloads.value : [];
  if (!message && attachments.length === 0) return;
  if (!selectedCredentialId.value || !selectedModel.value) return;
  if (aiStreaming.value) return;
  if (typed) {
    aiAnnotations.value = [];
    clearAiFiles();
  }

  const userMessage: ChatMessage = {
    id: `msg_${Date.now()}`,
    role: "user",
    content: message,
    ...(attachments.length > 0 ? { attachments } : {}),
  };
  if (options.report) {
    userMessage.kind = "yolo-report";
    userMessage.yoloReportLabel = options.report.label;
  } else {
    aiInputMessage.value = "";
  }
  aiMessages.value.push(userMessage);
  // The user's own message goes to the end from anywhere; a run report leaves a reader in place.
  void followAiMessages(!options.report);

  const useYolo =
    options.report !== undefined || (canvasMode.value === "agent" && yoloMode.value);
  if (useYolo && !options.report) yoloLoop.begin();
  streamAssistantReply(userMessage, { useYolo });
}

function handleClarifySubmit(msg: ChatMessage, answers: ClarifyAnswer[]): void {
  if (!msg.clarify || msg.clarifyAnswered) return;
  msg.clarifyAnswered = true;
  const serialized = serializeAnswers(msg.clarify, answers);
  void sendAiMessage(serialized);
}

function stopAiStreaming(): void {
  const message = lastAssistantMessage();
  if (message && streamingYoloText.value !== null) message.content = streamingYoloText.value;
  closeRunningSteps(message?.fileSteps, "cancelled");
  if (aiAbortController.value) {
    aiAbortController.value.abort();
    aiAbortController.value = null;
  }
  aiStreaming.value = false;
  void yoloLoop.stop(message ?? undefined);
}

function stopYoloFromCard(msg: ChatMessage): void {
  void yoloLoop.stop(msg);
}

function retryMessage(failedMessageId: string): void {
  if (aiStreaming.value) return;

  const failedMsgIndex = aiMessages.value.findIndex((m) => m.id === failedMessageId);
  if (failedMsgIndex === -1) return;

  let userMessageIndex = failedMsgIndex - 1;
  while (userMessageIndex >= 0 && aiMessages.value[userMessageIndex].role !== "user") {
    userMessageIndex--;
  }

  if (userMessageIndex < 0) return;

  const userMessage = aiMessages.value[userMessageIndex];
  const useYolo = canvasMode.value === "agent" && yoloMode.value;
  if (useYolo) yoloLoop.begin();
  streamAssistantReply(userMessage, { useYolo, idSuffix: "_retry" });
}

function streamAssistantReply(request: ChatMessage, options: StreamAssistantReplyOptions): void {
  const isAskMode = canvasMode.value === "ask";
  const focusNodeId = workflowStore.aiFocusNodeId ?? undefined;
  aiMessages.value.push({
    id: `msg_${Date.now()}_assistant${options.idSuffix ?? ""}`,
    role: "assistant",
    content: "",
    nodeEditTargetId: isAskMode ? undefined : focusNodeId,
  });

  aiStreaming.value = true;
  const controller = new AbortController();
  aiAbortController.value = controller;

  const historyForRequest = conversationHistory.value.slice(0, -2);

  aiApi.assistantStream(
    {
      credentialId: selectedCredentialId.value,
      model: selectedModel.value,
      message: request.content,
      attachments: request.attachments,
      currentWorkflow: currentWorkflowContext.value,
      conversationHistory: historyForRequest,
      conversationId: aiConversationId.value,
      availableWorkflows: availableWorkflows.value.map((wf) => ({
        id: wf.id,
        name: wf.name,
        description: wf.description,
        input_fields: wf.input_fields,
        output_node: wf.output_node,
      })),
      askMode: isAskMode,
      executionLog: getExecutionLogForAssistantRequest(),
      yoloMode: options.useYolo,
      targetNodeId: focusNodeId,
      targetNodeDoc: workflowStore.aiFocusNode ? NODE_DOC_SLUGS[workflowStore.aiFocusNode.type] : undefined,
    },
    (text) => {
      if (controller.signal.aborted) return;
      const lastMsg = lastAssistantMessage();
      if (lastMsg) {
        lastMsg.content += text;
      }
    },
    () => {
      if (controller.signal.aborted) return;
      aiStreaming.value = false;
      aiAbortController.value = null;
      const lastMsg = lastAssistantMessage();
      if (!lastMsg) return;
      if (options.useYolo) {
        handleYoloResponse(lastMsg);
        return;
      }
      handleBuilderResponse(lastMsg, isAskMode);
    },
    (error) => {
      if (controller.signal.aborted) return;
      aiStreaming.value = false;
      aiAbortController.value = null;
      const lastMsg = lastAssistantMessage();
      if (lastMsg) {
        lastMsg.content = `Error: ${error.message}`;
        closeRunningSteps(lastMsg.fileSteps, "error");
      }
      if (options.useYolo) yoloLoop.abandon();
    },
    controller.signal,
    toolStepHandlers(),
  );
}

function handleBuilderResponse(msg: ChatMessage, isAskMode: boolean): void {
  const clarify = extractClarifyBlock(msg.content);
  if (clarify) {
    msg.clarify = clarify;
    msg.hasParseError = false;
    return;
  }
  if (isAskMode) return;

  const workflowJson = extractReplyWorkflowJson(msg);
  if (workflowJson) {
    msg.workflowJson = workflowJson;
    msg.hasParseError = false;
    playSuccessSound();
    setTimeout(() => {
      applyWorkflowChanges(true);
    }, 300);
  } else {
    // An answer in words, to a question about the workflow, is not a failed build.
    msg.hasParseError = msg.nodeEditTargetId
      ? msg.content.trim().length > 0 && !isNodeEditExplanation(msg)
      : holdsWorkflow(msg.content);
  }
}

/** The canvas with a reply's change blocks; null when it has none or they do not fit. */
function applyReplyPatch(msg: ChatMessage): { nodes: WorkflowNode[]; edges: WorkflowEdge[] } | null {
  const context = currentWorkflowContext.value;
  // The blocks refer to the workflow as the assistant was shown it.
  const reply = readPatchReply(msg.content, {
    name: context?.name ?? "",
    description: context?.description ?? "",
    nodes: context?.nodes ?? [],
    edges: context?.edges ?? [],
  });
  msg.workflowPatch = reply?.result ?? undefined;
  msg.patchError = reply?.error ?? undefined;
  if (!reply?.result) return null;
  const { nodes, edges } = reply.result;
  normalizeAgentToolParameters(nodes);
  return { nodes, edges };
}

/** A reply's workflow, or null when a node-edit reply does not edit its node. */
function extractReplyWorkflowJson(msg: ChatMessage): { nodes: WorkflowNode[]; edges: WorkflowEdge[] } | null {
  const patched = applyReplyPatch(msg);
  if (msg.patchError) return null;
  const workflowJson = patched ?? extractWorkflowJson(msg.content);
  if (!workflowJson || !msg.nodeEditTargetId) return workflowJson;
  if (msg.workflowPatch && !msg.workflowPatch.changedNodeIds.has(msg.nodeEditTargetId)) return null;
  const target = workflowStore.nodes.find((node) => node.id === msg.nodeEditTargetId);
  return target && pickEditedNode(workflowJson.nodes, target) ? workflowJson : null;
}

/** A node-edit reply without JSON explains why the change does not fit in the node. */
function isNodeEditExplanation(msg: ChatMessage): boolean {
  return Boolean(msg.nodeEditTargetId) && !msg.patchError && !msg.content.includes("```json");
}

let yoloPatchRetries = 0;

function handleYoloResponse(msg: ChatMessage): void {
  const clarify = extractClarifyBlock(msg.content);
  if (clarify) msg.clarify = clarify;
  const workflowJson = clarify ? null : extractReplyWorkflowJson(msg);
  if (workflowJson) msg.workflowJson = workflowJson;
  if (msg.patchError && yoloPatchRetries < MAX_YOLO_PATCH_RETRIES) {
    yoloPatchRetries += 1;
    void sendAiMessage(buildYoloPatchReport(msg.patchError), {
      report: { label: "The changes did not fit the workflow · asked for a correction" },
    });
    return;
  }
  yoloPatchRetries = 0;
  // A run block next to changes that did not fit would test the workflow without them.
  const directive = msg.patchError ? null : extractYoloDirective(msg.content);
  msg.hasParseError =
    !clarify && !workflowJson && !directive && msg.content.trim().length > 0
    && !isNodeEditExplanation(msg);
  void yoloLoop.handleAssistantResponse(msg, {
    hasClarify: clarify !== null,
    hasWorkflowJson: workflowJson !== null,
    directive,
  });
}

/** Reading a file is a step in every mode; the other tools exist only in YOLO mode. */
function toolStepHandlers(): AssistantStreamHandlers {
  return {
    onToolStart: (event) => {
      const msg = lastAssistantMessage();
      if (!msg) return;
      const list = isFileTool(event.name) ? "fileSteps" : "yoloSteps";
      if (!msg[list]) msg[list] = [];
      applyYoloToolStart(msg[list], event);
    },
    onToolEnd: (event) => {
      const msg = lastAssistantMessage();
      if (!msg) return;
      applyYoloToolEnd([...(msg.fileSteps ?? []), ...(msg.yoloSteps ?? [])], event);
    },
  };
}

function readYoloInputs(): YoloInputState {
  const fields = workflowStore.allInputFields;
  return {
    mode: workflowStore.webhookBodyMode === "generic" ? "generic" : "legacy",
    fieldKeys: fields.map((field) => field.key),
    fieldDefaults: Object.fromEntries(fields.map((field) => [field.key, field.defaultValue])),
    values: { ...workflowStore.runInputValues },
    json: workflowStore.runInputJson,
  };
}

function writeYoloInputs(draft: YoloInputDraft): void {
  if (draft.mode === "generic") {
    workflowStore.runInputJson = draft.json;
    return;
  }
  for (const [key, value] of Object.entries(draft.values)) {
    workflowStore.runInputValues[key] = value;
  }
  workflowStore.resetRunInputJsonFromMode();
}


function tidyUpNodes(): void {
  const nodes = workflowStore.nodes;
  const edges = workflowStore.edges;

  if (nodes.length === 0) return;

  const stickyNodeIds = new Set(nodes.filter((n) => n.type === "sticky").map((n) => n.id));
  const layoutNodes = nodes.filter((n) => !stickyNodeIds.has(n.id));
  const layoutEdges = edges.filter(
    (e) => !stickyNodeIds.has(e.source) && !stickyNodeIds.has(e.target),
  );

  if (layoutNodes.length === 0) return;

  const subAgentNodeIds = new Set<string>();
  const orchestratorToSubAgents = new Map<string, string[]>();
  layoutNodes.forEach((n) => {
    if (
      n.type === "agent" &&
      n.data?.isOrchestrator &&
      (n.data?.subAgentLabels as string[] | undefined)?.length
    ) {
      const labels = n.data.subAgentLabels as string[];
      const subIds: string[] = [];
      labels.forEach((label) => {
        const subNode = layoutNodes.find(
          (n2) => n2.type === "agent" && n2.data?.label === label
        );
        if (subNode) {
          subAgentNodeIds.add(subNode.id);
          subIds.push(subNode.id);
        }
      });
      orchestratorToSubAgents.set(n.id, subIds);
    }
  });

  const inDegree = new Map<string, number>();
  const outEdges = new Map<string, { target: string; sourceHandle?: string }[]>();

  layoutNodes.forEach(n => {
    inDegree.set(n.id, 0);
    outEdges.set(n.id, []);
  });

  const forwardEdges = layoutEdges.filter(e => e.targetHandle !== "loop");

  forwardEdges.forEach(e => {
    inDegree.set(e.target, (inDegree.get(e.target) || 0) + 1);
    outEdges.get(e.source)?.push({ target: e.target, sourceHandle: e.sourceHandle });
  });

  const levels: string[][] = [];
  const visited = new Set<string>();
  const nodeSourceHandle = new Map<string, string | undefined>();

  let currentLevel = layoutNodes.filter(n => inDegree.get(n.id) === 0).map(n => n.id);

  while (currentLevel.length > 0) {
    levels.push(currentLevel);
    currentLevel.forEach(id => visited.add(id));

    const nextLevel: string[] = [];
    currentLevel.forEach(nodeId => {
      outEdges.get(nodeId)?.forEach(({ target: targetId, sourceHandle }) => {
        if (!visited.has(targetId) && !nextLevel.includes(targetId)) {
          const allInputsVisited = forwardEdges
            .filter(e => e.target === targetId)
            .every(e => visited.has(e.source));
          if (allInputsVisited) {
            nextLevel.push(targetId);
            nodeSourceHandle.set(targetId, sourceHandle);
          }
        }
      });
    });

    nextLevel.sort((a, b) => {
      const handleA = nodeSourceHandle.get(a);
      const handleB = nodeSourceHandle.get(b);

      const getOrder = (handle: string | undefined): number => {
        if (!handle) return 0;
        if (handle === "output") return 0;
        if (handle === "batchStatus") return 1;
        if (handle === "true") return 0;
        if (handle === "false") return 1;
        if (handle === "hitl" || handle === "question") return 1;
        if (handle === "error") return 2;
        if (handle === "loop") return 0;
        if (handle === "done") return 1;
        if (handle === "default") return 999;
        if (handle.startsWith("case-")) {
          const index = parseInt(handle.split("-")[1] || "", 10);
          if (!Number.isNaN(index)) return index;
        }
        return 100;
      };

      return getOrder(handleA) - getOrder(handleB);
    });

    currentLevel = nextLevel;
  }

  layoutNodes.filter(n => !visited.has(n.id)).forEach(n => {
    levels.push([n.id]);
    visited.add(n.id);
  });

  const NODE_WIDTH = 200;
  const NODE_HEIGHT = 80;
  const HORIZONTAL_GAP = 100;
  const VERTICAL_GAP = 60;
  const LOOP_BRANCH_OFFSET = 200;
  const DONE_BRANCH_OFFSET = 50;
  const BATCH_LLM_INTER_COLUMN_EXTRA = 80;
  const START_X = 50;
  const START_Y = 200;
  const STRIDE = NODE_HEIGHT + VERTICAL_GAP;
  const SUB_AGENT_TOOL_HANDLE_RATIO = 0.75;
  const SUB_AGENT_WITH_TOOLS_STRIDES = 3;
  const measuredNodeSizes = buildMeasuredNodeSizeMap(getNodes.value);
  const layoutNodeById = new Map(layoutNodes.map((node) => [node.id, node]));
  const getNodeWidth = (nodeId: string): number => {
    const node = layoutNodeById.get(nodeId);
    if (node === undefined) return NODE_WIDTH;
    return getWorkflowNodeLayoutSize(node, measuredNodeSizes, {
      isSubAgent: subAgentNodeIds.has(nodeId),
    }).width;
  };
  const getLevelWidth = (level: string[]): number => {
    const placedNodeIds = level.filter((nodeId) => !subAgentNodeIds.has(nodeId));
    if (placedNodeIds.length === 0) return NODE_WIDTH;
    return Math.max(...placedNodeIds.map((nodeId) => getNodeWidth(nodeId)));
  };

  const loopBranchNodes = new Set<string>();
  const doneBranchNodes = new Set<string>();
  const loopNodeIds = layoutNodes.filter(n => n.type === "loop").map(n => n.id);

  loopNodeIds.forEach(loopId => {
    const loopOutEdges = forwardEdges.filter(e => e.source === loopId && e.sourceHandle === "loop");
    const toVisit = loopOutEdges.map(e => e.target);

    while (toVisit.length > 0) {
      const nodeId = toVisit.shift()!;
      if (loopBranchNodes.has(nodeId) || nodeId === loopId) continue;
      loopBranchNodes.add(nodeId);

      const childEdges = forwardEdges.filter(e => e.source === nodeId);
      childEdges.forEach(e => {
        if (!loopBranchNodes.has(e.target) && e.target !== loopId) {
          toVisit.push(e.target);
        }
      });
    }

    const doneOutEdges = forwardEdges.filter(e => e.source === loopId && e.sourceHandle === "done");
    const doneToVisit = doneOutEdges.map(e => e.target);

    while (doneToVisit.length > 0) {
      const nodeId = doneToVisit.shift()!;
      if (doneBranchNodes.has(nodeId) || loopBranchNodes.has(nodeId)) continue;
      doneBranchNodes.add(nodeId);

      const childEdges = forwardEdges.filter(e => e.source === nodeId);
      childEdges.forEach(e => {
        if (!doneBranchNodes.has(e.target) && !loopBranchNodes.has(e.target)) {
          doneToVisit.push(e.target);
        }
      });
    }
  });

  const nodePositions = new Map<string, { x: number; y: number }>();
  const toolNodeAgentMap = new Map<string, string>();
  layoutEdges
    .filter((edge) => edge.targetHandle === "tool-input")
    .forEach((edge) => toolNodeAgentMap.set(edge.source, edge.target));

  const agentToolNodes = new Map<string, string[]>();
  toolNodeAgentMap.forEach((agentId, toolNodeId) => {
    const list = agentToolNodes.get(agentId) ?? [];
    list.push(toolNodeId);
    agentToolNodes.set(agentId, list);
  });

  const columnX: number[] = [START_X];
  for (let k = 1; k < levels.length; k++) {
    const prevHasBatchLlm = levels[k - 1].some((id) => {
      const n = layoutNodes.find((nn) => nn.id === id);
      return n?.type === "llm" && n.data?.batchModeEnabled === true;
    });
    const extra = prevHasBatchLlm ? BATCH_LLM_INTER_COLUMN_EXTRA : 0;
    columnX.push(columnX[k - 1] + getLevelWidth(levels[k - 1]) + HORIZONTAL_GAP + extra);
  }

  levels.forEach((level, levelIndex) => {
    const mainNodes = level.filter(
      id => !loopBranchNodes.has(id) && !doneBranchNodes.has(id) && !subAgentNodeIds.has(id)
    );
    const loopNodes = level.filter(id => loopBranchNodes.has(id) && !subAgentNodeIds.has(id));
    const doneNodes = level.filter(id => doneBranchNodes.has(id) && !subAgentNodeIds.has(id));

    const x = columnX[levelIndex] ?? START_X;
    const firstMainY = START_Y;

    loopNodes.forEach((nodeId, nodeIndex) => {
      const y = START_Y - LOOP_BRANCH_OFFSET + nodeIndex * STRIDE;
      nodePositions.set(nodeId, { x, y });
      workflowStore.updateNodePosition(nodeId, { x, y });
    });

    mainNodes.forEach((nodeId, nodeIndex) => {
      const y = firstMainY + nodeIndex * STRIDE;
      nodePositions.set(nodeId, { x, y });
      workflowStore.updateNodePosition(nodeId, { x, y });
    });

    doneNodes.forEach((nodeId, nodeIndex) => {
      const y = START_Y + DONE_BRANCH_OFFSET + nodeIndex * STRIDE;
      nodePositions.set(nodeId, { x, y });
      workflowStore.updateNodePosition(nodeId, { x, y });
    });
  });

  layoutNodes.forEach((node) => {
    const nodeId = node.id;
    if (subAgentNodeIds.has(nodeId)) return;
    if (node.type !== "llm" || !node.data?.batchModeEnabled) return;

    const childTargets = [
      ...new Set(forwardEdges.filter((e) => e.source === nodeId).map((e) => e.target)),
    ];
    if (childTargets.length < 1) return;

    const ys: number[] = [];
    for (const cid of childTargets) {
      const p = nodePositions.get(cid);
      if (p !== undefined) ys.push(p.y);
    }
    if (childTargets.length === 1 && ys.length === 1) {
      ys.push(ys[0] + STRIDE);
    }
    if (ys.length < 2) return;

    const newY = (Math.min(...ys) + Math.max(...ys)) / 2;
    const pos = nodePositions.get(nodeId);
    if (pos === undefined) return;
    pos.y = newY;
    workflowStore.updateNodePosition(nodeId, { x: pos.x, y: newY });
  });

  orchestratorToSubAgents.forEach((subIds, orchId) => {
    const pos = nodePositions.get(orchId);
    if (!pos) return;
    const hasSubAgentTools = subIds.some(
      (subId) => (agentToolNodes.get(subId)?.length ?? 0) > 0,
    );
    const subY = pos.y + STRIDE * (hasSubAgentTools ? SUB_AGENT_WITH_TOOLS_STRIDES : 1);
    const orchCenterX = pos.x + getNodeWidth(orchId) / 2;
    const subWidths = subIds.map((subId) => getNodeWidth(subId));
    const totalSubWidth = subWidths.reduce((sum, width) => sum + width, 0)
      + (subIds.length - 1) * HORIZONTAL_GAP;
    const startX = orchCenterX - totalSubWidth / 2;
    let nextX = startX;
    subIds.forEach((subId, index) => {
      const x = nextX;
      nextX += (subWidths[index] ?? NODE_WIDTH) + HORIZONTAL_GAP;
      nodePositions.set(subId, { x, y: subY });
      workflowStore.updateNodePosition(subId, { x, y: subY });
    });
  });

  agentToolNodes.forEach((toolIds, agentId) => {
    const agentPos = nodePositions.get(agentId);
    if (!agentPos) return;
    const agentWidth = getNodeWidth(agentId);
    const toolWidths = toolIds.map((id) => getNodeWidth(id));
    const isSubAgent = subAgentNodeIds.has(agentId);

    if (isSubAgent) {
      const totalWidth = toolWidths.reduce((sum, width) => sum + width, 0)
        + (toolIds.length - 1) * HORIZONTAL_GAP;
      const toolInputX = agentPos.x + agentWidth * SUB_AGENT_TOOL_HANDLE_RATIO;
      let nextX = toolInputX - totalWidth / 2;
      const toolY = agentPos.y - STRIDE;
      toolIds.forEach((toolId, index) => {
        const x = nextX;
        nextX += (toolWidths[index] ?? NODE_WIDTH) + HORIZONTAL_GAP;
        nodePositions.set(toolId, { x, y: toolY });
        workflowStore.updateNodePosition(toolId, { x, y: toolY });
      });
      return;
    }

    const totalWidth = toolWidths.reduce((sum, width) => sum + width, 0)
      + (toolIds.length - 1) * HORIZONTAL_GAP;
    const agentCenterX = agentPos.x + agentWidth / 2;
    let nextX = agentCenterX - totalWidth / 2;
    const toolY = agentPos.y - STRIDE;
    toolIds.forEach((toolId, index) => {
      const x = nextX;
      nextX += (toolWidths[index] ?? NODE_WIDTH) + HORIZONTAL_GAP;
      nodePositions.set(toolId, { x, y: toolY });
      workflowStore.updateNodePosition(toolId, { x, y: toolY });
    });
  });

  void nextTick(() => {
    updateNodeInternals(nodes.map((n) => n.id));
    setTimeout(() => fitView({ padding: 0.2 }), 100);
  });
}

const PLACEHOLDER_CREDENTIAL_PATTERNS = [
  "YOUR_CREDENTIAL_ID",
  "credential-uuid",
  "llm-credential-uuid",
  "slack-credential-uuid",
  "telegram-credential-uuid",
  "imap-credential-uuid",
  "smtp-credential-uuid",
  "redis-credential-uuid",
  "grist-credential-uuid",
  "rabbitmq-credential-uuid",
  "flaresolverr-cred-id",
  "openai-cred-id",
];

function isPlaceholderOrInvalidCredential(credentialId: string | undefined): boolean {
  if (!credentialId || credentialId.trim() === "") return true;
  const lower = credentialId.toLowerCase();
  if (PLACEHOLDER_CREDENTIAL_PATTERNS.some((p) => lower.includes(p.toLowerCase()))) return true;
  const match = aiCredentials.value.find((c) => c.id === credentialId);
  if (!match) return true;
  return false;
}

/**
 * Clear AI-generated credentialId when unknown or a placeholder; owned and shared credentials are kept.
 */
function shouldClearIntegrationCredentialId(credentialId: string | undefined): boolean {
  if (!credentialId || credentialId.trim() === "") return false;
  const lower = credentialId.toLowerCase();
  if (PLACEHOLDER_CREDENTIAL_PATTERNS.some((p) => lower.includes(p.toLowerCase()))) return true;
  const match = allCredentialsForSanitize.value.find((c) => c.id === credentialId);
  if (!match) return true;
  return false;
}

/** Credential and data table ids on an AI-generated node, both limited to what the user can use. */
function sanitizeGeneratedNodeIds(node: WorkflowNode): WorkflowNode {
  return sanitizeGeneratedDataTableFields(
    sanitizeIntegrationCredentialFields(node),
    withCreatedDataTables(dataTablesForSanitize.value, createdDataTables.value),
    findMatchingExistingNode(node),
  );
}

function sanitizeIntegrationCredentialFields(node: WorkflowNode): WorkflowNode {
  const sanitized = sanitizeGeneratedCredentialFields(
    node,
    allCredentialsForSanitize.value,
    findMatchingExistingNode(node),
  );
  if (sanitized.type !== "playwright") {
    return sanitized;
  }
  const data = { ...sanitized.data };
  const sanitizePlaywrightSteps = (
    steps: PlaywrightStep[] | undefined,
  ): PlaywrightStep[] | undefined => {
    if (!Array.isArray(steps)) return steps;
    return steps.map((step) => {
      const s = step as { action?: string; credentialId?: string; model?: string };
      if (
        s.action === "aiStep" &&
        s.credentialId &&
        shouldClearIntegrationCredentialId(s.credentialId)
      ) {
        return { ...step, credentialId: "", model: "" };
      }
      return step;
    });
  };
  data.playwrightSteps = sanitizePlaywrightSteps(data.playwrightSteps);
  data.playwrightAuthFallbackSteps = sanitizePlaywrightSteps(data.playwrightAuthFallbackSteps);
  return { ...sanitized, data };
}

function isPlaceholderOrInvalidModel(modelId: string | undefined): boolean {
  if (!modelId || modelId.trim() === "") return true;
  return !aiModels.value.some((m) => m.id === modelId);
}

function isMarkdownSkillFile(file: AgentSkillFile): boolean {
  return file.path.toLowerCase().endsWith(".md");
}

function findMatchingExistingNode(node: WorkflowNode): WorkflowNode | undefined {
  const byId = workflowStore.nodes.find(
    (existingNode) => existingNode.type === node.type && existingNode.id === node.id,
  );
  if (byId) {
    return byId;
  }

  const label = node.data?.label;
  if (!label || typeof label !== "string") {
    return undefined;
  }

  return workflowStore.nodes.find(
    (existingNode) => existingNode.type === node.type && existingNode.data?.label === label,
  );
}

function findMatchingExistingSkill(
  skill: AgentSkill,
  existingSkills: AgentSkill[],
): AgentSkill | undefined {
  if (skill.id) {
    const byId = existingSkills.find((existingSkill) => existingSkill.id === skill.id);
    if (byId) {
      return byId;
    }
  }

  if (skill.name) {
    return existingSkills.find((existingSkill) => existingSkill.name === skill.name);
  }

  return undefined;
}

function preserveAgentSkillFiles(node: WorkflowNode): WorkflowNode {
  if (node.type !== "agent") {
    return node;
  }

  const existingNode = findMatchingExistingNode(node);
  if (!existingNode || existingNode.type !== "agent") {
    return node;
  }

  const existingSkills = existingNode.data?.skills;
  if (!existingSkills || existingSkills.length === 0) {
    return node;
  }

  const data = { ...node.data };
  if (data.skills === undefined) {
    data.skills = existingSkills;
    return { ...node, data };
  }

  const mergedSkills = data.skills.map((skill: AgentSkill) => {
    const existingSkill = findMatchingExistingSkill(skill, existingSkills);
    if (!existingSkill?.files || existingSkill.files.length === 0) {
      return skill;
    }

    const preservedFiles = existingSkill.files.filter((file) => !isMarkdownSkillFile(file));
    if (preservedFiles.length === 0) {
      return skill;
    }

    const nextFiles = [...(skill.files ?? [])];
    const seenPaths = new Set(nextFiles.map((file) => file.path));
    preservedFiles.forEach((file) => {
      if (!seenPaths.has(file.path)) {
        nextFiles.push(file);
      }
    });

    return {
      ...skill,
      files: nextFiles,
    };
  });

  data.skills = mergedSkills;
  return { ...node, data };
}

function applyWorkflowChanges(showMessage = true): void {
  if (!lastWorkflowJson.value) return;
  const nodeEditTargetId = aiMessages.value[aiMessages.value.length - 1]?.nodeEditTargetId;
  if (nodeEditTargetId) {
    const label = applyNodeEdit(nodeEditTargetId, lastWorkflowJson.value);
    if (showMessage && label) {
      aiMessages.value.push({
        id: `msg_${Date.now()}_system`,
        role: "assistant",
        content: `Node "${label}" updated. The rest of the workflow is unchanged.`,
      });
    }
    return;
  }
  const patch = aiMessages.value[aiMessages.value.length - 1]?.workflowPatch;
  applyWorkflowJson(lastWorkflowJson.value, patch);

  if (showMessage) {
    aiMessages.value.push({
      id: `msg_${Date.now()}_system`,
      role: "assistant",
      content: patch ? describeWorkflowPatch(patch) : "Workflow applied and tidied up!",
    });
  }

  // Edits inside nodes keep the layout the user made.
  if (patch && !patch.structureChanged) return;
  setTimeout(() => {
    tidyUpNodes();
  }, 100);
}

/** An AI-generated node limited to credentials, models and tables the user can use. */
function sanitizeGeneratedNode(node: WorkflowNode): WorkflowNode {
  const mergedNode = preserveAgentSkillFiles(node);
  if (mergedNode.type !== "llm" && mergedNode.type !== "agent") {
    return sanitizeGeneratedNodeIds(mergedNode);
  }

  const effectiveCredentialId = selectedCredentialId.value;
  const effectiveModel = selectedModel.value;
  const existingNode = findMatchingExistingNode(mergedNode);
  const data = { ...mergedNode.data };
  const credId = data.credentialId as string | undefined;
  const model = data.model as string | undefined;

  if (isPlaceholderOrInvalidCredential(credId)) {
    data.credentialId = effectiveCredentialId || "";
    if (!effectiveCredentialId) {
      data.model = "";
    }
  }
  if (isPlaceholderOrInvalidModel(model)) {
    data.model = existingNode?.data?.model || effectiveModel || "";
  }

  const fb = data.fallbackCredentialId as string | undefined;
  if (fb && fb !== existingNode?.data?.fallbackCredentialId && shouldClearIntegrationCredentialId(fb)) {
    data.fallbackCredentialId = "";
    data.fallbackModel = "";
  }
  const gr = data.guardrailCredentialId as string | undefined;
  if (gr && gr !== existingNode?.data?.guardrailCredentialId && shouldClearIntegrationCredentialId(gr)) {
    data.guardrailCredentialId = "";
    data.guardrailModel = "";
  }

  return sanitizeGeneratedNodeIds({ ...mergedNode, data });
}

/** Writes a node-edit reply onto its node only and returns the node's label, or null when nothing applied. */
function applyNodeEdit(
  targetId: string,
  workflowJson: { nodes: WorkflowNode[]; edges: WorkflowEdge[] },
): string | null {
  const target = workflowStore.nodes.find((node) => node.id === targetId);
  const edited = target ? pickEditedNode(workflowJson.nodes, target) : null;
  if (!target || !edited) return null;
  const sanitized = sanitizeGeneratedNode({ ...target, data: mergeEditedNodeData(target, edited) });
  workflowStore.updateNode(target.id, sanitized.data);
  nextTick(() => updateNodeInternals([target.id]));
  return target.data.label;
}

/** Put an assistant's workflow on the canvas; with `patch`, nodes it did not touch stay as they are. */
function applyWorkflowJson(
  workflowJson: { nodes: WorkflowNode[]; edges: WorkflowEdge[] },
  patch?: WorkflowPatchResult,
): void {
  const { nodes: newNodes, edges: newEdges } = workflowJson;
  const newNodeIds = new Set(newNodes.map((n) => n.id));

  const current = new Map(workflowStore.nodes.map((node) => [node.id, node]));
  const sanitizedNodes = newNodes.map((node) =>
    (patch && !patch.changedNodeIds.has(node.id) && current.get(node.id)) || sanitizeGeneratedNode(node),
  );

  let edgesToApply = newEdges;
  if (!patch && newEdges.length === 0 && workflowStore.edges.length > 0) {
    edgesToApply = workflowStore.edges.filter(
      (e) => newNodeIds.has(e.source) && newNodeIds.has(e.target)
    );
  }

  workflowStore.nodes.splice(0, workflowStore.nodes.length, ...sanitizedNodes);
  workflowStore.edges.splice(
    0,
    workflowStore.edges.length,
    ...normalizeWorkflowEdges(edgesToApply, sanitizedNodes),
  );
  workflowStore.hasUnsavedChanges = true;
  workflowStore.clearExecution();
}

/** Apply a YOLO response's workflow and wait for the layout, like the timer path does. */
async function applyYoloWorkflow(message: ChatMessage): Promise<void> {
  if (!message.workflowJson) return;
  if (message.nodeEditTargetId) {
    applyNodeEdit(message.nodeEditTargetId, message.workflowJson);
    return;
  }
  applyWorkflowJson(message.workflowJson, message.workflowPatch);
  if (message.workflowPatch && !message.workflowPatch.structureChanged) return;
  await new Promise<void>((resolve) => {
    window.setTimeout(resolve, 100);
  });
  tidyUpNodes();
}

function clearAiChat(): void {
  yoloLoop.reset();
  selectedNodeQuickAction.value = null;
  aiMessages.value = [];
  aiAnnotations.value = [];
  clearAiFiles();
  aiConversationId.value = randomUUID();
}

function onAiFilesPicked(event: Event): void {
  const input = event.target as HTMLInputElement;
  const files = Array.from(input.files ?? []);
  // Picking the same file again after removing it is a change too.
  input.value = "";
  void addAiFiles(files);
  focusAiTextarea();
}

/** Pasted files, such as a screenshot, attach; pasted text stays text. */
function onAiPaste(event: ClipboardEvent): void {
  const files = pastedFiles(event.clipboardData);
  if (files.length === 0) return;
  event.preventDefault();
  void addAiFiles(files);
}

function handleAiKeydown(event: KeyboardEvent): void {
  if (event.key !== "Enter" || event.shiftKey) {
    return;
  }
  event.preventDefault();
  // Ctrl/Cmd+Enter is also the editor's "run workflow" shortcut, listening on
  // window in the bubble phase. Without this the same keystroke both sent the
  // message and started a run behind the panel.
  event.stopPropagation();
  sendAiMessage();
}

/** What a bubble shows: the clarify card, the YOLO steps and annotations render their blocks instead. */
function visibleMessageText(msg: ChatMessage): string {
  if (streamingYoloText.value !== null && msg === lastAssistantMessage()) {
    return streamingYoloText.value;
  }
  if (msg.role === "user") return extractChatAnnotations(msg.content).text;
  return stripWorkflowPatch(stripYoloBlock(msg.clarify ? stripClarifyBlock(msg.content) : msg.content));
}

function messageAnnotations(msg: ChatMessage): ChatAnnotation[] {
  return msg.role === "user" ? extractChatAnnotations(msg.content).annotations : [];
}

function addAiAnnotation(annotation: ChatAnnotation): void {
  aiAnnotations.value = [...aiAnnotations.value, annotation];
  focusAiTextarea();
}

function focusAiTextarea(): void {
  nextTick(() => aiTextareaRef.value?.focus());
}

function renderContent(content: string): string {
  const codeBlocks: string[] = [];
  // The newlines around a fence would become <br>s on top of the block's own margin.
  const text = content.replace(/\r\n/g, "\n");
  let result = text.replace(/\n*```(\w+)?\n?([\s\S]*?)```\n*/g, (_match, lang, code) => {
    const language = lang || "json";
    const escapedCode = code.trim()
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
    const placeholder = `\x00CODEBLOCK${codeBlocks.length}\x00`;
    codeBlocks.push(`<div class="code-block"><div class="code-header">${language}</div><pre><code>${escapedCode}</code></pre></div>`);
    return `\n${placeholder}\n`;
  });

  result = result
    .replace(/\n(?:[ \t]*\n){2,}/g, "\n\n")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");

  result = result.replace(/^[-*+] [^\n]+(?:\n(?:[ \t]*\n)?[-*+] [^\n]+)*/gm, (list) => {
    const items = list.split(/\n(?:[ \t]*\n)?/).map((item) => `<li>${item.slice(2)}</li>`);
    return `<ul class="md-list">${items.join("")}</ul>`;
  });
  result = result.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  result = result.replace(/(?<!\*)\*([^*]+)\*(?!\*)/g, "<em>$1</em>");
  result = result.replace(/`([^`]+)`/g, '<code class="inline-code">$1</code>');
  result = result.replace(/^### (.+)$/gm, '<h4 class="md-h4">$1</h4>');
  result = result.replace(/^## (.+)$/gm, '<h3 class="md-h3">$1</h3>');
  result = result.replace(/^# (.+)$/gm, '<h2 class="md-h2">$1</h2>');
  result = convertMarkdownTables(result);

  // Lists and code blocks provide their own margins, so skip line breaks around them.
  result = result.replace(/(?:\n[ \t]*)*(<ul class="md-list">[^\n]*<\/ul>|\x00CODEBLOCK\d+\x00)(?:[ \t]*\n)*/g, "$1");
  result = result.replace(/\n/g, "<br>");
  codeBlocks.forEach((block, i) => {
    result = result.replace(`\x00CODEBLOCK${i}\x00`, () => block);
  });

  return result;
}
</script>

<template>
  <div
    class="border-t bg-card/50 flex flex-col relative overflow-x-hidden min-w-0"
    :class="{
      'transition-[height] duration-200': !isResizing && !props.embedded,
      'debug-panel-ai-only-host': props.aiOnly,
    }"
    :style="props.embedded ? undefined : { height: `${panelHeight}px` }"
  >
    <div
      v-if="!props.embedded"
      class="debug-panel-resize-handle h-3 min-h-[44px] cursor-ns-resize hover:bg-primary/20 transition-colors flex items-center justify-center group md:h-1.5"
      :class="isResizing && 'bg-primary/30'"
      @mousedown="startResize"
      @touchstart.prevent="startResizeTouch"
      @touchmove.prevent="onResizeTouch"
      @touchend.prevent="onResizeTouchEnd"
    >
      <GripHorizontal class="w-8 h-3 text-muted-foreground/50 group-hover:text-muted-foreground" />
    </div>

    <div
      class="flex min-w-0 items-center gap-1 border-b bg-muted/30 px-3 py-2 cursor-pointer md:px-4"
      @click="toggleCollapse"
    >
      <div class="flex shrink-0 items-center gap-2">
        <Terminal class="w-4 h-4 text-muted-foreground" />
        <span class="font-medium text-sm">
          <span class="sm:hidden">Log</span>
          <span class="hidden sm:inline">Execution Log</span>
        </span>
        <component
          :is="isCollapsed ? ChevronUp : ChevronDown"
          class="hidden h-4 w-4 text-muted-foreground sm:block"
        />
      </div>
      <div
        class="-mr-3 ml-auto flex shrink-0 items-center justify-end gap-1 sm:mr-0 sm:translate-y-0 md:gap-2"
        style="gap: 3px;"
      >
        <div
          v-if="executionResult"
          class="flex shrink-0 items-center gap-2 text-xs"
        >
          <span :class="cn(statusColors[executionResult.status])">
            {{ executionResult.status.toUpperCase() }}
          </span>
          <span class="hidden min-[400px]:inline text-muted-foreground">
            {{ executionResult.execution_time_ms.toFixed(2) }}ms
          </span>
        </div>
        <Button
          v-if="isExecuting"
          variant="destructive"
          size="sm"
          class="h-9 min-h-9 px-2 gap-1 md:h-7"
          title="Stop execution"
          @click.stop="stopExecution"
        >
          <Square class="w-3 h-3 fill-current" />
          Stop
        </Button>
        <Button
          v-if="(executionResult || nodeResults.length > 0) && !isExecuting && !isCollapsed"
          variant="ghost"
          size="icon"
          class="hidden h-9 w-9 min-h-9 min-w-9 min-[480px]:inline-flex md:h-7 md:w-7"
          title="Scroll to top"
          @click.stop="scrollContainer?.scrollTo({ top: 0, behavior: 'smooth' })"
        >
          <ChevronsUp class="w-3.5 h-3.5" />
        </Button>
        <Button
          v-if="(executionResult || nodeResults.length > 0) && !isExecuting"
          variant="ghost"
          size="icon"
          class="h-9 w-9 min-h-9 min-w-9 md:h-7 md:w-7"
          :title="logsCopied ? 'Copied!' : 'Copy logs as JSON'"
          @click.stop="copyLogsAsJson"
        >
          <CheckCircle2
            v-if="logsCopied"
            class="w-3.5 h-3.5 text-green-500"
          />
          <Copy
            v-else
            class="w-3.5 h-3.5"
          />
        </Button>
        <Button
          v-if="(executionResult || nodeResults.length > 0) && !isExecuting"
          variant="ghost"
          size="icon"
          class="hidden h-9 w-9 min-h-9 min-w-9 md:inline-flex md:h-7 md:w-7"
          title="Open in JSON Editor"
          @click.stop="openInJsonEditor"
        >
          <ExternalLink class="w-3.5 h-3.5" />
        </Button>
        <Button
          v-if="(executionResult || nodeResults.length > 0) && !isExecuting"
          variant="ghost"
          size="icon"
          class="h-9 w-9 min-h-9 min-w-9 md:h-7 md:w-7"
          title="Clear execution log"
          @click.stop="clearExecutionLog"
        >
          <Trash2 class="w-3.5 h-3.5" />
        </Button>
        <Button
          v-if="skillGeneratedFiles.length > 0 && !isExecuting"
          variant="ghost"
          size="icon"
          class="hidden h-9 w-9 min-h-9 min-w-9 min-[480px]:inline-flex md:h-7 md:w-7"
          title="Download generated files"
          @click.stop="onDownloadGeneratedFiles"
        >
          <Download class="w-3.5 h-3.5" />
        </Button>
        <Button
          v-if="isExecuting || executionResult || nodeResults.length > 0"
          :variant="showTimeline ? 'secondary' : 'ghost'"
          size="icon"
          class="h-9 w-9 min-h-9 min-w-9 md:h-7 md:w-7"
          title="Execution timeline"
          @click.stop="toggleTimeline"
        >
          <Timer class="w-3.5 h-3.5" />
        </Button>
        <div
          v-if="!props.embedded"
          class="ml-auto flex items-center gap-0.5"
        >
          <div class="mx-1 h-5 w-px bg-border" />
          <Button
            :variant="aiPanelOpen ? 'default' : 'ghost'"
            size="sm"
            class="h-9 min-h-9 px-2 gap-1 md:h-7"
            title="AI Assistant"
            @click.stop="toggleAiPanel"
          >
            <Sparkles class="w-3.5 h-3.5" />
            AI
          </Button>
        </div>
      </div>
    </div>

    <div
      v-show="!isCollapsed && !showTimeline"
      ref="scrollContainer"
      class="flex-1 overflow-y-auto overflow-x-hidden p-4 min-h-0 min-w-0"
    >
      <div
        v-if="fileUploadMint"
        class="p-3 rounded-md bg-blue-500/10 border border-blue-500/20 space-y-2 mb-2"
      >
        <div class="flex items-center gap-2 text-xs text-blue-400">
          <Upload class="w-3.5 h-3.5" />
          <span>File upload required</span>
        </div>
        <p class="text-xs text-muted-foreground">
          Run this <code>curl</code> with your file path. The link is single-use and the
          response is the workflow result.
        </p>
        <div class="flex items-start gap-2">
          <pre class="flex-1 overflow-x-auto rounded bg-background/60 p-2 text-xs font-mono whitespace-pre-wrap break-all">{{ fileUploadMint.curl }}</pre>
          <button
            type="button"
            class="flex items-center gap-1 px-2 py-1 rounded hover:bg-blue-500/20 transition-colors text-xs shrink-0"
            :title="uploadCurlCopied ? 'Copied!' : 'Copy curl'"
            @click="copyUploadCurl"
          >
            <Copy class="w-3.5 h-3.5" />
            {{ uploadCurlCopied ? 'Copied' : 'Copy' }}
          </button>
        </div>
        <div class="text-xs text-muted-foreground space-y-0.5">
          <div>Max size: {{ fileUploadMint.max_size_mb }} MB</div>
          <div v-if="fileUploadMint.expires_at">
            Expires: {{ fileUploadMint.expires_at }}
          </div>
          <div v-if="fileUploadMint.allowed_types.length">
            Allowed: {{ fileUploadMint.allowed_types.join(", ") }}
          </div>
        </div>
        <div class="flex items-center gap-2 text-xs text-blue-400 pt-1">
          <Loader2 class="w-3.5 h-3.5 animate-spin" />
          <span>Waiting for the upload — results appear here automatically.</span>
        </div>
      </div>

      <div
        v-if="displayResults.length === 0 && !isExecuting && !fileUploadMint && !workflowLevelError"
        class="flex items-center justify-center h-full p-4"
      >
        <p class="text-muted-foreground text-sm">
          Run the workflow to see execution results
        </p>
      </div>

      <div
        v-else
        class="space-y-2 text-sm font-mono"
      >
        <div
          v-if="workflowLevelError"
          class="flex items-start gap-2 p-2 rounded-md bg-red-500/10 text-red-500"
        >
          <AlertCircle class="w-4 h-4 shrink-0 mt-0.5" />
          <span class="break-words">{{ workflowLevelError }}</span>
        </div>
        <div
          v-for="result in displayResults"
          :key="result.displayKey"
          :data-testid="`debug-node-result-${result.node_id}`"
          :data-status="result.status"
          class="flex items-start gap-3 p-2 rounded-md bg-muted/30"
        >
          <component
            :is="statusIcons[result.status as keyof typeof statusIcons]"
            :class="cn('w-4 h-4 shrink-0 mt-0.5', statusColors[result.status as keyof typeof statusColors], result.status === 'running' && 'animate-spin')"
          />
          <div class="flex-1 min-w-0">
            <div class="flex items-baseline justify-between gap-1">
              <span class="font-small truncate">
                {{ result.node_label || result.node_id }}
                <span
                  v-if="result.occurrence > 1"
                  class="ml-2 text-xs font-normal text-muted-foreground"
                >
                  #{{ result.occurrence }}
                </span>
                <span
                  v-if="modelRoutingLabel(result)"
                  class="ml-2 rounded bg-violet-500/15 px-1.5 py-0.5 text-[10px] font-normal text-violet-700 dark:text-violet-300"
                  :title="modelRoutingTitle(result)"
                  data-testid="execution-log-model-routing"
                >
                  {{ modelRoutingLabel(result) }}
                </span>
              </span>
              <div class="flex items-center gap-2 shrink-0 pr-2.5">
                <div
                  v-if="!result.error && result.status !== 'running' && hasResultViewModeControls(result)"
                  class="inline-flex h-7 items-center rounded-md border border-border/60 bg-muted/40 p-0.5"
                  role="group"
                  aria-label="Result view mode"
                >
                  <button
                    v-if="resultHasMarkdownView(result)"
                    type="button"
                    class="h-6 rounded px-2 text-[11px] font-medium leading-none transition-colors"
                    :class="
                      getResultViewMode(result.displayKey, result) === 'markdown'
                        ? 'bg-background text-foreground shadow-sm'
                        : 'text-muted-foreground hover:text-foreground'
                    "
                    :aria-pressed="getResultViewMode(result.displayKey, result) === 'markdown'"
                    @click="setResultViewMode(result.displayKey, 'markdown')"
                  >
                    Markdown
                  </button>
                  <button
                    v-if="isValidJson(result.output)"
                    type="button"
                    class="h-6 rounded px-2 text-[11px] font-medium leading-none transition-colors"
                    :class="
                      getResultViewMode(result.displayKey, result) === 'tree'
                        ? 'bg-background text-foreground shadow-sm'
                        : 'text-muted-foreground hover:text-foreground'
                    "
                    :aria-pressed="getResultViewMode(result.displayKey, result) === 'tree'"
                    @click="setResultViewMode(result.displayKey, 'tree')"
                  >
                    Tree
                  </button>
                  <button
                    type="button"
                    class="h-6 rounded px-2 text-[11px] font-medium leading-none transition-colors"
                    :class="
                      getResultViewMode(result.displayKey, result) === 'plain'
                        ? 'bg-background text-foreground shadow-sm'
                        : 'text-muted-foreground hover:text-foreground'
                    "
                    :aria-pressed="getResultViewMode(result.displayKey, result) === 'plain'"
                    @click="setResultViewMode(result.displayKey, 'plain')"
                  >
                    Plain
                  </button>
                </div>
                <span class="text-[12.5px] text-muted-foreground">
                  {{ result.status === 'skipped' ? 'skipped' : `${result.execution_time_ms.toFixed(2)}ms` }}
                </span>
              </div>
            </div>
            <div
              v-if="result.error"
            >
              <div class="text-red-400 text-xs break-all whitespace-pre-wrap">
                <div
                  v-if="Array.isArray((result.output as Record<string, unknown>)?.guardrail_violated_categories) && ((result.output as Record<string, unknown>).guardrail_violated_categories as string[]).length > 0"
                  class="font-medium mb-1"
                >
                  Blocked by: {{ ((result.output as Record<string, unknown>).guardrail_violated_categories as string[]).join(", ") }}
                </div>
                {{ result.error }}
              </div>
              <div class="flex justify-end gap-2 mt-3">
                <Button
                  v-if="isOnCanvas(result.node_id)"
                  variant="outline"
                  size="sm"
                  class="min-h-[12px]"
                  data-testid="execution-log-go-to-node"
                  @click="workflowStore.goToNode(result.node_id)"
                >
                  <LocateFixed class="w-3 h-3" />
                  Go to Node
                </Button>
                <Button
                  variant="default"
                  size="sm"
                  class="min-h-[12px]"
                  data-testid="execution-log-ai-fix"
                  @click="fixErrorWithAi(result)"
                >
                  <Sparkles class="w-3 h-3" />
                  AI Fix
                </Button>
              </div>
            </div>
            <template v-else>
              <div
                v-if="getCodexPendingPayload(result.rawOutput)"
                class="mt-2 rounded border border-sky-500/30 bg-sky-500/10 p-3 text-xs"
              >
                <div class="font-medium text-sky-600 dark:text-sky-300">
                  Codex needs your input
                </div>
                <div class="mt-1 whitespace-pre-wrap text-muted-foreground">
                  {{
                    getCodexPendingPayload(result.rawOutput)!.question ||
                      getCodexPendingPayload(result.rawOutput)!.summary
                  }}
                </div>
                <div class="mt-3 flex flex-wrap gap-2">
                  <Button
                    variant="secondary"
                    size="sm"
                    class="gap-1"
                    @click="openExternal(getCodexPendingPayload(result.rawOutput)!.answerUrl)"
                  >
                    <ExternalLink class="h-3.5 w-3.5" />
                    Open Answer Page
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    class="gap-1"
                    @click="copyText(getCodexPendingPayload(result.rawOutput)!.answerUrl)"
                  >
                    <Copy class="h-3.5 w-3.5" />
                    Copy Answer Link
                  </Button>
                  <Button
                    v-if="getCodexPendingPayload(result.rawOutput)!.shareText"
                    variant="outline"
                    size="sm"
                    class="gap-1"
                    @click="copyText(getCodexPendingPayload(result.rawOutput)!.shareText!)"
                  >
                    <Copy class="h-3.5 w-3.5" />
                    Copy Share Text
                  </Button>
                </div>
                <div
                  v-if="!isCodexSubmitted(getCodexPendingPayload(result.rawOutput)!.requestId)"
                  class="mt-3 space-y-2 border-t border-sky-500/20 pt-3"
                >
                  <Textarea
                    :model-value="getCodexAnswerText(getCodexPendingPayload(result.rawOutput)!.requestId)"
                    :disabled="isCodexSubmitting(getCodexPendingPayload(result.rawOutput)!.requestId)"
                    :rows="4"
                    placeholder="Type your answer for Codex..."
                    @update:model-value="setCodexAnswerText(getCodexPendingPayload(result.rawOutput)!.requestId, $event)"
                  />
                  <div class="flex flex-wrap items-center justify-between gap-2">
                    <span
                      v-if="getCodexError(getCodexPendingPayload(result.rawOutput)!.requestId)"
                      class="text-destructive"
                    >
                      {{ getCodexError(getCodexPendingPayload(result.rawOutput)!.requestId) }}
                    </span>
                    <span v-else />
                    <Button
                      variant="secondary"
                      size="sm"
                      class="gap-1"
                      :loading="isCodexSubmitting(getCodexPendingPayload(result.rawOutput)!.requestId)"
                      :disabled="isCodexSubmitting(getCodexPendingPayload(result.rawOutput)!.requestId)"
                      @click="submitCodexAnswer(getCodexPendingPayload(result.rawOutput)!)"
                    >
                      <Send class="h-3.5 w-3.5" />
                      Submit Answer
                    </Button>
                  </div>
                </div>
                <div
                  v-else
                  class="mt-3 rounded border border-sky-500/20 bg-background/60 px-3 py-2 text-muted-foreground"
                >
                  Answer submitted. Codex is resuming.
                </div>
              </div>
              <div
                v-if="getHitlPendingPayload(result.rawOutput)"
                class="mt-2 rounded border border-amber-500/30 bg-amber-500/10 p-3 text-xs"
              >
                <div class="font-medium text-amber-600 dark:text-amber-300">
                  Waiting for human review
                </div>
                <div class="mt-1 whitespace-pre-wrap text-muted-foreground">
                  {{ getHitlPendingPayload(result.rawOutput)!.summary }}
                </div>
                <div
                  v-if="getHitlDisplayDraftText(getHitlPendingPayload(result.rawOutput)!)"
                  class="mt-2 line-clamp-4 whitespace-pre-wrap text-muted-foreground"
                >
                  {{ getHitlDisplayDraftText(getHitlPendingPayload(result.rawOutput)!) }}
                </div>
                <div class="mt-3 flex flex-wrap gap-2">
                  <Button
                    v-if="getHitlPendingPayload(result.rawOutput)!.shareMarkdown"
                    variant="outline"
                    size="sm"
                    class="gap-1"
                    @click="copyText(getHitlPendingPayload(result.rawOutput)!.shareMarkdown!)"
                  >
                    <Copy class="h-3.5 w-3.5" />
                    Copy Share Text
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    class="gap-1"
                    @click="copyText(getHitlPendingPayload(result.rawOutput)!.reviewUrl)"
                  >
                    <Copy class="h-3.5 w-3.5" />
                    Copy Review Link
                  </Button>
                  <Button
                    variant="secondary"
                    size="sm"
                    class="gap-1"
                    @click="openExternal(getHitlPendingPayload(result.rawOutput)!.reviewUrl)"
                  >
                    <ExternalLink class="h-3.5 w-3.5" />
                    Open Review Page
                  </Button>
                </div>
                <div class="mt-3 flex flex-wrap gap-2 border-t border-amber-500/20 pt-3">
                  <Button
                    variant="success"
                    size="sm"
                    class="gap-1 border border-emerald-600 bg-emerald-600 text-white shadow-sm hover:bg-emerald-700 hover:text-white"
                    :loading="isHitlSubmittingAction(getHitlPendingPayload(result.rawOutput)!.requestId, 'accept')"
                    :disabled="isHitlSubmitting(getHitlPendingPayload(result.rawOutput)!.requestId) || isHitlSubmitted(getHitlPendingPayload(result.rawOutput)!.requestId)"
                    @click="submitHitlDecision(getHitlPendingPayload(result.rawOutput)!, 'accept')"
                  >
                    <CheckCircle2 class="h-3.5 w-3.5" />
                    Accept
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    class="gap-1"
                    :disabled="isHitlSubmitting(getHitlPendingPayload(result.rawOutput)!.requestId) || isHitlSubmitted(getHitlPendingPayload(result.rawOutput)!.requestId)"
                    @click="openHitlEdit(getHitlPendingPayload(result.rawOutput)!)"
                  >
                    <Pencil class="h-3.5 w-3.5" />
                    Edit & Continue
                  </Button>
                  <Button
                    variant="destructive"
                    size="sm"
                    class="gap-1"
                    :loading="isHitlSubmittingAction(getHitlPendingPayload(result.rawOutput)!.requestId, 'refuse')"
                    :disabled="isHitlSubmitting(getHitlPendingPayload(result.rawOutput)!.requestId) || isHitlSubmitted(getHitlPendingPayload(result.rawOutput)!.requestId)"
                    @click="submitHitlDecision(getHitlPendingPayload(result.rawOutput)!, 'refuse')"
                  >
                    <X class="h-3.5 w-3.5" />
                    Refuse
                  </Button>
                </div>
                <div
                  v-if="hitlEditRequestId === getHitlPendingPayload(result.rawOutput)!.requestId && !isHitlSubmitted(getHitlPendingPayload(result.rawOutput)!.requestId)"
                  class="mt-3 space-y-2"
                >
                  <Textarea
                    :model-value="getHitlEditText(getHitlPendingPayload(result.rawOutput)!.requestId, getHitlPendingPayload(result.rawOutput)!.draftText)"
                    :disabled="isHitlSubmitting(getHitlPendingPayload(result.rawOutput)!.requestId)"
                    :rows="5"
                    @update:model-value="setHitlEditText(getHitlPendingPayload(result.rawOutput)!.requestId, $event)"
                  />
                  <div class="flex flex-wrap justify-end gap-2">
                    <Button
                      variant="ghost"
                      size="sm"
                      :disabled="isHitlSubmitting(getHitlPendingPayload(result.rawOutput)!.requestId)"
                      @click="cancelHitlEdit(getHitlPendingPayload(result.rawOutput)!.requestId)"
                    >
                      Cancel
                    </Button>
                    <Button
                      variant="secondary"
                      size="sm"
                      class="gap-1"
                      :loading="isHitlSubmittingAction(getHitlPendingPayload(result.rawOutput)!.requestId, 'edit')"
                      :disabled="isHitlSubmitting(getHitlPendingPayload(result.rawOutput)!.requestId)"
                      @click="submitHitlDecision(getHitlPendingPayload(result.rawOutput)!, 'edit')"
                    >
                      <Send class="h-3.5 w-3.5" />
                      Continue
                    </Button>
                  </div>
                </div>
                <div
                  v-if="isHitlSubmitted(getHitlPendingPayload(result.rawOutput)!.requestId)"
                  class="mt-3 rounded border border-amber-500/20 bg-background/60 px-3 py-2 text-muted-foreground"
                >
                  Decision submitted. Waiting for the workflow to resume...
                </div>
                <div
                  v-if="getHitlError(getHitlPendingPayload(result.rawOutput)!.requestId)"
                  class="mt-2 text-destructive"
                >
                  {{ getHitlError(getHitlPendingPayload(result.rawOutput)!.requestId) }}
                </div>
                <div
                  v-if="getHitlPendingPayload(result.rawOutput)!.hitlHistory?.length"
                  class="mt-3 space-y-2 border-t border-amber-500/20 pt-3"
                >
                  <div class="text-[11px] font-medium uppercase tracking-wide text-amber-700 dark:text-amber-200">
                    Previous Human Review Decisions
                  </div>
                  <div
                    v-for="(entry, entryIndex) in getHitlPendingPayload(result.rawOutput)!.hitlHistory"
                    :key="entry.requestId || `${result.displayKey}-history-${entryIndex}`"
                    class="rounded border border-amber-500/20 bg-background/60 p-2"
                  >
                    <div class="font-medium text-amber-700 dark:text-amber-200">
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
              <div
                v-else-if="getHitlHistory(result.rawOutput).length"
                class="mt-2 rounded border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs"
              >
                <div class="flex items-center gap-2 font-medium text-emerald-600 dark:text-emerald-300">
                  <CheckCircle2 class="h-3.5 w-3.5" />
                  Human review history
                </div>
                <div class="mt-2 space-y-2">
                  <div
                    v-for="(entry, entryIndex) in getHitlHistory(result.rawOutput)"
                    :key="entry.requestId || `${result.displayKey}-resolved-${entryIndex}`"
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
              <div
                v-if="getSkillsUsed(result.output)?.length"
                class="mt-2 space-y-1.5"
              >
                <div class="text-xs font-medium text-muted-foreground">
                  Skills Used:
                </div>
                <div class="flex flex-wrap gap-1">
                  <span
                    v-for="(s, i) in getSkillsUsed(result.output)"
                    :key="i"
                    class="text-[10px] px-1.5 py-0.5 rounded bg-violet-500/15 text-violet-700 dark:text-violet-300"
                  >
                    {{ s }}
                  </span>
                </div>
              </div>
              <div
                v-if="getToolCalls(result.output)?.length"
                class="mt-2 space-y-1.5"
              >
                <div class="text-xs font-medium text-muted-foreground">
                  Tool Calls:
                </div>
                <div
                  v-for="(tc, i) in getToolCalls(result.output)"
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
                    <span
                      v-if="tc.elapsed_ms != null"
                      class="text-[10px] text-muted-foreground"
                    >
                      {{ tc.elapsed_ms.toFixed(0) }}ms
                    </span>
                  </div>
                  <div
                    v-if="hasCallSubWorkflowInputs(tc)"
                    class="mt-1.5 rounded bg-background/50 px-2 py-1 border border-border/40"
                  >
                    <div class="text-[10px] font-medium uppercase tracking-wide text-muted-foreground mb-0.5">
                      inputs
                    </div>
                    <pre class="text-[11px] whitespace-pre-wrap break-all text-muted-foreground font-mono max-h-40 overflow-y-auto">{{ formatCallSubWorkflowInputs(tc) }}</pre>
                  </div>
                  <div class="mt-1 text-muted-foreground break-all">
                    → {{ typeof tc.result === 'object' ? JSON.stringify(tc.result) : tc.result }}
                  </div>
                </div>
              </div>
              <div
                v-if="getTimingBreakdown(result.output)"
                class="mt-2 text-xs text-muted-foreground"
              >
                <span class="font-medium">Timing:</span>
                LLM {{ getTimingBreakdown(result.output)!.llm_ms.toFixed(0) }}ms
                + tools {{ getTimingBreakdown(result.output)!.tools_ms.toFixed(0) }}ms
                <template v-if="(getTimingBreakdown(result.output)!.mcp_list_ms ?? 0) > 0">
                  + MCP list {{ getTimingBreakdown(result.output)!.mcp_list_ms!.toFixed(0) }}ms
                </template>
              </div>
              <div
                v-if="getOutputImageSrcs(result.rawOutput).length > 0"
                class="mt-2 flex flex-wrap gap-1.5"
              >
                <img
                  v-for="(src, idx) in getOutputImageSrcs(result.rawOutput)"
                  :key="idx"
                  :src="src"
                  :alt="`Screenshot ${idx + 1}`"
                  class="w-16 h-16 rounded border object-cover cursor-pointer hover:ring-2 hover:ring-primary/50 transition-all"
                  @click="openImageLightbox(src, getOutputImageSrcs(result.rawOutput))"
                >
              </div>
              <div
                v-if="shouldShowGenericResultOutput(result.rawOutput)"
                class="text-muted-foreground text-xs mt-2.5 min-w-0 max-w-full"
              >
                <div
                  v-if="getResultViewMode(result.displayKey, result) === 'markdown' && getMarkdownDisplayTextForResult(result) !== null"
                  class="execution-markdown-output break-words font-sans min-w-0 max-w-full"
                >
                  <!-- eslint-disable vue/no-v-html -->
                  <div
                    class="execution-markdown-output-inner min-w-0 max-w-full"
                    v-html="renderExecutionMarkdown(getMarkdownDisplayTextForResult(result)!)"
                  />
                  <!-- eslint-enable vue/no-v-html -->
                </div>
                <div
                  v-else-if="isValidJson(result.output) && getResultViewMode(result.displayKey, result) === 'tree'"
                  class="text-xs font-mono"
                >
                  <JsonTree
                    :data="parseJsonValue(result.output)"
                    :auto-expand-depth="1"
                    :root-expanded="true"
                  />
                </div>
                <div
                  v-else
                  class="break-all whitespace-pre-wrap"
                >
                  {{ getGenericResultOutputTextForResult(result) }}
                </div>
              </div>
            </template>
          </div>
        </div>

        <div
          v-for="agentNode in (isExecuting ? runningAgentNodes : [])"
          :key="agentNode.id"
          class="flex items-start gap-3 p-2 rounded-md bg-muted/30"
        >
          <Loader2 class="w-4 h-4 mt-0.5 shrink-0 animate-spin text-yellow-500" />
          <div class="flex-1 min-w-0">
            <div class="flex items-center justify-between">
              <span class="font-medium">{{ agentNode.data?.label || agentNode.id }}</span>
              <span class="text-[10px] px-1.5 py-0.5 rounded bg-violet-500/15 text-violet-700 dark:text-violet-300">
                Live
              </span>
            </div>
            <div
              v-if="liveAgentEntriesFor(agentNode.id).length > 0"
              class="mt-2 space-y-1.5"
            >
              <div class="text-xs font-medium text-muted-foreground">
                Tool Calls (streaming):
              </div>
              <div
                v-for="(tc, i) in liveAgentEntriesFor(agentNode.id)"
                :key="i"
                class="rounded border border-border/50 bg-muted/20 p-2 text-xs"
              >
                <div class="flex items-center gap-2 flex-wrap">
                  <span class="min-w-0 max-w-full break-all font-medium text-primary">
                    {{ formatToolCallTitle(tc) }}
                  </span>
                  <span
                    v-if="tc.phase"
                    class="text-[10px] px-1.5 py-0.5 rounded bg-muted text-muted-foreground"
                  >
                    {{ tc.phase }}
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
                  <span
                    v-if="tc.elapsed_ms != null"
                    class="text-[10px] text-muted-foreground"
                  >
                    {{ tc.elapsed_ms.toFixed(0) }}ms
                  </span>
                </div>
                <div
                  v-if="hasCallSubWorkflowInputs(tc)"
                  class="mt-1.5 rounded bg-background/50 px-2 py-1 border border-border/40"
                >
                  <div class="text-[10px] font-medium uppercase tracking-wide text-muted-foreground mb-0.5">
                    inputs
                  </div>
                  <pre class="text-[11px] whitespace-pre-wrap break-all text-muted-foreground font-mono max-h-40 overflow-y-auto">{{ formatCallSubWorkflowInputs(tc) }}</pre>
                </div>
                <div
                  v-if="tc.result != null"
                  class="mt-1 text-muted-foreground break-all"
                >
                  → {{ typeof tc.result === 'object' ? JSON.stringify(tc.result) : tc.result }}
                </div>
                <div
                  v-else
                  class="mt-1 text-muted-foreground"
                >
                  → pending...
                </div>
              </div>
            </div>
            <div
              v-else
              class="text-xs text-muted-foreground mt-1"
            >
              Running agent...
            </div>
          </div>
        </div>

        <div
          v-if="isExecuting && runningAgentNodes.length === 0"
          class="flex items-center gap-2 text-muted-foreground p-2"
        >
          <Loader2 class="w-4 h-4 animate-spin" />
          <span class="text-xs">Executing...</span>
        </div>

        <div
          v-if="allScreenshotsFromRun.length > 0 && !isExecuting"
          class="mt-3 pt-3 border-t border-border/50"
        >
          <div class="text-xs font-medium text-muted-foreground mb-2">
            Screenshots ({{ allScreenshotsFromRun.length }})
          </div>
          <div class="flex flex-wrap gap-2">
            <img
              v-for="(src, idx) in allScreenshotsFromRun"
              :key="idx"
              :src="src"
              :alt="`Screenshot ${idx + 1}`"
              class="w-20 h-20 rounded-md border object-cover cursor-pointer hover:ring-2 hover:ring-primary/50 transition-all"
              @click="openImageLightbox(src, allScreenshotsFromRun)"
            >
          </div>
        </div>

        <div
          v-if="executionResult?.status === 'success' && sanitizedFinalOutputs !== null"
          class="p-3 rounded-md bg-green-500/10 border border-green-500/20"
        >
          <div class="flex items-center justify-between gap-2 mb-1">
            <div class="text-xs text-green-400">
              Final Output:
            </div>
            <div class="flex items-center justify-end gap-1 shrink-0 flex-wrap">
              <Button
                variant="ghost"
                size="sm"
                class="h-7 px-2 gap-1.5"
                @click="isFinalOutputExpanded = !isFinalOutputExpanded"
              >
                <Maximize2
                  v-if="!isFinalOutputExpanded"
                  class="w-3.5 h-3.5"
                />
                <Minimize2
                  v-else
                  class="w-3.5 h-3.5"
                />
                <span class="text-xs">{{ isFinalOutputExpanded ? 'Minimize' : 'Expand' }}</span>
              </Button>
              <button
                type="button"
                class="flex items-center gap-1 px-2 py-1 rounded hover:bg-green-500/20 transition-colors text-xs shrink-0"
                :title="finalOutputCopied ? 'Copied!' : 'Copy to clipboard'"
                @click="copyFinalOutputToClipboard"
              >
                <CheckCircle2
                  v-if="finalOutputCopied"
                  class="w-3 h-3 text-green-400"
                />
                <Copy
                  v-else
                  class="w-3 h-3 text-green-400/80"
                />
                <span
                  v-if="finalOutputCopied"
                  class="text-green-400"
                >Copied</span>
              </button>
            </div>
          </div>
          <pre
            v-if="!isFinalOutputExpanded"
            class="text-xs overflow-auto whitespace-pre-wrap break-all max-h-48"
          >{{ formatFinalOutputForPre(sanitizedFinalOutputs) }}</pre>

          <Teleport to="body">
            <Transition name="fade">
              <div
                v-if="isFinalOutputExpanded && sanitizedFinalOutputs !== null"
                class="fixed inset-0 z-50 flex items-center justify-center"
              >
                <div
                  class="absolute inset-0 bg-black/50 backdrop-blur-sm"
                  @click="isFinalOutputExpanded = false"
                />
                <div
                  ref="finalOutputExpandedPanelRef"
                  class="relative w-[90vw] max-w-full h-[90vh] rounded-lg border border-border bg-card shadow-md flex flex-col overflow-x-hidden outline-none"
                  tabindex="-1"
                  role="dialog"
                  aria-modal="true"
                  @keydown.escape.stop.prevent="isFinalOutputExpanded = false"
                >
                  <div class="flex items-center justify-between gap-2 sm:gap-3 p-3 sm:p-4 border-b">
                    <div class="flex items-center gap-2 min-w-0 flex-1">
                      <CheckCircle2 class="w-4 h-4 text-green-500 shrink-0" />
                      <span class="text-sm font-medium truncate text-foreground">Final Output</span>
                    </div>
                    <div class="flex items-center justify-end gap-1 shrink-0 flex-wrap">
                      <template
                        v-if="typeof sanitizedFinalOutputs === 'object' && sanitizedFinalOutputs !== null"
                      >
                        <Button
                          variant="ghost"
                          size="sm"
                          class="h-11 min-h-[44px] md:h-7 px-2 text-[11px] font-medium"
                          @click="expandAllFinalOutputJson"
                        >
                          Expand all
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          class="h-11 min-h-[44px] md:h-7 px-2 text-[11px] font-medium"
                          @click="collapseAllFinalOutputJson"
                        >
                          Collapse all
                        </Button>
                      </template>
                      <Button
                        variant="ghost"
                        size="sm"
                        class="h-11 min-h-[44px] md:h-7 px-2 gap-1.5"
                        @click="copyFinalOutputToClipboard"
                      >
                        <Copy class="w-3.5 h-3.5" />
                        <span class="text-xs">{{ finalOutputCopied ? 'Copied!' : 'Copy' }}</span>
                      </Button>
                      <Button
                        variant="ghost"
                        size="icon"
                        class="h-11 w-11 min-h-[44px] min-w-[44px] md:h-7 md:w-7"
                        @click="isFinalOutputExpanded = false"
                      >
                        <X class="w-4 h-4" />
                      </Button>
                    </div>
                  </div>
                  <div class="flex-1 overflow-y-auto p-4 min-h-0">
                    <div
                      v-if="typeof sanitizedFinalOutputs === 'object' && sanitizedFinalOutputs !== null"
                      class="text-xs font-mono"
                    >
                      <JsonTree
                        :key="finalOutputJsonTreeKey"
                        :data="sanitizedFinalOutputs"
                        :root-expanded="true"
                        :auto-expand-depth="finalOutputJsonAutoDepth"
                      />
                    </div>
                    <pre
                      v-else
                      class="text-xs font-mono whitespace-pre-wrap break-words text-foreground"
                    >{{ formatFinalOutputForPre(sanitizedFinalOutputs) }}</pre>
                  </div>
                </div>
              </div>
            </Transition>
          </Teleport>
        </div>
      </div>
    </div>
    <ExecutionTimeline
      v-if="!isCollapsed && showTimeline && timelineResults.length > 0"
      class="flex-1 min-h-0"
      :node-results="timelineResults"
      :execution-rows="extendedExecutionRows"
      :edges="workflowStore.edges"
      :total-time-ms="executionResult?.execution_time_ms ?? 0"
      :sub-agent-label-to-parent-id="subAgentLabelToParentId"
      :server-clock-offset-ms="workflowStore.serverClockOffsetMs"
      @select-node="selectCanvasNodeFromTimeline"
    />

    <Transition name="ai-slide">
      <div
        v-if="aiPanelOpen"
        ref="aiPanelRef"
        data-collab-region="assistant"
        class="ai-panel"
        :class="{
          'ai-panel-mobile-sheet': props.mobileAiSheet,
          'ai-panel-dragging': aiPanelDragging,
          'ai-panel-resizing': aiPanelResizing,
        }"
        :style="aiPanelFrameStyle"
        @dragenter="onAiDragOver"
        @dragover="onAiDragOver"
        @dragleave="onAiDragLeave"
        @drop="onAiDrop"
      >
        <div
          v-if="draggingAiFiles"
          class="pointer-events-none absolute inset-1.5 z-20 flex flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed border-primary bg-card/95 text-foreground"
          data-testid="ai-assistant-drop-overlay"
        >
          <Paperclip class="h-8 w-8 text-primary" />
          <p class="text-sm font-medium">
            Drop files to attach
          </p>
        </div>
        <div
          v-if="!props.mobileAiSheet"
          class="ai-panel-resize-corner ai-panel-resize-corner-top-left"
          data-testid="ai-assistant-resize-top-left"
          @pointerdown="onAiPanelResizePointerDown('top-left', $event)"
        />
        <div
          v-if="!props.mobileAiSheet"
          class="ai-panel-resize-corner ai-panel-resize-corner-top-right"
          data-testid="ai-assistant-resize-top-right"
          @pointerdown="onAiPanelResizePointerDown('top-right', $event)"
        />
        <div
          v-if="!props.mobileAiSheet"
          class="ai-panel-resize-edge ai-panel-resize-edge-top"
          data-testid="ai-assistant-resize-top"
          title="Drag to resize height"
          @pointerdown="onAiPanelResizePointerDown('top', $event)"
        />
        <div
          v-if="!props.mobileAiSheet"
          class="ai-panel-resize-edge ai-panel-resize-edge-left"
          data-testid="ai-assistant-resize-left"
          title="Drag to resize width"
          @pointerdown="onAiPanelResizePointerDown('left', $event)"
        />
        <div
          v-if="!props.mobileAiSheet"
          class="ai-panel-resize-edge ai-panel-resize-edge-right"
          data-testid="ai-assistant-resize-right"
          title="Drag to resize width"
          @pointerdown="onAiPanelResizePointerDown('right', $event)"
        />
        <div
          class="ai-panel-header"
          @pointerdown="onAiPanelHeaderPointerDown"
        >
          <div
            class="ai-panel-title"
            data-testid="ai-assistant-title-toggle"
          >
            <Sparkles class="h-4 w-4 text-primary dark:text-brand-primary-soft" />
            <span class="font-medium text-sm">AI Assistant</span>
          </div>
          <div
            class="flex items-center gap-2"
            data-ai-panel-no-drag
          >
            <div class="mode-toggle">
              <button
                :class="['mode-toggle-btn', canvasMode === 'agent' && 'active']"
                title="Agent mode: builds and modifies the canvas"
                :disabled="yoloLoopActive"
                @click="canvasMode = 'agent'"
              >
                Agent
              </button>
              <button
                :class="['mode-toggle-btn', canvasMode === 'ask' && 'active']"
                title="Ask mode: answers questions without touching the canvas"
                :disabled="yoloLoopActive"
                @click="canvasMode = 'ask'"
              >
                Ask
              </button>
            </div>
            <button
              v-if="!props.mobileAiSheet && aiPanelMovedFromDefault"
              type="button"
              class="p-1 rounded hover:bg-muted transition-colors"
              title="Reset position and size"
              data-testid="ai-assistant-reset-frame"
              @click="resetAiPanelFrame"
            >
              <RotateCcw class="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              class="p-1 rounded hover:bg-muted transition-colors"
              title="Close"
              @click="aiPanelOpen = false"
            >
              <X class="w-4 h-4" />
            </button>
          </div>
        </div>

        <div class="ai-panel-config">
          <div class="config-row">
            <label class="config-label">Credential</label>
            <div
              class="flex-1 min-w-0"
              data-testid="ai-assistant-credential-selector"
            >
              <SearchableSelect
                id="ai-assistant-credential-select"
                :model-value="selectedCredentialId"
                :options="aiCredentialOptions"
                placeholder="Select..."
                search-placeholder="Search credentials..."
                empty-text="No credentials found."
                select-class="h-8 min-h-0 rounded-md border-border bg-background shadow-none"
                content-class="z-[110]"
                @update:model-value="selectedCredentialId = $event ?? ''"
              />
            </div>
          </div>

          <div class="config-row">
            <label class="config-label">Model</label>
            <div
              class="flex-1 min-w-0"
              data-testid="ai-assistant-model-selector"
            >
              <SearchableSelect
                id="ai-assistant-model-select"
                :model-value="selectedModel"
                :options="aiModelOptions"
                :placeholder="loadingModels ? 'Loading...' : 'Select...'"
                search-placeholder="Search models..."
                empty-text="No models found."
                :disabled="!selectedCredentialId || loadingModels"
                select-class="h-8 min-h-0 rounded-md border-border bg-background shadow-none"
                content-class="z-[110]"
                @update:model-value="selectedModel = $event ?? ''"
              />
            </div>
          </div>
        </div>

        <div class="ai-messages-region">
          <div
            ref="aiMessagesContainer"
            :class="['ai-messages', workflowStore.aiFocusNode && 'ai-messages-node']"
            @scroll.passive="onAiMessagesScroll"
            @pointerdown.passive="onAiReaderInput"
            @keydown.passive="onAiReaderInput"
          >
            <NodeEditFocusCard
              v-if="workflowStore.aiFocusNode"
              :node="workflowStore.aiFocusNode"
              :result="aiFocusNodeResult"
              @clear="workflowStore.focusAssistantOnNode(null)"
            />

            <div
              v-if="renderedAiMessages.length === 0"
              :class="['empty-state', workflowStore.aiFocusNode && 'empty-state-node']"
            >
              <Bot
                v-if="!workflowStore.aiFocusNode"
                class="w-12 h-12 text-muted-foreground/50 mb-3"
              />
              <p class="text-sm text-muted-foreground text-center">
                <template v-if="workflowStore.aiFocusNode">
                  {{ canvasMode === 'ask' ? `Ask anything about ${workflowStore.aiFocusNode.data.label}` : `Only ${workflowStore.aiFocusNode.data.label} changes. Pick an option below or describe the change.` }}
                </template>
                <template v-else>
                  {{ canvasMode === 'ask' ? 'Ask me anything about your workflow or Heym' : 'Ask me to create or modify your workflow or credentials' }}
                </template>
              </p>
            </div>

            <div
              v-for="msg in renderedAiMessages"
              :key="msg.id"
              :class="['ai-message-row', msg.role, msg.kind === 'yolo-report' && 'yolo-report']"
            >
              <HeymIcon
                v-if="msg.role === 'assistant'"
                class="ai-message-avatar"
              />
              <div :class="['ai-message', msg.role, msg.kind === 'yolo-report' ? 'yolo-report' : 'group/message']">
                <p
                  v-if="msg.kind === 'yolo-report'"
                  class="yolo-report-line"
                  data-testid="ai-assistant-yolo-report"
                >
                  {{ msg.yoloReportLabel }}
                </p>
                <template v-else>
                  <CopyMessageButton
                    v-if="visibleMessageText(msg)"
                    :text="visibleMessageText(msg)"
                    data-testid="ai-assistant-copy-message"
                  />
                  <ChatAnnotationQuotes
                    v-if="messageAnnotations(msg).length > 0"
                    :class="visibleMessageText(msg).trim() ? 'mb-2' : ''"
                    :annotations="messageAnnotations(msg)"
                  />
                  <YoloStepList
                    v-if="msg.fileSteps?.length"
                    class="!mt-0"
                    :class="visibleMessageText(msg).trim() ? 'mb-2' : ''"
                    :steps="msg.fileSteps"
                    data-testid="ai-assistant-file-steps"
                  />
                  <!-- eslint-disable vue/no-v-html -->
                  <div
                    class="message-content"
                    data-annotatable
                    v-html="renderContent(visibleMessageText(msg))"
                  />
                  <!-- eslint-enable vue/no-v-html -->
                  <ul
                    v-if="msg.attachments?.length"
                    class="flex flex-col gap-0.5 text-xs"
                    :class="visibleMessageText(msg).trim() ? 'mt-1.5' : ''"
                    data-testid="ai-assistant-message-files"
                  >
                    <li
                      v-for="(file, index) in msg.attachments"
                      :key="index"
                      class="flex min-w-0 items-center gap-1"
                    >
                      <Paperclip class="h-3 w-3 shrink-0" />
                      <span class="truncate">{{ file.name }}</span>
                    </li>
                  </ul>
                  <ClarifyCard
                    v-if="msg.clarify"
                    :questions="msg.clarify"
                    :disabled="msg.clarifyAnswered || aiStreaming"
                    @submit="(answers: ClarifyAnswer[]) => handleClarifySubmit(msg, answers)"
                    @credential-saved="() => void loadAllCredentialsForSanitize()"
                    @data-table-created="rememberCreatedDataTable"
                  />
                  <YoloTestInputsCard
                    v-if="msg.yoloInputs"
                    :request="msg.yoloInputs"
                    @confirm="yoloLoop.confirmInputs"
                    @stop="stopYoloFromCard(msg)"
                  />
                  <YoloStepList
                    v-if="msg.yoloSteps?.length"
                    :steps="msg.yoloSteps"
                  />
                  <div
                    v-if="streamingBuilderProgress && msg.id === aiMessages[aiMessages.length - 1]?.id"
                    class="workflow-detected"
                    data-testid="ai-assistant-builder-progress"
                  >
                    <Loader2 class="w-3 h-3 animate-spin" />
                    <span class="truncate">{{ streamingBuilderProgress }}...</span>
                  </div>
                  <div
                    v-if="msg.workflowJson && !msg.yoloSteps"
                    class="workflow-detected"
                  >
                    <LayoutGrid class="w-3 h-3" />
                    <span>{{ msg.nodeEditTargetId ? "Applying changes to this node..." : msg.workflowPatch ? "Applying the changes..." : "Auto-applying workflow..." }}</span>
                  </div>
                  <div
                    v-if="msg.hasParseError && !aiStreaming && canvasMode === 'agent'"
                    class="parse-error-action"
                  >
                    <div class="parse-error-message">
                      <AlertCircle class="w-3 h-3" />
                      <span>{{ msg.patchError ? `The changes were not applied. ${msg.patchError}` : "Could not extract workflow from response" }}</span>
                    </div>
                    <button
                      class="retry-btn"
                      :disabled="aiStreaming"
                      @click="retryMessage(msg.id)"
                    >
                      <RefreshCcw class="w-3 h-3" />
                      Retry
                    </button>
                  </div>
                </template>
              </div>
              <UserAvatar
                v-if="msg.role === 'user' && msg.kind !== 'yolo-report'"
                :user-id="mirrorAuthor ? mirrorAuthor.userId : authStore.user?.id"
                :name="mirrorAuthor ? mirrorAuthor.name : authStore.user?.name"
                :email="mirrorAuthor ? undefined : authStore.user?.email"
                class="ai-message-avatar bg-muted text-xs font-semibold text-muted-foreground"
              />
            </div>

            <div
              v-if="aiLoading"
              class="loading-indicator"
            >
              <Loader2 class="w-3 h-3 animate-spin" />
              <Transition
                name="thinking-word"
                mode="out-in"
              >
                <span
                  :key="thinkingWord"
                  class="inline-block"
                  data-testid="ai-assistant-thinking-word"
                >{{ thinkingWord }}...</span>
              </Transition>
            </div>

            <NodeEditQuickActions
              v-if="showNodeQuickActions"
              class="mt-auto"
              :selected="selectedNodeQuickAction"
              :disabled="!selectedCredentialId || !selectedModel"
              @select="applyNodeEditQuickAction"
            />
          </div>
          <ChatScrollDownButton
            :visible="aiScrolledAway"
            @click="scrollAiToLatest"
          />
        </div>
        <ChatAnnotateLayer
          :root="aiMessagesContainer"
          :disabled="Boolean(mirroredAssistant) || !selectedCredentialId || !selectedModel"
          @add="addAiAnnotation"
        />


        <div
          v-if="!props.mobileAiSheet"
          class="ai-panel-resize-corner ai-panel-resize-corner-bottom-left"
          data-testid="ai-assistant-resize-bottom-left"
          @pointerdown="onAiPanelResizePointerDown('bottom-left', $event)"
        />
        <div
          v-if="!props.mobileAiSheet"
          class="ai-panel-resize-corner ai-panel-resize-corner-bottom-right"
          data-testid="ai-assistant-resize-bottom-right"
          @pointerdown="onAiPanelResizePointerDown('bottom-right', $event)"
        />
        <div
          v-if="!props.mobileAiSheet"
          class="ai-panel-resize-edge ai-panel-resize-edge-bottom"
          data-testid="ai-assistant-resize-bottom"
          title="Drag to resize height"
          @pointerdown="onAiPanelResizePointerDown('bottom', $event)"
        />

        <div
          ref="aiInputAreaRef"
          class="ai-input"
          :class="{ 'ai-input-resizing': aiInputResizing }"
        >
          <div
            class="ai-input-resize-handle"
            role="separator"
            aria-orientation="horizontal"
            aria-label="Drag to resize the message box"
            title="Drag to resize, double-click to reset"
            data-testid="ai-assistant-input-resize"
            @pointerdown="onAiInputResizePointerDown"
            @dblclick="resetAiInputHeight"
          />
          <ChatAnnotationTray
            v-if="!mirroredAssistant"
            v-model="aiAnnotations"
            @edited="focusAiTextarea"
          />
          <ChatAttachmentChips
            v-if="!mirroredAssistant"
            :files="aiFiles"
            :errors="aiFileErrors"
            @remove="removeAiFile"
            @dismiss-errors="dismissAiFileErrors"
          />
          <textarea
            ref="aiTextareaRef"
            v-model="aiInputMessage"
            :disabled="aiStreaming || yoloLoopActive || !selectedCredentialId || !selectedModel || Boolean(mirroredAssistant)"
            :placeholder="mirroredAssistant ? 'Showing the assistant of the person you follow' : workflowStore.aiFocusNode
              ? (canvasMode === 'ask' ? 'Ask about this node...' : 'Describe what to change...')
              : (canvasMode === 'ask' ? 'Ask a question...' : 'What do you want to automate...')"
            class="ai-textarea"
            rows="2"
            :style="aiInputHeight !== null ? { height: `${aiInputHeight}px` } : undefined"
            @keydown="handleAiKeydown"
            @paste="onAiPaste"
          />
          <YoloModeToggle
            v-if="canvasMode === 'agent'"
            v-model="yoloMode"
            :disabled="yoloLoopActive"
          />
          <div class="ai-input-actions">
            <input
              ref="aiFileInputRef"
              type="file"
              multiple
              class="hidden"
              data-testid="ai-assistant-file-input"
              @change="onAiFilesPicked"
            >
            <button
              type="button"
              class="ai-btn-secondary !px-2.5"
              :disabled="Boolean(mirroredAssistant)"
              title="Attach files"
              aria-label="Attach files"
              data-collab-no-mirror
              data-testid="ai-assistant-attach"
              @click="aiFileInputRef?.click()"
            >
              <Paperclip class="w-3.5 h-3.5" />
            </button>
            <button
              v-if="isSpeechSupported"
              class="ai-btn-secondary"
              :disabled="aiStreaming || yoloLoopActive || isFixingTranscription || !selectedCredentialId || !selectedModel"
              :title="isListening ? 'Stop voice input' : isFixingTranscription ? 'Fixing...' : 'Voice input'"
              data-collab-no-mirror
              @click="toggleSpeechInput"
            >
              <Loader2
                v-if="isFixingTranscription"
                class="w-3.5 h-3.5 animate-spin"
              />
              <component
                :is="isListening ? MicOff : Mic"
                v-else
                class="w-3.5 h-3.5"
              />
              {{ isFixingTranscription ? "Fixing..." : isListening ? "Stop" : "Voice" }}
            </button>
            <button
              v-if="aiMessages.length > 0"
              class="ai-btn-secondary"
              title="Clear chat"
              @click="clearAiChat"
            >
              <Trash2 class="w-3.5 h-3.5" />
              Clear
            </button>
            <button
              v-if="aiStreaming || yoloLoopActive"
              class="ai-btn-primary stop"
              title="Stop"
              @click="stopAiStreaming"
            >
              <Square class="w-3.5 h-3.5" />
              Stop
            </button>
            <button
              v-else
              :disabled="!canSendAiMessage"
              class="ai-btn-primary"
              title="Send"
              @click="() => sendAiMessage()"
            >
              <Send class="w-3.5 h-3.5" />
              Send
            </button>
          </div>
        </div>
      </div>
    </Transition>

    <Dialog
      :open="downloadDialogOpen"
      title="Download generated files"
      size="md"
      @close="downloadDialogOpen = false"
    >
      <div class="space-y-3">
        <p class="text-sm text-muted-foreground">
          Select a file to download.
        </p>
        <div
          class="space-y-2 max-h-[50vh] overflow-auto pr-1"
        >
          <Button
            v-for="file in skillGeneratedFiles"
            :key="file.download_url"
            variant="secondary"
            size="default"
            class="w-full justify-start"
            @click="downloadGeneratedFile(file)"
          >
            <Download class="w-3.5 h-3.5" />
            <span class="truncate max-w-[240px]">
              {{ file.filename }}
            </span>
            <span class="text-xs text-muted-foreground ml-auto">
              {{ formatFileSize(file.size_bytes) }}
            </span>
          </Button>
        </div>
      </div>
    </Dialog>

    <ImageLightbox
      :src="imageLightboxSrc"
      :srcs="imageLightboxSrcs"
      alt="Node output image"
      @update:src="imageLightboxSrc = $event"
      @close="closeImageLightbox"
    />
  </div>
</template>

<style scoped>
.debug-panel-resize-handle {
  touch-action: none;
}

.ai-panel {
  /* 64px editor header + the same 24px gap the panel keeps at the bottom, so
     short screens never push the panel flush against the toolbar. */
  --ai-panel-gap: 24px;
  --ai-panel-top: calc(64px + var(--ai-panel-gap));
  position: fixed;
  right: var(--ai-panel-gap);
  bottom: var(--ai-panel-gap);
  /* Scales with the viewport: ~34% of the width, never cramped on small
     laptops and never oversized on wide displays. */
  width: clamp(360px, 34vw, 620px);
  max-width: calc(100vw - var(--ai-panel-gap) * 2);
  height: calc(100vh - var(--ai-panel-top) - var(--ai-panel-gap));
  max-height: 860px;
  background: hsl(var(--card));
  border: 1px solid hsl(var(--border));
  border-radius: 12px;
  box-shadow: 0 8px 32px hsl(var(--foreground) / 0.15);
  display: flex;
  flex-direction: column;
  z-index: 101;
  overflow: hidden;
}

.debug-panel-ai-only-host {
  background: transparent;
  border: 0;
  height: 0 !important;
  overflow: visible;
  width: 0;
}

.debug-panel-ai-only-host > :not(.ai-panel) {
  display: none;
}

.ai-panel-mobile-sheet {
  --ai-panel-gap: 0px;
  bottom: 0;
  height: min(78dvh, 44rem);
  left: 0;
  max-width: 100vw;
  right: 0;
  top: auto;
  width: 100vw;
  border-radius: 20px 20px 0 0;
}

.ai-panel-resize-edge {
  position: absolute;
  left: 12px;
  right: 12px;
  z-index: 2;
  height: 8px;
  cursor: ns-resize;
  touch-action: none;
}

.ai-panel-resize-edge-top {
  top: 0;
}

.ai-panel-resize-edge-bottom {
  bottom: 0;
}

.ai-panel-resize-edge-left,
.ai-panel-resize-edge-right {
  top: 12px;
  bottom: 12px;
  width: 8px;
  height: auto;
  cursor: ew-resize;
}

.ai-panel-resize-edge-left {
  left: 0;
  right: auto;
}

.ai-panel-resize-edge-right {
  right: 0;
  left: auto;
}

.ai-panel-resize-corner {
  position: absolute;
  z-index: 3;
  width: 14px;
  height: 14px;
  touch-action: none;
}

.ai-panel-resize-corner-top-left {
  top: 0;
  left: 0;
  cursor: nwse-resize;
}

.ai-panel-resize-corner-top-right {
  top: 0;
  right: 0;
  cursor: nesw-resize;
}

.ai-panel-resize-corner-bottom-left {
  bottom: 0;
  left: 0;
  cursor: nesw-resize;
}

.ai-panel-resize-corner-bottom-right {
  bottom: 0;
  right: 0;
  cursor: nwse-resize;
}

.ai-panel-dragging,
.ai-panel-resizing {
  user-select: none;
}

.execution-markdown-output {
  min-width: 0;
  max-width: 100%;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.execution-markdown-output-inner {
  min-width: 0;
  max-width: 100%;
}

.execution-markdown-output :deep(p) {
  margin: 0.35rem 0;
}

.execution-markdown-output :deep(p:first-child) {
  margin-top: 0;
}

.execution-markdown-output :deep(p:last-child) {
  margin-bottom: 0;
}

.execution-markdown-output :deep(h1),
.execution-markdown-output :deep(h2),
.execution-markdown-output :deep(h3),
.execution-markdown-output :deep(h4),
.execution-markdown-output :deep(h5),
.execution-markdown-output :deep(h6) {
  color: hsl(var(--foreground));
  font-size: 0.875rem;
  font-weight: 600;
  line-height: 1.35;
  margin: 0.65rem 0 0.35rem;
}

.execution-markdown-output :deep(ul),
.execution-markdown-output :deep(ol) {
  margin: 0.35rem 0;
  padding-left: 1.25rem;
}

.execution-markdown-output :deep(li) {
  margin: 0.15rem 0;
}

.execution-markdown-output :deep(code) {
  background: hsl(var(--muted) / 0.65);
  border-radius: 0.25rem;
  color: hsl(var(--foreground));
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", monospace;
  font-size: 0.85em;
  max-width: 100%;
  overflow-wrap: anywhere;
  padding: 0.1rem 0.3rem;
  word-break: break-word;
}

.execution-markdown-output :deep(pre) {
  background: hsl(var(--background) / 0.7);
  border: 1px solid hsl(var(--border) / 0.7);
  border-radius: 0.375rem;
  box-sizing: border-box;
  margin: 0.45rem 0;
  max-width: 100%;
  min-width: 0;
  overflow-x: auto;
  padding: 0.625rem;
}

.execution-markdown-output :deep(pre code) {
  background: transparent;
  border-radius: 0;
  display: block;
  max-width: 100%;
  overflow-wrap: normal;
  padding: 0;
  word-break: normal;
  white-space: pre;
  overflow-x: auto;
}

.execution-markdown-output :deep(blockquote) {
  border-left: 2px solid hsl(var(--border));
  margin: 0.5rem 0;
  padding-left: 0.75rem;
}

.execution-markdown-output :deep(a) {
  color: hsl(var(--primary));
  text-decoration: underline;
}

.execution-markdown-output :deep(table) {
  border-collapse: collapse;
  display: block;
  margin: 0.5rem 0;
  max-width: 100%;
  overflow-x: auto;
}

.execution-markdown-output :deep(th),
.execution-markdown-output :deep(td) {
  border: 1px solid hsl(var(--border));
  padding: 0.25rem 0.4rem;
}

.ai-panel-header {
  padding: 12px 16px;
  border-bottom: 1px solid hsl(var(--border));
  display: flex;
  align-items: center;
  justify-content: space-between;
  background: hsl(var(--muted) / 0.5);
  border-radius: 12px 12px 0 0;
  cursor: grab;
  touch-action: none;
}

.ai-panel-mobile-sheet .ai-panel-header {
  cursor: pointer;
  touch-action: auto;
}

.ai-panel-dragging .ai-panel-header {
  cursor: grabbing;
}

.ai-panel [data-ai-panel-no-drag] {
  cursor: auto;
  touch-action: auto;
}

.ai-panel-resize-edge-bottom::after {
  content: "";
  position: absolute;
  left: 50%;
  bottom: 3px;
  width: 36px;
  height: 3px;
  transform: translateX(-50%);
  border-radius: 999px;
  background: hsl(var(--border));
}

.ai-panel:not(.ai-panel-mobile-sheet) .ai-panel-title {
  cursor: grab;
}

/* Fills the free space between the title and the header controls. The header
   drags the panel; only the close button dismisses it. */
.ai-panel-title {
  display: flex;
  flex: 1;
  min-width: 0;
  align-items: center;
  justify-content: flex-start;
  gap: 8px;
  padding: 4px 6px;
  margin: -4px 0 -4px -6px;
  border-radius: 6px;
  cursor: grab;
}

.ai-panel-config {
  padding: 10px 12px;
  border-bottom: 1px solid hsl(var(--border));
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.config-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.config-row .config-label {
  width: 70px;
  flex-shrink: 0;
}

.config-label {
  font-size: 12px;
  color: hsl(var(--muted-foreground));
  white-space: nowrap;
}

/* Holds the thread and, over its lower edge, the arrow back to the latest message. */
.ai-messages-region {
  position: relative;
  display: flex;
  flex: 1;
  flex-direction: column;
  min-height: 0;
}

.ai-messages {
  flex: 1;
  overflow-y: auto;
  padding: 12px;
  min-height: 0;
}

.empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  height: 100%;
  padding: 16px;
}

/* Node focus: a column so the quick actions sit at the bottom. */
.ai-messages.ai-messages-node {
  display: flex;
  flex-direction: column;
}

.ai-messages.ai-messages-node > * {
  flex-shrink: 0;
}


.thinking-word-enter-active,
.thinking-word-leave-active {
  transition: opacity 180ms ease, transform 180ms ease;
}

.thinking-word-enter-from {
  opacity: 0;
  transform: translateY(3px);
}

.thinking-word-leave-to {
  opacity: 0;
  transform: translateY(-3px);
}

.empty-state.empty-state-node {
  height: auto;
  padding: 8px 16px 12px;
}

.ai-message-row {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-bottom: 10px;
}

.ai-message-row.user {
  justify-content: flex-end;
}

.ai-message-avatar {
  width: 28px;
  height: 28px;
  flex-shrink: 0;
  margin-top: 2px;
}

.ai-message {
  position: relative;
  /* The right padding keeps text clear of the copy button in the corner. */
  padding: 10px 38px 10px 14px;
  border-radius: 10px;
  flex: 1 1 auto;
  min-width: 0;
  max-width: 90%;
  font-size: 14px;
}

.ai-message.user {
  background: hsl(var(--primary));
  color: hsl(var(--primary-foreground));
}

.ai-message.assistant {
  background: hsl(var(--muted));
  color: hsl(var(--foreground));
}

.ai-message.user.yolo-report {
  padding: 0 2px;
  max-width: 100%;
  background: transparent;
  color: hsl(var(--muted-foreground));
}

.yolo-report-line {
  font-size: 12px;
  line-height: 1.4;
}

.message-content {
  line-height: 1.6;
  font-size: 14px;
  word-break: break-word;
}

.message-content :deep(.code-block) {
  margin: 12px 0;
  border-radius: 8px;
  overflow: hidden;
  background: hsl(var(--background));
  border: 1px solid hsl(var(--border));
}

.message-content :deep(.code-header) {
  padding: 6px 12px;
  font-size: 11px;
  font-weight: 500;
  text-transform: uppercase;
  letter-spacing: 0.5px;
  background: hsl(var(--muted));
  color: hsl(var(--muted-foreground));
  border-bottom: 1px solid hsl(var(--border));
}

.message-content :deep(pre) {
  margin: 0;
  padding: 12px;
  overflow-x: auto;
  max-height: 300px;
}

.message-content :deep(code) {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 12px;
  line-height: 1.5;
}

.message-content :deep(.inline-code) {
  background: hsl(var(--muted));
  padding: 2px 6px;
  border-radius: 4px;
  font-size: 12px;
}

.message-content :deep(strong) {
  font-weight: 600;
}

.message-content :deep(em) {
  font-style: italic;
}

.message-content :deep(.md-h2) {
  font-size: 16px;
  font-weight: 600;
  margin: 12px 0 8px 0;
}

.message-content :deep(.md-table-wrap) {
  margin: 12px 0;
  overflow-x: auto;
  border: 1px solid hsl(var(--border));
  border-radius: 8px;
  background: hsl(var(--background));
}

.message-content :deep(.md-table) {
  width: 100%;
  border-collapse: collapse;
  /* The bubble breaks words anywhere; in a table that would cut every narrow column mid-word. */
  word-break: normal;
  overflow-wrap: normal;
  font-size: 13px;
  line-height: 1.5;
}

.message-content :deep(.md-table th),
.message-content :deep(.md-table td) {
  padding: 6px 10px;
  border-bottom: 1px solid hsl(var(--border));
  text-align: left;
  vertical-align: top;
}

.message-content :deep(.md-table th) {
  background: hsl(var(--muted) / 0.6);
  font-weight: 600;
  white-space: nowrap;
}

.message-content :deep(.md-table tbody tr:last-child td) {
  border-bottom: none;
}

.message-content :deep(.md-h3) {
  font-size: 15px;
  font-weight: 600;
  margin: 10px 0 6px 0;
}

.message-content :deep(.md-h4) {
  font-size: 14px;
  font-weight: 600;
  margin: 8px 0 4px 0;
}

.message-content :deep(.md-list) {
  margin: 4px 0;
  padding-inline-start: 1.2em;
  list-style: disc outside;
}

.message-content :deep(.md-list > li + li) {
  margin-top: 2px;
}

.workflow-detected {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 8px;
  padding: 6px 10px;
  background: hsl(var(--primary) / 0.12);
  border: 1px solid hsl(var(--primary) / 0.24);
  border-radius: 6px;
  font-size: 12px;
  font-weight: 500;
  color: hsl(var(--foreground));
}

.workflow-detected svg {
  color: hsl(var(--primary));
}

.loading-indicator {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 12px;
  font-size: 14px;
  color: hsl(var(--muted-foreground));
}

.ai-input {
  position: relative;
  padding: 12px;
  border-top: 1px solid hsl(var(--border));
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.ai-input-resizing {
  user-select: none;
}

/* Straddles the input area's top border; dragging it up makes the message box taller. */
.ai-input-resize-handle {
  position: absolute;
  top: -5px;
  left: 0;
  right: 0;
  height: 10px;
  cursor: ns-resize;
  touch-action: none;
  z-index: 1;
}

.ai-input-resize-handle::after {
  content: "";
  position: absolute;
  top: 3px;
  left: 50%;
  width: 36px;
  height: 4px;
  border-radius: 999px;
  background: hsl(var(--border));
  transform: translateX(-50%);
  transition: background 0.15s;
}

.ai-input-resize-handle:hover::after,
.ai-input-resizing .ai-input-resize-handle::after {
  background: hsl(var(--primary) / 0.6);
}

.ai-textarea {
  width: 100%;
  resize: none;
  border: 1px solid hsl(var(--border));
  border-radius: 8px;
  padding: 10px 12px;
  font-size: 14px;
  background: hsl(var(--background));
  color: hsl(var(--foreground));
  line-height: 1.4;
}

.ai-textarea:focus {
  outline: none;
  border-color: hsl(var(--primary));
}

.ai-textarea:disabled {
  opacity: 0.5;
}

.ai-input-actions {
  display: flex;
  gap: 8px;
}

.ai-btn-primary {
  flex: 1;
  height: 36px;
  border-radius: 8px;
  border: none;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  background: hsl(var(--primary));
  color: hsl(var(--primary-foreground));
  font-size: 13px;
  font-weight: 500;
  transition: all 0.15s;
}

.ai-btn-primary:hover {
  opacity: 0.9;
}

.ai-btn-primary:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.ai-btn-primary.stop {
  background: hsl(var(--destructive));
  color: hsl(var(--destructive-foreground));
}

.ai-btn-secondary {
  height: 36px;
  padding: 0 12px;
  border-radius: 8px;
  border: 1px solid hsl(var(--border));
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  background: hsl(var(--background));
  color: hsl(var(--muted-foreground));
  font-size: 13px;
  font-weight: 500;
  transition: all 0.15s;
}

.ai-btn-secondary:hover {
  background: hsl(var(--muted));
  color: hsl(var(--foreground));
}

.ai-slide-enter-active,
.ai-slide-leave-active {
  transition: all 0.25s ease;
}

.ai-slide-enter-from,
.ai-slide-leave-to {
  opacity: 0;
  transform: translateY(20px) scale(0.95);
}

.parse-error-action {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 10px;
  padding: 10px;
  background: hsl(var(--destructive) / 0.1);
  border: 1px solid hsl(var(--destructive) / 0.3);
  border-radius: 8px;
}

.parse-error-message {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: hsl(var(--destructive));
}

.retry-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  height: 32px;
  padding: 0 14px;
  border-radius: 6px;
  border: none;
  cursor: pointer;
  background: hsl(var(--primary));
  color: hsl(var(--primary-foreground));
  font-size: 13px;
  font-weight: 500;
  transition: all 0.15s;
}

.retry-btn:hover {
  opacity: 0.9;
}

.retry-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.fade-enter-active,
.fade-leave-active {
  transition: opacity 0.2s ease;
}

.fade-enter-from,
.fade-leave-to {
  opacity: 0;
}

.mode-toggle {
  display: flex;
  border: 1px solid hsl(var(--border));
  border-radius: 6px;
  overflow: hidden;
  background: hsl(var(--background));
}

.mode-toggle-btn {
  padding: 2px 10px;
  font-size: 11px;
  font-weight: 500;
  color: hsl(var(--muted-foreground));
  background: transparent;
  border: none;
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
  line-height: 20px;
}

.mode-toggle-btn:hover {
  background: hsl(var(--muted) / 0.6);
  color: hsl(var(--foreground));
}

.mode-toggle-btn.active {
  background: hsl(var(--primary));
  color: hsl(var(--primary-foreground));
}

.debug-scroll-flash-success {
  animation: debug-scroll-flash-success 0.7s ease-out;
}

.debug-scroll-flash-error {
  animation: debug-scroll-flash-error 0.7s ease-out;
}

.debug-scroll-flash-warn {
  animation: debug-scroll-flash-warn 0.7s ease-out;
}

@keyframes debug-scroll-flash-success {
  0% {
    box-shadow:
      inset 0 0 0 9999px rgb(34 197 94 / 0.22),
      0 0 0 1px rgb(34 197 94 / 0.55);
  }

  100% {
    box-shadow:
      inset 0 0 0 9999px transparent,
      0 0 0 0 transparent;
  }
}

@keyframes debug-scroll-flash-error {
  0% {
    box-shadow:
      inset 0 0 0 9999px rgb(239 68 68 / 0.22),
      0 0 0 1px rgb(239 68 68 / 0.55);
  }

  100% {
    box-shadow:
      inset 0 0 0 9999px transparent,
      0 0 0 0 transparent;
  }
}

@keyframes debug-scroll-flash-warn {
  0% {
    box-shadow:
      inset 0 0 0 9999px rgb(234 179 8 / 0.22),
      0 0 0 1px rgb(234 179 8 / 0.55);
  }

  100% {
    box-shadow:
      inset 0 0 0 9999px transparent,
      0 0 0 0 transparent;
  }
}
</style>
