import { computed, ref, shallowRef, watch } from "vue";
import { defineStore } from "pinia";
import axios from "axios";

import { buildLegacyWebhookBody, getHistoryWebhookBody, parseWebhookJson, stringifyWebhookJson } from "@/lib/webhookBody";
import { getLatestNodeResultForNode } from "@/lib/executionLog";
import { hasFailedHistoryNodes } from "@/lib/historyRerunPins";
import { approvalStepProblems } from "@/lib/approvalStep";
import { googleTriggerProblems } from "@/lib/googleTriggerConfig";
import { gmailTriggerProblems } from "@/lib/gmailTriggerConfig";
import { outlookTriggerProblems } from "@/lib/outlookTriggerConfig";
import { getHeymBoardOperation, isHeymChatOperation } from "@/lib/heymOperations";
import { EMAIL_SEND_NODE_LABELS, isEmailSendNodeType } from "@/lib/emailSendNodes";
import { getSentryOperationMetadata } from "@/lib/sentryExpressionFields";
import { replaceNodeLabelRefs } from "@/lib/utils";
import { workflowRunNodeIds } from "@/lib/workflowRunScope";
import {
  CHART_ACTION_HANDLE,
  CHART_ACTION_RESULT_TYPE_ERROR,
  chartActionValidationError,
  getChartActionResultIds,
  normalizeWorkflowEdges,
} from "@/lib/workflowEdges";
import { EncryptedRunLockedError, lastWrittenWorkflowRevision, workflowApi } from "@/services/api";
import { isTerminalStreamHttpStatus, StreamHttpError } from "@/lib/streamErrors";
import { isRevisionAfter, pickPreferredRevision } from "@/lib/workflowRevision";
import { useToast } from "@/composables/useToast";
import type {
  AgentProgressEntry,
  AllExecutionHistoryEntry,
  AllExecutionHistoryEntryLight,
  ExecutionHistoryEntry,
  ExecutionResult,
  FileUploadSlotStatus,
  HighlightPayload,
  LLMBatchProgressEntry,
  NodeResult,
  ServerExecutionHistory,
  Workflow,
  WorkflowEdge,
  WorkflowNode,
} from "@/types/workflow";

export interface ValidationError {
  nodeId: string;
  nodeLabel: string;
  nodeType: string;
  message: string;
}

export interface ValidationResult {
  isValid: boolean;
  errors: ValidationError[];
}

interface HistoryState {
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
}

/** What canvas collaboration (features/collab) plugs into saving while the editor is open. */
export interface CollabStoreHooks {
  saveHeaders: (kind: "graph" | "metadata") => Record<string, string>;
  resolveConflict: (updatedAt: string | null) => Promise<boolean>;
  announceReload: () => void;
  /** True while this tab follows someone: it watches, it does not run. */
  isSpectating: () => boolean;
}

interface EvaluateLoopSelection {
  loopNodeId: string;
  iterationIndex: number;
}

export const useWorkflowStore = defineStore("workflow", () => {
  const currentWorkflow = ref<Workflow | null>(null);
  const nodes = ref<WorkflowNode[]>([]);
  const edges = ref<WorkflowEdge[]>([]);
  const chartActionResultIds = computed(() => getChartActionResultIds(nodes.value, edges.value));
  const selectedNodeId = ref<string | null>(null);
  const selectedNodeIds = ref<Set<string>>(new Set());
  const executionResult = ref<ExecutionResult | null>(null);
  const highlightPayload = computed<HighlightPayload | null>(
    () => executionResult.value?.highlight ?? null,
  );
  const nodeResults = shallowRef<NodeResult[]>([]);
  const executionHistoryList = ref<AllExecutionHistoryEntryLight[]>([]);
  const executionHistoryDetails = ref<Map<string, ExecutionHistoryEntry>>(
    new Map(),
  );
  const executionHistoryTotal = ref(0);
  const isHistoryLoading = ref(false);
  const isHistoryLoadingMore = ref(false);
  const isHistoryDetailLoading = ref(false);
  const currentExecutionId = ref<string | null>(null);
  const currentExecutionWorkflowId = ref<string | null>(null);
  const isExecuting = ref(false);
  const isObservingExecution = ref(false);
  const serverClockOffsetMs = ref(0);
  const isSaving = ref(false);
  const hasUnsavedChanges = ref(false);
  /**
   * A read share lets the user open and run a workflow but not change it. The backend rejects
   * the save with 403; this flag keeps the editor from offering edits it cannot persist.
   */
  const isReadOnly = computed(() => currentWorkflow.value?.permission === "read");
  const workflowLoadedAt = ref<string | null>(null);
  let collabHooks: CollabStoreHooks | null = null;
  // Bumped by every loadWorkflow, so live sync can reset its baseline to the loaded graph.
  const graphLoadSeq = ref(0);
  const staleSaveDialogOpen = ref(false);
  const staleSaveServerUpdatedAt = ref<string | null>(null);
  // A run that hit a stale-save conflict and is waiting on the dialog. Wrapped in an object so a
  // legitimately undefined body is still distinguishable from "no run pending".
  const pendingStaleSaveRun = ref<{
    body: unknown;
    targetNodeId?: string;
    pinnedOutputs?: Record<string, unknown>;
    triggerSource?: string;
  } | null>(null);
  const staleSaveBlockedARun = computed(() => pendingStaleSaveRun.value !== null);
  // "overwrite": this tab has edits that would replace the newer server version.
  // "reload": this tab has no edits, so it is simply showing an outdated workflow.
  const staleSaveMode = ref<"overwrite" | "reload">("overwrite");
  // Every node currently in flight. A set, not a single id: parallel branches and
  // orchestrator fan-out run several nodes at once.
  const runningNodeIds = ref<Set<string>>(new Set());
  const propertiesPanelOpen = ref(false);
  const propertiesPanelVisible = ref(false);
  const mobileNodeExecutionDetailNodeId = ref<string | null>(null);
  const mobileEditorTab = ref<"nodes" | "properties" | "run" | "more">("nodes");
  // A new object per request, so asking for the same node twice centers it twice.
  const canvasFocusRequest = shallowRef<{ nodeId: string } | null>(null);
  const analysisPanelOpen = ref(false);
  const analysisNoteEmpty = ref(true);

  async function refreshAnalysisNoteEmpty(): Promise<void> {
    const id = currentWorkflow.value?.id;
    if (!id) {
      analysisNoteEmpty.value = true;
      return;
    }
    try {
      const note = await workflowApi.getAnalysisNote(id);
      analysisNoteEmpty.value = note.content.trim() === "";
    } catch {
      analysisNoteEmpty.value = true;
    }
  }
  /** When true, workflow canvas global key handlers and editor undo should stay inactive (agent memory graph modal). */
  const agentMemoryGraphDialogOpen = ref(false);
  const propertiesPanelTab = ref<"properties" | "config">("config");
  /** When true, WorkflowCanvas skips syncing Vue Flow selection into the store (prevents reverting programmatic picks). */
  const suppressVueFlowSelectionEcho = ref(false);
  const focusField = ref<string | null>(null);
  /** When set, PropertiesPanel shows this `node_results` row for the selected node (timeline span pick). */
  const timelinePickedNodeResultIndex = ref<number | null>(null);
  /** Persists evaluator loop item selection even when there is no matching canvas result row yet. */
  const evaluateLoopSelection = ref<EvaluateLoopSelection | null>(null);
  /** When true, the next `propertiesPanelOpen` pulse skips `openPrimaryExpandDialogForSelectedNode`. */
  const skipPrimaryExpandOnNextPropertiesOpen = ref(false);
  const abortController = ref<AbortController | null>(null);
  const fileUploadPollAbortController = ref<AbortController | null>(null);
  const debugPanelHeight = ref(192);
  const nodeSearchQuery = ref("");
  const runUntilNodeId = ref<string | null>(null);
  const runInputFocusRequest = ref(0);
  const runInputText = ref("");
  const runInputValues = ref<Record<string, string>>({});
  const runInputJson = ref("{}");
  const pendingHistoryInputs = ref<Record<string, unknown> | null>(null);
  const pendingHistoryNodeResults = ref<NodeResult[] | null>(null);
  const pendingHistoryExecutionResult = ref<ExecutionResult | null>(null);

  // Tracks a past run brought onto the canvas from Execution History for quick re-run actions.
  const broughtHistoryExecutionId = ref<string | null>(null);
  const broughtHistoryNodeResults = ref<NodeResult[]>([]);
  const dirtyNodeIdsSinceHistoryBring = ref<Set<string>>(new Set());

  const broughtHistoryHasFailedNodes = computed<boolean>(() =>
    broughtHistoryExecutionId.value !== null &&
    hasFailedHistoryNodes(nodes.value, broughtHistoryNodeResults.value),
  );

  function dismissBroughtHistoryBar(): void {
    broughtHistoryExecutionId.value = null;
    broughtHistoryNodeResults.value = [];
    dirtyNodeIdsSinceHistoryBring.value = new Set();
  }
  const pendingConnectionSource = ref<{
    nodeId: string;
    handleId: string | null;
    handleType?: "source" | "target" | null;
  } | null>(null);

  const pendingInsertEdge = ref<{
    edgeId: string;
    sourceId: string;
    targetId: string;
    sourceHandle?: string;
    targetHandle?: string;
  } | null>(null);

  const agentProgressLogs = shallowRef<Map<string, AgentProgressEntry[]>>(
    new Map(),
  );
  const llmBatchProgressLogs = shallowRef<Map<string, LLMBatchProgressEntry[]>>(
    new Map(),
  );

  const allInputFields = computed(() => {
    const targetNodeIds = new Set(edges.value.map((edge) => edge.target));
    const startNodes = nodes.value.filter(
      (node) =>
        !targetNodeIds.has(node.id) &&
        node.type === "textInput" &&
        node.data.active !== false,
    );

    const fields: Array<{
      nodeId: string;
      nodeLabel: string;
      key: string;
      defaultValue: string;
    }> = [];

    for (const node of startNodes) {
      const nodeFields = node.data.inputFields || [];
      for (const field of nodeFields) {
        fields.push({
          nodeId: node.id,
          nodeLabel: node.data.label,
          key: field.key,
          defaultValue: field.defaultValue || "",
        });
      }
    }

    return fields;
  });

  const runUntilNode = computed(() => nodes.value.find((node) => node.id === runUntilNodeId.value) ?? null);

  watch(runUntilNode, (node) => {
    if (!node) runUntilNodeId.value = null;
  });

  /** Node the AI Assistant edits; the canvas AI button sets it and bumps the request. */
  const aiFocusNodeId = ref<string | null>(null);
  const aiFocusRequest = ref(0);
  const aiFocusNode = computed(() => nodes.value.find((node) => node.id === aiFocusNodeId.value) ?? null);

  watch(aiFocusNode, (node) => {
    if (!node) aiFocusNodeId.value = null;
  });

  /** Select a node and have the canvas center and zoom on it, from anywhere in the editor. */
  function goToNode(nodeId: string): void {
    // Phones list the nodes instead of drawing a canvas.
    mobileEditorTab.value = "nodes";
    selectNode(nodeId);
    canvasFocusRequest.value = { nodeId };
  }

  function focusAssistantOnNode(nodeId: string | null): void {
    aiFocusNodeId.value = nodeId;
    if (nodeId) aiFocusRequest.value += 1;
  }

  function getRunInputFields(targetNodeId?: string): typeof allInputFields.value {
    if (!targetNodeId) return allInputFields.value;
    const scope = workflowRunNodeIds(nodes.value, edges.value, targetNodeId);
    return allInputFields.value.filter((field) => scope.has(field.nodeId)
      && nodes.value.find((node) => node.id === field.nodeId)?.data.pinnedData == null);
  }

  const runInputFields = computed(() => getRunInputFields(runUntilNodeId.value ?? undefined));

  function prepareNodeRun(nodeId: string): boolean {
    const node = nodes.value.find((candidate) => candidate.id === nodeId);
    if (!node || node.type === "sticky" || isExecuting.value || isSaving.value) return false;
    runUntilNodeId.value = nodeId;
    const scope = workflowRunNodeIds(nodes.value, edges.value, nodeId);
    const needsInput = getRunInputFields(nodeId).length > 0
      || (webhookBodyMode.value === "generic" && nodes.value.some((candidate) =>
        scope.has(candidate.id) && candidate.type === "textInput" && candidate.data.active !== false
        && candidate.data.pinnedData == null));
    if (needsInput) {
      propertiesPanelTab.value = "config";
      runInputFocusRequest.value += 1;
    }
    return !needsInput;
  }

  const webhookBodyMode = computed(() => {
    return currentWorkflow.value?.webhook_body_mode || "legacy";
  });

  function buildLegacyExecutionBody(targetNodeId?: string): Record<string, string> {
    return buildLegacyWebhookBody(
      getRunInputFields(targetNodeId),
      runInputValues.value,
      runInputText.value,
    );
  }

  function resetRunInputJsonFromMode(): void {
    if (webhookBodyMode.value === "generic") {
      runInputJson.value = "{}";
      return;
    }

    runInputJson.value = stringifyWebhookJson(buildLegacyExecutionBody());
  }

  function clearRunInputs(): void {
    for (const key of Object.keys(runInputValues.value)) {
      delete runInputValues.value[key];
    }
    runInputText.value = "";
    resetRunInputJsonFromMode();
  }

  function buildExecutionRequestBody(targetNodeId?: string): unknown {
    if (webhookBodyMode.value === "generic") {
      return parseWebhookJson(runInputJson.value).value;
    }

    return buildLegacyExecutionBody(targetNodeId);
  }

  function loadHistoryInputs(
    inputs: Record<string, unknown>,
    historicalNodeResults?: NodeResult[],
    historicalExecutionResult?: ExecutionResult,
  ): void {
    const bodyInputs = getHistoryWebhookBody(inputs);
    if (webhookBodyMode.value === "generic") {
      runInputJson.value = stringifyWebhookJson(bodyInputs);
      Object.keys(runInputValues.value).forEach((key) => {
        delete runInputValues.value[key];
      });
      runInputText.value = "";
    } else {
      const fieldInputs =
        bodyInputs &&
        typeof bodyInputs === "object" &&
        !Array.isArray(bodyInputs)
          ? (bodyInputs as Record<string, unknown>)
          : {};

      const converted: Record<string, string> = {};
      for (const [key, value] of Object.entries(fieldInputs)) {
        if (typeof value === "string") {
          converted[key] = value;
        } else {
          converted[key] = JSON.stringify(value);
        }
      }

      Object.keys(runInputValues.value).forEach((key) => {
        delete runInputValues.value[key];
      });
      Object.assign(runInputValues.value, converted);
      runInputText.value = converted.text || "";
      runInputJson.value = stringifyWebhookJson(buildLegacyExecutionBody());
    }

    if (historicalExecutionResult) {
      executionResult.value = historicalExecutionResult;
      if (
        historicalExecutionResult.node_results &&
        historicalExecutionResult.node_results.length > 0
      ) {
        timelinePickedNodeResultIndex.value = null;
        nodeResults.value = historicalExecutionResult.node_results;
      }
    } else if (
      historicalNodeResults &&
      historicalNodeResults.length > 0 &&
      currentWorkflow.value
    ) {
      timelinePickedNodeResultIndex.value = null;
      nodeResults.value = historicalNodeResults;
      executionResult.value = {
        workflow_id: currentWorkflow.value.id,
        status: historicalNodeResults.some((r) => r.status === "error")
          ? "error"
          : "success",
        outputs: {},
        execution_time_ms: historicalNodeResults.reduce(
          (sum, r) => sum + r.execution_time_ms,
          0,
        ),
        node_results: historicalNodeResults,
      };
    } else if (historicalNodeResults && historicalNodeResults.length > 0) {
      timelinePickedNodeResultIndex.value = null;
      nodeResults.value = historicalNodeResults;
    }

    if (historicalExecutionResult || (historicalNodeResults && historicalNodeResults.length > 0)) {
      clearSelection();
    }

    const broughtId = historicalExecutionResult?.execution_history_id ?? null;
    const broughtStatus = historicalExecutionResult?.status;
    if (broughtId && broughtStatus !== "pending") {
      const snapshot =
        historicalExecutionResult?.node_results &&
        historicalExecutionResult.node_results.length > 0
          ? [...historicalExecutionResult.node_results]
          : historicalNodeResults
            ? [...historicalNodeResults]
            : [];
      broughtHistoryExecutionId.value = broughtId;
      broughtHistoryNodeResults.value = snapshot;
      dirtyNodeIdsSinceHistoryBring.value = new Set();
    }

    pendingHistoryInputs.value = null;
    pendingHistoryNodeResults.value = null;
    pendingHistoryExecutionResult.value = null;
  }

  // Cache edges before node deletion for auto-reconnect
  const pendingNodeDeletion = ref<string | null>(null);
  const cachedEdgesForReconnect = ref<WorkflowEdge[]>([]);

  const { showToast } = useToast();

  // Clipboard for copy/paste (supports multiple nodes)
  const clipboardNode = ref<WorkflowNode | null>(null);
  const clipboardNodes = ref<WorkflowNode[]>([]);
  const clipboardEdges = ref<WorkflowEdge[]>([]);

  // Undo/Redo history
  const history = ref<HistoryState[]>([]);
  const historyIndex = ref(-1);
  const maxHistorySize = 50;
  const isUndoRedo = ref(false);

  const canUndo = computed(() => historyIndex.value > 0);
  const canRedo = computed(() => historyIndex.value < history.value.length - 1);

  function saveToHistory(): void {
    if (isUndoRedo.value) return;

    // Remove any future history if we're not at the end
    if (historyIndex.value < history.value.length - 1) {
      history.value = history.value.slice(0, historyIndex.value + 1);
    }

    // Deep clone current state
    const state: HistoryState = {
      nodes: JSON.parse(JSON.stringify(nodes.value)),
      edges: JSON.parse(JSON.stringify(edges.value)),
    };

    history.value.push(state);

    // Limit history size
    if (history.value.length > maxHistorySize) {
      history.value.shift();
    }

    historyIndex.value = history.value.length - 1;
  }

  function undo(): void {
    if (!canUndo.value || isExecuting.value) return;

    isUndoRedo.value = true;
    historyIndex.value--;
    const state = history.value[historyIndex.value];
    nodes.value = JSON.parse(JSON.stringify(state.nodes));
    edges.value = JSON.parse(JSON.stringify(state.edges));
    hasUnsavedChanges.value = true;
    isUndoRedo.value = false;
  }

  function redo(): void {
    if (!canRedo.value || isExecuting.value) return;

    isUndoRedo.value = true;
    historyIndex.value++;
    const state = history.value[historyIndex.value];
    nodes.value = JSON.parse(JSON.stringify(state.nodes));
    edges.value = JSON.parse(JSON.stringify(state.edges));
    hasUnsavedChanges.value = true;
    isUndoRedo.value = false;
  }

  const selectedNode = computed(() => {
    if (!selectedNodeId.value) return null;
    return nodes.value.find((n) => n.id === selectedNodeId.value) || null;
  });

  const selectedNodes = computed(() => {
    return nodes.value.filter((n) => selectedNodeIds.value.has(n.id));
  });

  function convertServerHistoryToEntry(
    h: ServerExecutionHistory,
  ): ExecutionHistoryEntry {
    return {
      id: h.id,
      started_at: h.started_at,
      inputs: h.inputs,
      status: h.status as "running" | "success" | "error" | "pending" | "skipped" | "failed",
      recovered: h.recovered,
      encrypted: h.encrypted ?? false,
      result: {
        workflow_id: h.workflow_id,
        status: h.status as "success" | "error" | "pending",
        outputs: h.outputs,
        execution_time_ms: h.execution_time_ms,
        node_results: h.node_results || [],
        execution_history_id: h.id,
        highlight: h.highlight ?? null,
      },
    };
  }

  /** Shows an unlocked encrypted run in the history dialog for the rest of the session. */
  function applyUnlockedHistoryEntry(entry: AllExecutionHistoryEntry): void {
    const converted = convertServerHistoryToEntry({
      ...entry,
      workflow_id: entry.workflow_id ?? currentWorkflow.value?.id ?? "",
    });
    upsertExecutionHistoryEntry({ ...converted, trigger_source: entry.trigger_source, unlocked: true });
  }

  function upsertExecutionHistoryEntry(entry: ExecutionHistoryEntry): void {
    const nextDetails = new Map(executionHistoryDetails.value);
    nextDetails.set(entry.id, entry);
    executionHistoryDetails.value = nextDetails;

    const existingIndex = executionHistoryList.value.findIndex(
      (item) => item.id === entry.id,
    );
    if (existingIndex >= 0) {
      const nextList = [...executionHistoryList.value];
      const currentItem = nextList[existingIndex];
      nextList.splice(existingIndex, 1, {
        ...currentItem,
        workflow_id: entry.result?.workflow_id || currentItem.workflow_id,
        workflow_name:
          currentItem.workflow_name ||
          currentWorkflow.value?.name ||
          "Workflow",
        started_at: entry.started_at,
        status: entry.status,
        execution_time_ms: entry.result?.execution_time_ms || 0,
        trigger_source: entry.trigger_source ?? currentItem.trigger_source,
      });
      executionHistoryList.value = nextList;
      return;
    }

    if (executionHistoryList.value.length > 0 || executionHistoryTotal.value > 0) {
      executionHistoryList.value = [
        {
          id: entry.id,
          workflow_id: entry.result?.workflow_id || currentWorkflow.value?.id || null,
          workflow_name: currentWorkflow.value?.name || "Workflow",
          run_type: "workflow",
          started_at: entry.started_at,
          status: entry.status,
          execution_time_ms: entry.result?.execution_time_ms || 0,
          trigger_source: entry.trigger_source ?? null,
        },
        ...executionHistoryList.value,
      ];
      executionHistoryTotal.value += 1;
    }
  }

  async function fetchExecutionHistory(
    triggerSource?: string,
    {
      keepDetails = false,
      search,
      instanceId,
      status,
    }: { keepDetails?: boolean; search?: string; instanceId?: string; status?: string } = {},
  ): Promise<void> {
    const workflowId = currentWorkflow.value?.id;
    if (!workflowId) return;
    isHistoryLoading.value = true;
    try {
      const { total, items } = await workflowApi.getHistory(
        workflowId,
        50,
        0,
        search,
        triggerSource,
        instanceId,
        status,
      );
      if (currentWorkflow.value?.id !== workflowId) return;
      executionHistoryList.value = items;
      executionHistoryTotal.value = total;
      if (!keepDetails) {
        // Unlocked runs stay unlocked while the list reloads, so a search can still find them.
        executionHistoryDetails.value = new Map(
          [...executionHistoryDetails.value].filter(([, entry]) => entry.unlocked),
        );
      }
    } catch {
      if (currentWorkflow.value?.id !== workflowId) return;
      executionHistoryList.value = [];
      executionHistoryTotal.value = 0;
    } finally {
      if (currentWorkflow.value?.id === workflowId) {
        isHistoryLoading.value = false;
      }
    }
  }

  async function fetchMoreExecutionHistory(
    triggerSource?: string,
    { search, instanceId, status }: { search?: string; instanceId?: string; status?: string } = {},
  ): Promise<void> {
    const workflowId = currentWorkflow.value?.id;
    if (!workflowId) return;
    if (isHistoryLoadingMore.value) return;
    if (executionHistoryList.value.length >= executionHistoryTotal.value) return;
    isHistoryLoadingMore.value = true;
    try {
      const { total, items } = await workflowApi.getHistory(
        workflowId,
        50,
        executionHistoryList.value.length,
        search,
        triggerSource,
        instanceId,
        status,
      );
      if (currentWorkflow.value?.id !== workflowId) return;
      executionHistoryList.value = [...executionHistoryList.value, ...items];
      executionHistoryTotal.value = total;
    } catch {
      // silently ignore — next scroll will retry
    } finally {
      if (currentWorkflow.value?.id === workflowId) {
        isHistoryLoadingMore.value = false;
      }
    }
  }

  async function fetchExecutionHistoryEntry(
    entryId: string,
    force = false,
  ): Promise<ExecutionHistoryEntry | null> {
    const workflowId = currentWorkflow.value?.id;
    if (!workflowId) return null;
    const known = executionHistoryDetails.value.get(entryId);
    const cached = !force ? known : undefined;
    if (cached) return cached;
    if (known?.unlocked) {
      // An unlocked run stays unlocked on refresh; re-reading it is audited like the first time.
      try {
        return await refreshUnlockedEntry(entryId);
      } catch {
        return null;
      }
    }
    isHistoryDetailLoading.value = true;
    try {
      const serverHistory = await workflowApi.getWorkflowHistoryEntry(
        workflowId,
        entryId,
      );
      if (currentWorkflow.value?.id !== workflowId) return null;
      const entry = convertServerHistoryToEntry(serverHistory);
      upsertExecutionHistoryEntry(entry);
      return entry;
    } catch {
      return null;
    } finally {
      if (currentWorkflow.value?.id === workflowId) {
        isHistoryDetailLoading.value = false;
      }
    }
  }

  function applyExecutionResultSnapshot(
    result: ExecutionResult,
    options?: { preserveSelection?: boolean },
  ): void {
    if (!isWorkflowOpen(result.workflow_id)) return;
    executionResult.value = result;
    timelinePickedNodeResultIndex.value = null;
    nodeResults.value = result.node_results || [];
    clearNodeStatuses();

    const completedNodeIds = new Set(
      (result.node_results || []).map((nodeResult) => nodeResult.node_id),
    );

    for (const nodeResult of result.node_results || []) {
      setNodeStatus(
        nodeResult.node_id,
        nodeResult.status as "success" | "error" | "pending" | "skipped",
      );
    }

    for (const node of nodes.value) {
      if (!completedNodeIds.has(node.id)) {
        const currentStatus = node.data.status;
        if (currentStatus === "running" || currentStatus === "pending") {
          setNodeStatus(node.id, "skipped");
        }
      }
    }

    isExecuting.value = false;
    runningNodeIds.value.clear();
    abortController.value = null;
    currentExecutionId.value = result.execution_history_id || null;
    currentExecutionWorkflowId.value = null;
    if (!options?.preserveSelection) {
      clearSelection();
    }
  }

  function applyExecutionHistoryEntry(entry: ExecutionHistoryEntry): void {
    if (!entry.result || !isWorkflowOpen(entry.result.workflow_id)) return;
    upsertExecutionHistoryEntry(entry);
    const result: ExecutionResult = {
      ...entry.result,
      execution_history_id: entry.id,
    };
    loadHistoryInputs(entry.inputs, result.node_results, result);
    applyExecutionResultSnapshot(result);
  }

  async function loadWorkflow(id: string): Promise<void> {
    runUntilNodeId.value = null;
    if (currentExecutionWorkflowId.value && currentExecutionWorkflowId.value !== id) {
      // The backend keeps the run alive, but this canvas must stop consuming its stream before
      // another workflow is loaded. Otherwise late events from the old run mutate the new canvas.
      abortController.value?.abort();
      abortController.value = null;
      isExecuting.value = false;
      isObservingExecution.value = false;
      currentExecutionId.value = null;
      currentExecutionWorkflowId.value = null;
    }
    const activeExecutionId =
      isExecuting.value && currentExecutionWorkflowId.value === id
        ? currentExecutionId.value
        : null;
    const workflow = await workflowApi.get(id);
    const loadedNodes = workflow.nodes || [];
    const loadedEdges = normalizeWorkflowEdges(workflow.edges, loadedNodes);
    const preserveActiveExecution =
      activeExecutionId !== null &&
      isExecuting.value &&
      currentExecutionWorkflowId.value === id &&
      currentExecutionId.value === activeExecutionId;
    const activeNodeRuntime = preserveActiveExecution
      ? new Map(
          nodes.value.map((node) => [
            node.id,
            {
              status: node.data.status,
              retryAttempt: node.data.retryAttempt,
              batchRuntimeStatus: node.data.batchRuntimeStatus,
              batchRuntimeRawStatus: node.data.batchRuntimeRawStatus,
              batchRuntimeRequestCounts: node.data.batchRuntimeRequestCounts,
            },
          ]),
        )
      : null;
    if (activeNodeRuntime) {
      for (const node of loadedNodes) {
        const runtime = activeNodeRuntime.get(node.id);
        if (!runtime) continue;
        node.data = { ...node.data, ...runtime };
      }
    }
    currentWorkflow.value = { ...workflow, nodes: loadedNodes, edges: loadedEdges };
    nodes.value = loadedNodes;
    edges.value = loadedEdges;
    workflowLoadedAt.value = workflow.updated_at;
    void refreshAnalysisNoteEmpty();
    hasUnsavedChanges.value = false;
    timelinePickedNodeResultIndex.value = null;
    clearEvaluateLoopSelection();
    executionHistoryList.value = [];
    executionHistoryDetails.value = new Map();
    executionHistoryTotal.value = 0;
    isHistoryLoading.value = false;
    isHistoryLoadingMore.value = false;
    isHistoryDetailLoading.value = false;
    if (!preserveActiveExecution) {
      dismissBroughtHistoryBar();
      clearRunInputs();
      executionResult.value = null;
      nodeResults.value = [];
      agentProgressLogs.value = new Map();
      llmBatchProgressLogs.value = new Map();
      isExecuting.value = false;
      isObservingExecution.value = false;
      abortController.value = null;
      currentExecutionId.value = null;
      currentExecutionWorkflowId.value = null;
      clearNodeStatuses();
    } else {
      // Taken before the reset below, which clears the set as it marks nodes pending.
      const stillRunningNodeIds = [...runningNodeIds.value];
      nodes.value.forEach((node) => setNodeStatus(node.id, "pending"));
      for (const nodeResult of nodeResults.value) {
        setNodeStatus(
          nodeResult.node_id,
          nodeResult.status as "success" | "error" | "pending" | "skipped",
        );
      }
      for (const nodeId of stillRunningNodeIds) {
        setNodeStatus(nodeId, "running");
      }
    }

    history.value = [
      {
        nodes: JSON.parse(JSON.stringify(nodes.value)),
        edges: JSON.parse(JSON.stringify(edges.value)),
      },
    ];
    historyIndex.value = 0;
    graphLoadSeq.value += 1;
  }

  function knownWorkflowRevision(id: string): string | null {
    return pickPreferredRevision(
      lastWrittenWorkflowRevision(id),
      workflowLoadedAt.value,
    );
  }

  /** Returns false when graph validation or a concurrent edit blocks the save. */
  async function saveWorkflow(): Promise<boolean> {
    const wf = currentWorkflow.value;
    if (!wf || isReadOnly.value) return false;
    return _executeSave(knownWorkflowRevision(wf.id));
  }

  /**
   * Send the save. Passing `baseUpdatedAt` asks the server to reject the write when someone else
   * has changed the workflow since; the check rides along with the write so a save is never lost
   * to an extra round trip, and there is no window between checking and saving.
   */
  async function _executeSave(
    baseUpdatedAt: string | null = null,
    retriedAfterPeerSave = false,
  ): Promise<boolean> {
    const wf = currentWorkflow.value;
    if (!wf) return false;

    const actionError = chartActionValidationError(nodes.value, edges.value);
    if (actionError) {
      showToast(actionError, "error");
      return false;
    }

    isSaving.value = true;
    try {
      const updated = await workflowApi.update(
        wf.id,
        {
          nodes: nodes.value,
          edges: edges.value,
          ...(baseUpdatedAt ? { base_updated_at: baseUpdatedAt } : {}),
        },
        collabHooks?.saveHeaders("graph"),
      );
      workflowLoadedAt.value = updated.updated_at;
      hasUnsavedChanges.value = false;
      return true;
    } catch (error: unknown) {
      if (!isStaleSaveConflict(error)) throw error;
      const conflictAt = conflictUpdatedAt(error);
      // A peer on the same canvas saved the shared draft a moment earlier: save on top of it.
      if (!retriedAfterPeerSave && collabHooks && (await collabHooks.resolveConflict(conflictAt))) {
        return _executeSave(conflictAt, true);
      }
      // Keep hasUnsavedChanges true: the edits are still only in this tab.
      staleSaveMode.value = "overwrite";
      staleSaveServerUpdatedAt.value = conflictAt;
      staleSaveDialogOpen.value = true;
      return false;
    } finally {
      isSaving.value = false;
    }
  }

  function isStaleSaveConflict(error: unknown): boolean {
    return axios.isAxiosError(error) && error.response?.status === 409;
  }

  function conflictUpdatedAt(error: unknown): string | null {
    if (!axios.isAxiosError(error)) return null;
    const detail = error.response?.data?.detail as { updated_at?: string } | undefined;
    return detail?.updated_at ?? null;
  }

  /** Save regardless of the conflict, then resume the run that was waiting on it, if any. */
  async function forceSaveWorkflow(): Promise<void> {
    staleSaveDialogOpen.value = false;
    staleSaveServerUpdatedAt.value = null;
    const pendingRun = pendingStaleSaveRun.value;
    pendingStaleSaveRun.value = null;
    const saved = await _executeSave();
    if (saved && pendingRun) {
      await executeWorkflow(pendingRun.body, pendingRun.targetNodeId, {
        pinnedOutputs: pendingRun.pinnedOutputs,
        triggerSource: pendingRun.triggerSource,
      });
    }
  }

  /** Dismiss the conflict, keeping the local edits — and abandon any run that was waiting. */
  function cancelStaleSave(): void {
    staleSaveDialogOpen.value = false;
    staleSaveServerUpdatedAt.value = null;
    pendingStaleSaveRun.value = null;
  }

  /** Pull the newer server version into this tab, then resume the run that was waiting. */
  async function reloadStaleWorkflowAndRun(): Promise<void> {
    staleSaveDialogOpen.value = false;
    staleSaveServerUpdatedAt.value = null;
    const pendingRun = pendingStaleSaveRun.value;
    pendingStaleSaveRun.value = null;
    const wf = currentWorkflow.value;
    if (!wf) return;
    collabHooks?.announceReload();
    await loadWorkflow(wf.id);
    if (pendingRun) {
      await executeWorkflow(pendingRun.body, pendingRun.targetNodeId, {
        pinnedOutputs: pendingRun.pinnedOutputs,
        triggerSource: pendingRun.triggerSource,
      });
    }
  }

  /**
   * Server `updated_at` when another tab or user has saved since this tab last loaded or wrote,
   * else null. Only used on the run path when there is nothing to save — with no write to race,
   * the extra request cannot cost anyone their work.
   */
  async function outOfDateServerRevision(id: string): Promise<string | null> {
    try {
      const fresh = await workflowApi.get(id);
      const known = knownWorkflowRevision(id);
      if (!known) return null;
      return isRevisionAfter(fresh.updated_at, known) ? fresh.updated_at : null;
    } catch {
      // A failed check must never block a run.
      return null;
    }
  }

  function setCollabHooks(hooks: CollabStoreHooks | null): void {
    collabHooks = hooks;
  }

  /** A peer's live edit. Not an undo step of this canvas; the undo snapshots are rebased. */
  function applyRemoteGraph(
    nextNodes: WorkflowNode[],
    nextEdges: WorkflowEdge[],
    rebase: (states: HistoryState[]) => HistoryState[],
  ): void {
    nodes.value = nextNodes;
    edges.value = nextEdges;
    history.value = rebase(history.value);
    hasUnsavedChanges.value = true;
  }

  /** A following tab undoing what a replayed click changed; the room's graph stays as it was. */
  function revertLocalGraph(nextNodes: WorkflowNode[], nextEdges: WorkflowEdge[]): void {
    nodes.value = nextNodes;
    edges.value = nextEdges;
  }

  /** A late joiner adopting the room's unsaved draft. */
  function replaceGraphFromPeer(nextNodes: WorkflowNode[], nextEdges: WorkflowEdge[]): void {
    nodes.value = nextNodes;
    edges.value = nextEdges;
    hasUnsavedChanges.value = true;
    history.value = [
      {
        nodes: JSON.parse(JSON.stringify(nextNodes)),
        edges: JSON.parse(JSON.stringify(nextEdges)),
      },
    ];
    historyIndex.value = 0;
  }

  /** A peer saved the shared draft. `matchesLocal` is null when the save carried no hash. */
  function adoptPeerSave(updatedAt: string | null, matchesLocal: boolean | null): void {
    if (updatedAt) workflowLoadedAt.value = updatedAt;
    if (matchesLocal === true) hasUnsavedChanges.value = false;
  }

  /** Re-read settings after a peer's save; nodes and edges stay live. */
  async function refreshWorkflowSettings(): Promise<void> {
    const wf = currentWorkflow.value;
    if (!wf) return;
    try {
      const fresh = await workflowApi.get(wf.id);
      if (currentWorkflow.value?.id !== fresh.id) return;
      currentWorkflow.value = { ...fresh, nodes: nodes.value, edges: edges.value };
    } catch {
      // Keep the settings shown; the next save or reload brings them in.
    }
  }

  /** Someone saved outside the canvas while this tab has unsaved edits. */
  function openExternalSaveConflict(updatedAt: string | null): void {
    staleSaveMode.value = "overwrite";
    staleSaveServerUpdatedAt.value = updatedAt;
    staleSaveDialogOpen.value = true;
  }

  async function updateMetadata(name: string, description: string | null): Promise<void> {
    if (!currentWorkflow.value) return;

    const previousName = currentWorkflow.value.name;
    const previousDescription = currentWorkflow.value.description;
    const descriptionChanged = (description ?? null) !== (previousDescription ?? null);
    const payload: { name: string; description?: string | null } = { name };
    if (descriptionChanged) {
      payload.description = description;
    }
    currentWorkflow.value = {
      ...currentWorkflow.value,
      name,
      ...(descriptionChanged ? { description } : {}),
    };

    try {
      const updated = await workflowApi.update(
        currentWorkflow.value.id,
        payload,
        collabHooks?.saveHeaders("metadata"),
      );
      currentWorkflow.value = updated;
    } catch {
      currentWorkflow.value = { ...currentWorkflow.value, name: previousName, description: previousDescription };
      showToast("Failed to update workflow", "error", 3000);
    }
  }

  function generateUniqueNodeLabel(baseLabel: string): string {
    const existingLabels = new Set(nodes.value.map((n) => n.data.label));

    if (!existingLabels.has(baseLabel)) {
      return baseLabel;
    }

    const baseName = baseLabel.replace(/\d+$/, "");
    let counter = 1;
    let newLabel = `${baseName}${counter}`;

    while (existingLabels.has(newLabel)) {
      counter++;
      newLabel = `${baseName}${counter}`;
    }

    return newLabel;
  }

  function addNode(node: WorkflowNode): void {
    saveToHistory();
    const uniqueLabel = generateUniqueNodeLabel(node.data.label);
    node.data = { ...node.data, label: uniqueLabel };
    nodes.value.push(node);
    hasUnsavedChanges.value = true;
  }

  function isAgentOrchestrator(nodeId: string): boolean {
    const node = nodes.value.find((n) => n.id === nodeId);
    if (!node) return false;
    return node.type === "agent" && node.data?.isOrchestrator === true;
  }

  function isEdgeAllowed(edge: WorkflowEdge): boolean {
    const sourceNode = nodes.value.find((n) => n.id === edge.source);
    const targetNode = nodes.value.find((n) => n.id === edge.target);
    if (!sourceNode || !targetNode) return true;

    if (edge.sourceHandle === CHART_ACTION_HANDLE) {
      return sourceNode.type === "chartOutput" && sourceNode.data.chartType === "html" &&
        edge.source !== edge.target && edge.targetHandle !== "tool-input" &&
        !edges.value.some((existing) => existing.id !== edge.id &&
          existing.source === edge.source && existing.sourceHandle === CHART_ACTION_HANDLE);
    }

    const isAgentToAgent = sourceNode.type === "agent" && targetNode.type === "agent";
    if (isAgentToAgent && !isAgentOrchestrator(sourceNode.id)) {
      return false;
    }

    return true;
  }

  const NON_CONFIG_NODE_DATA_KEYS = new Set([
    "pinnedData",
    "status",
    "retryAttempt",
    "batchRuntimeStatus",
    "batchRuntimeRawStatus",
    "batchRuntimeRequestCounts",
  ]);

  function updateNode(id: string, data: Partial<WorkflowNode["data"]>): void {
    const node = nodes.value.find((n) => n.id === id);
    if (node) {
      if (data.chartType !== undefined && data.chartType !== "html" && chartActionResultIds.value.has(id)) {
        showToast(CHART_ACTION_RESULT_TYPE_ERROR, "error");
        return;
      }
      saveToHistory();
      node.data = { ...node.data, ...data };
      hasUnsavedChanges.value = true;
      if (
        broughtHistoryExecutionId.value !== null &&
        Object.keys(data).some((key) => !NON_CONFIG_NODE_DATA_KEYS.has(key))
      ) {
        const nextDirty = new Set(dirtyNodeIdsSinceHistoryBring.value);
        nextDirty.add(id);
        dirtyNodeIdsSinceHistoryBring.value = nextDirty;
      }
    }
  }

  function canTogglePin(nodeId: string): boolean {
    if (isReadOnly.value) return false;
    const node = nodes.value.find((n) => n.id === nodeId);
    if (!node) return false;
    if (node.data.pinnedData) return true;
    const result = getLatestNodeResultForNode(nodeResults.value, nodeId);
    return !!result;
  }

  function togglePinnedData(nodeId: string): void {
    if (isReadOnly.value) return;
    const node = nodes.value.find((n) => n.id === nodeId);
    if (!node) return;

    if (node.data.pinnedData) {
      updateNode(nodeId, { pinnedData: null });
      return;
    }

    const result = getLatestNodeResultForNode(nodeResults.value, nodeId);
    if (!result) return;

    updateNode(nodeId, { pinnedData: result.output });
  }

  function togglePinnedDataForNodes(
    targetNodes: WorkflowNode[],
  ): { changed: boolean; action: "pinned" | "unpinned" | "noop"; count: number } {
    if (isReadOnly.value || targetNodes.length === 0) {
      return { changed: false, action: "noop", count: 0 };
    }

    const currentlyPinned = targetNodes.filter((n) => n.data.pinnedData != null);
    if (currentlyPinned.length > 0) {
      saveToHistory();
      for (const node of currentlyPinned) {
        node.data = { ...node.data, pinnedData: null };
      }
      hasUnsavedChanges.value = true;
      const count = currentlyPinned.length;
      showToast(`Unpinned ${count} ${count === 1 ? "node" : "nodes"}`, "info", 2000);
      return { changed: true, action: "unpinned", count };
    }

    const pinnable: Array<{ node: WorkflowNode; output: Record<string, unknown> }> = [];
    for (const node of targetNodes) {
      if (node.type === "sticky") continue;
      const result = getLatestNodeResultForNode(nodeResults.value, node.id);
      if (result && result.status === "success" && result.output !== undefined) {
        pinnable.push({ node, output: result.output });
      }
    }

    if (pinnable.length === 0) {
      return { changed: false, action: "noop", count: 0 };
    }

    saveToHistory();
    for (const { node, output } of pinnable) {
      node.data = {
        ...node.data,
        pinnedData: JSON.parse(JSON.stringify(output)) as Record<string, unknown>,
      };
    }
    hasUnsavedChanges.value = true;
    const count = pinnable.length;
    showToast(`Pinned ${count} ${count === 1 ? "node" : "nodes"}`, "info", 2000);
    return { changed: true, action: "pinned", count };
  }

  function toggleAllPinnedData(): {
    changed: boolean;
    action: "pinned" | "unpinned" | "noop";
    count: number;
  } {
    return togglePinnedDataForNodes(nodes.value);
  }

  function toggleSelectedNodesPinnedData(): {
    changed: boolean;
    action: "pinned" | "unpinned" | "noop";
    count: number;
  } {
    if (selectedNodeIds.value.size === 0) {
      return { changed: false, action: "noop", count: 0 };
    }
    const selectedNodes = nodes.value.filter((n) => selectedNodeIds.value.has(n.id));
    return togglePinnedDataForNodes(selectedNodes);
  }

  function toggleNodeActive(id: string): void {
    const node = nodes.value.find((n) => n.id === id);
    if (node) {
      saveToHistory();
      const currentActive = node.data.active !== false;
      node.data = { ...node.data, active: !currentActive };
      hasUnsavedChanges.value = true;
    }
  }

  function toggleSelectedNodesActive(): void {
    if (selectedNodeIds.value.size === 0) return;

    saveToHistory();

    const selectedNodes = nodes.value.filter((n) =>
      selectedNodeIds.value.has(n.id),
    );

    const allActive = selectedNodes.every((n) => n.data.active !== false);
    const newActiveState = !allActive;

    for (const node of selectedNodes) {
      node.data = { ...node.data, active: newActiveState };
    }

    hasUnsavedChanges.value = true;
  }

  function prepareNodeDeletion(id: string): void {
    pendingNodeDeletion.value = id;
    cachedEdgesForReconnect.value = edges.value.filter(
      (e) => e.source === id || e.target === id,
    );
  }

  function removeNode(id: string): void {
    saveToHistory();

    const edgesToUse =
      pendingNodeDeletion.value === id &&
      cachedEdgesForReconnect.value.length > 0
        ? cachedEdgesForReconnect.value
        : edges.value.filter((e) => e.source === id || e.target === id);

    const incomingEdges = edgesToUse.filter((e) => e.target === id);
    const outgoingEdges = edgesToUse.filter((e) => e.source === id);

    // Auto-reconnect: connect each source to each target
    const newEdges: WorkflowEdge[] = [];
    incomingEdges.forEach((incoming) => {
      outgoingEdges.forEach((outgoing) => {
        // Check if this connection already exists
        const exists = edges.value.some(
          (e) => e.source === incoming.source && e.target === outgoing.target,
        );
        const alreadyInNew = newEdges.some(
          (e) => e.source === incoming.source && e.target === outgoing.target,
        );
        if (!exists && !alreadyInNew) {
          const candidate: WorkflowEdge = {
            id: `edge_${incoming.source}_${outgoing.target}_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
            source: incoming.source,
            target: outgoing.target,
            sourceHandle: incoming.sourceHandle,
            targetHandle: outgoing.targetHandle,
          };
          if (isEdgeAllowed(candidate)) {
            newEdges.push(candidate);
          }
        }
      });
    });

    nodes.value = nodes.value.filter((n) => n.id !== id);
    edges.value = edges.value.filter((e) => e.source !== id && e.target !== id);
    edges.value.push(...newEdges);

    if (pendingNodeDeletion.value === id) {
      pendingNodeDeletion.value = null;
      cachedEdgesForReconnect.value = [];
    }

    if (selectedNodeId.value === id) {
      selectedNodeId.value = null;
    }
    hasUnsavedChanges.value = true;
  }

  function addEdge(edge: WorkflowEdge): void {
    if (!isEdgeAllowed(edge)) return;
    const exists = edges.value.some(
      (e) => e.source === edge.source && e.target === edge.target,
    );
    if (!exists) {
      const actionError = chartActionValidationError(nodes.value, [...edges.value, edge]);
      if (actionError) {
        showToast(actionError, "error");
        return;
      }
      saveToHistory();
      edges.value.push(edge);
      hasUnsavedChanges.value = true;
    }
  }

  function removeEdge(id: string): void {
    saveToHistory();
    edges.value = edges.value.filter((e) => e.id !== id);
    hasUnsavedChanges.value = true;
  }

  function applyClipboardData(nodesToCopy: WorkflowNode[], edgesToCopy: WorkflowEdge[]): void {
    clipboardNodes.value = JSON.parse(JSON.stringify(nodesToCopy));
    clipboardEdges.value = JSON.parse(JSON.stringify(edgesToCopy));
    clipboardNode.value = nodesToCopy.length === 1 ? clipboardNodes.value[0] : null;
    const count = nodesToCopy.length;
    const label = count === 1 ? nodesToCopy[0].data.label || "node" : `${count} nodes`;
    void navigator.clipboard
      .writeText(JSON.stringify({ heym: true, nodes: clipboardNodes.value, edges: clipboardEdges.value }))
      .catch(() => undefined);
    showToast(`Copied ${label}`, "success", 2000);
  }

  function copyNode(): void {
    if (selectedNodeIds.value.size > 1) {
      const nodesToCopy = nodes.value.filter((n) => selectedNodeIds.value.has(n.id));
      const nodeIdSet = new Set(nodesToCopy.map((n) => n.id));
      const edgesToCopy = edges.value.filter((e) => nodeIdSet.has(e.source) && nodeIdSet.has(e.target));
      applyClipboardData(nodesToCopy, edgesToCopy);
      return;
    }
    if (!selectedNodeId.value) return;
    const node = nodes.value.find((n) => n.id === selectedNodeId.value);
    if (node) applyClipboardData([node], []);
  }

  function cutNode(): void {
    if (selectedNodeIds.value.size > 1) {
      copyNode();
      removeSelectedNodes();
      return;
    }
    if (!selectedNodeId.value) return;
    const node = nodes.value.find((n) => n.id === selectedNodeId.value);
    if (!node) return;
    applyClipboardData([node], []);
    removeNode(selectedNodeId.value);
  }

  async function pasteNode(): Promise<void> {
    try {
      const text = await navigator.clipboard.readText();
      const parsed = JSON.parse(text) as { heym?: boolean; nodes: WorkflowNode[]; edges: WorkflowEdge[] };
      if (parsed.heym && Array.isArray(parsed.nodes)) {
        clipboardNodes.value = parsed.nodes;
        clipboardEdges.value = parsed.edges || [];
        clipboardNode.value = parsed.nodes.length === 1 ? parsed.nodes[0] : null;
      }
    } catch {
      // clipboard read failed or non-heym content — use in-memory clipboard
    }

    if (clipboardNodes.value.length > 1) {
      pasteMultipleNodes();
      return;
    }

    if (!clipboardNode.value && clipboardNodes.value.length === 1) {
      clipboardNode.value = clipboardNodes.value[0];
    }

    if (!clipboardNode.value) return;

    const newNode: WorkflowNode = {
      id: `node_${Date.now()}_${Math.random().toString(36).substr(2, 9)}`,
      type: clipboardNode.value.type,
      position: {
        x: clipboardNode.value.position.x + 50,
        y: clipboardNode.value.position.y + 50,
      },
      data: { ...clipboardNode.value.data },
    };

    addNode(newNode);
    selectNode(newNode.id);
  }

  function pasteMultipleNodes(): void {
    if (clipboardNodes.value.length === 0) return;

    saveToHistory();

    const oldToNewIdMap = new Map<string, string>();
    const newNodes: WorkflowNode[] = [];

    for (const node of clipboardNodes.value) {
      const newId = `node_${Date.now()}_${Math.random().toString(36).substr(2, 9)}`;
      oldToNewIdMap.set(node.id, newId);

      const uniqueLabel = generateUniqueNodeLabel(node.data.label);
      const newNode: WorkflowNode = {
        id: newId,
        type: node.type,
        position: {
          x: node.position.x + 50,
          y: node.position.y + 50,
        },
        data: { ...node.data, label: uniqueLabel },
      };
      newNodes.push(newNode);
      nodes.value.push(newNode);
    }

    for (const edge of clipboardEdges.value) {
      const newSourceId = oldToNewIdMap.get(edge.source);
      const newTargetId = oldToNewIdMap.get(edge.target);
      if (newSourceId && newTargetId) {
        const newEdge: WorkflowEdge = {
          id: `edge_${newSourceId}_${newTargetId}_${Date.now()}`,
          source: newSourceId,
          target: newTargetId,
          sourceHandle: edge.sourceHandle,
          targetHandle: edge.targetHandle,
        };
        if (isEdgeAllowed(newEdge)) {
          edges.value.push(newEdge);
        }
      }
    }

    hasUnsavedChanges.value = true;
    selectNodes(newNodes.map((n) => n.id));
  }

  function selectNode(id: string | null): void {
    timelinePickedNodeResultIndex.value = null;
    selectedNodeId.value = id;
    if (id) {
      selectedNodeIds.value = new Set([id]);
    } else {
      selectedNodeIds.value = new Set();
    }
  }

  function selectNodes(ids: string[]): void {
    timelinePickedNodeResultIndex.value = null;
    selectedNodeIds.value = new Set(ids);
    selectedNodeId.value = ids.length > 0 ? ids[ids.length - 1] : null;
  }

  function setTimelinePickedNodeResultIndex(index: number | null): void {
    timelinePickedNodeResultIndex.value = index;
  }

  function setEvaluateLoopSelection(
    selection: EvaluateLoopSelection | null,
  ): void {
    evaluateLoopSelection.value = selection;
  }

  function clearEvaluateLoopSelection(): void {
    evaluateLoopSelection.value = null;
  }

  function setSuppressVueFlowSelectionEcho(value: boolean): void {
    suppressVueFlowSelectionEcho.value = value;
  }

  /** Registered by PropertiesPanel so Evaluate dialog graph Prev/Next can switch nodes reliably. */
  let expressionGraphNavigateHandler: ((payload: { targetNodeId: string }) => void) | null = null;

  function setExpressionGraphNavigateHandler(
    handler: ((payload: { targetNodeId: string }) => void) | null,
  ): void {
    expressionGraphNavigateHandler = handler;
  }

  function runExpressionGraphNavigate(payload: { targetNodeId: string }): void {
    expressionGraphNavigateHandler?.(payload);
  }

  /** Evaluate-dialog graph navigation landed on a node with no ExpressionInput fields (e.g. merge, textInput). */
  const expressionEvaluateFallbackOpen = ref(false);
  const expressionEvaluateFallbackNodeId = ref<string | null>(null);

  function openExpressionEvaluateFallbackDialog(nodeId: string): void {
    expressionEvaluateFallbackNodeId.value = nodeId;
    expressionEvaluateFallbackOpen.value = true;
  }

  function closeExpressionEvaluateFallbackDialog(): void {
    expressionEvaluateFallbackOpen.value = false;
    expressionEvaluateFallbackNodeId.value = null;
  }

  function addToSelection(id: string): void {
    timelinePickedNodeResultIndex.value = null;
    const newSet = new Set(selectedNodeIds.value);
    newSet.add(id);
    selectedNodeIds.value = newSet;
    selectedNodeId.value = id;
  }

  function removeFromSelection(id: string): void {
    timelinePickedNodeResultIndex.value = null;
    const newSet = new Set(selectedNodeIds.value);
    newSet.delete(id);
    selectedNodeIds.value = newSet;
    if (selectedNodeId.value === id) {
      const remaining = Array.from(newSet);
      selectedNodeId.value =
        remaining.length > 0 ? remaining[remaining.length - 1] : null;
    }
  }

  function toggleNodeSelection(id: string): void {
    if (selectedNodeIds.value.has(id)) {
      removeFromSelection(id);
    } else {
      addToSelection(id);
    }
  }

  function selectAllNodes(): void {
    const allIds = nodes.value.map((n) => n.id);
    selectNodes(allIds);
  }

  function clearSelection(): void {
    selectedNodeIds.value = new Set();
    selectedNodeId.value = null;
    timelinePickedNodeResultIndex.value = null;
    clearEvaluateLoopSelection();
  }

  function isNodeSelected(id: string): boolean {
    return selectedNodeIds.value.has(id);
  }

  function removeSelectedNodes(): void {
    if (selectedNodeIds.value.size === 0) return;

    saveToHistory();
    const idsToRemove = Array.from(selectedNodeIds.value);

    for (const id of idsToRemove) {
      const edgesToUse = edges.value.filter(
        (e) => e.source === id || e.target === id,
      );
      const incomingEdges = edgesToUse.filter((e) => e.target === id);
      const outgoingEdges = edgesToUse.filter((e) => e.source === id);

      const newEdges: WorkflowEdge[] = [];
      incomingEdges.forEach((incoming) => {
        if (idsToRemove.includes(incoming.source)) return;
        outgoingEdges.forEach((outgoing) => {
          if (idsToRemove.includes(outgoing.target)) return;
          const exists = edges.value.some(
            (e) => e.source === incoming.source && e.target === outgoing.target,
          );
          const alreadyInNew = newEdges.some(
            (e) => e.source === incoming.source && e.target === outgoing.target,
          );
          if (!exists && !alreadyInNew) {
            const candidate: WorkflowEdge = {
              id: `edge_${incoming.source}_${outgoing.target}_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
              source: incoming.source,
              target: outgoing.target,
              sourceHandle: incoming.sourceHandle,
              targetHandle: outgoing.targetHandle,
            };
            if (isEdgeAllowed(candidate)) {
              newEdges.push(candidate);
            }
          }
        });
      });

      nodes.value = nodes.value.filter((n) => n.id !== id);
      edges.value = edges.value.filter(
        (e) => e.source !== id && e.target !== id,
      );
      edges.value.push(...newEdges);
    }

    clearSelection();
    hasUnsavedChanges.value = true;
  }

  function updateNodePosition(
    id: string,
    position: { x: number; y: number },
  ): void {
    const node = nodes.value.find((n) => n.id === id);
    if (node) {
      node.position = position;
      hasUnsavedChanges.value = true;
    }
  }

  function setNodeStatus(
    id: string,
    status: "pending" | "running" | "success" | "error" | "skipped",
  ): void {
    const node = nodes.value.find((n) => n.id === id);
    if (node) {
      node.data = { ...node.data, status };
    }
    if (status === "running") {
      runningNodeIds.value.add(id);
    } else {
      runningNodeIds.value.delete(id);
    }
  }

  function appendLiveRunningNodeResult(nodeId: string, startedAtMs?: number): void {
    const existingRunningResult = nodeResults.value.some(
      (result) => result.node_id === nodeId && result.status === "running",
    );
    if (existingRunningResult) return;

    const node = nodes.value.find((candidate) => candidate.id === nodeId);
    const resolvedStartedAtMs =
      typeof startedAtMs === "number" && Number.isFinite(startedAtMs)
        ? startedAtMs
        : Date.now();
    nodeResults.value = [
      ...nodeResults.value,
      {
        node_id: nodeId,
        node_label: node?.data.label || nodeId,
        node_type: node?.type || "unknown",
        status: "running",
        output: {},
        execution_time_ms: 0,
        error: null,
        metadata: {
          started_at_ms: resolvedStartedAtMs,
          ended_at_ms: resolvedStartedAtMs,
        },
      },
    ];
  }

  function synchronizeServerClock(serverNowMs?: number): void {
    serverClockOffsetMs.value =
      typeof serverNowMs === "number" && Number.isFinite(serverNowMs)
        ? serverNowMs - Date.now()
        : 0;
  }

  function replaceLiveRunningNodeResult(nodeResult: NodeResult): void {
    const runningResultIndex = nodeResults.value.findIndex(
      (result) => result.node_id === nodeResult.node_id && result.status === "running",
    );
    if (runningResultIndex < 0) {
      nodeResults.value = [...nodeResults.value, nodeResult];
      return;
    }

    const nextResults = [...nodeResults.value];
    nextResults.splice(runningResultIndex, 1, nodeResult);
    nodeResults.value = nextResults;
  }

  function clearNodeStatuses(): void {
    nodes.value.forEach((node) => {
      if (
        node.data.status
        || node.data.batchRuntimeStatus
        || node.data.batchRuntimeRawStatus
        || node.data.batchRuntimeRequestCounts
      ) {
        node.data = {
          ...node.data,
          status: undefined,
          batchRuntimeStatus: undefined,
          batchRuntimeRawStatus: undefined,
          batchRuntimeRequestCounts: undefined,
        };
      }
    });
    runningNodeIds.value.clear();
  }

  function isWorkflowOpen(workflowId: string): boolean {
    return currentWorkflow.value?.id === workflowId;
  }

  function isActiveExecutionStream(
    workflowId: string,
    streamAbort: AbortController,
  ): boolean {
    return (
      !streamAbort.signal.aborted &&
      isWorkflowOpen(workflowId) &&
      currentExecutionWorkflowId.value === workflowId &&
      abortController.value === streamAbort
    );
  }

  function sleepWithWake(
    ms: number,
    signal: AbortSignal,
    hiddenMs?: number,
  ): Promise<void> {
    return new Promise((resolve) => {
      if (signal.aborted) {
        resolve();
        return;
      }

      let timer: ReturnType<typeof setTimeout> | null = null;

      const cleanup = (): void => {
        if (timer !== null) {
          clearTimeout(timer);
          timer = null;
        }
        signal.removeEventListener("abort", handleAbort);
        if (typeof document !== "undefined" && typeof document.removeEventListener === "function") {
          document.removeEventListener("visibilitychange", handleVisibilityChange);
        }
      };

      const handleAbort = (): void => {
        cleanup();
        resolve();
      };

      const handleVisibilityChange = (): void => {
        if (typeof document === "undefined") return;
        if (document.visibilityState === "visible") {
          cleanup();
          resolve();
        } else if (document.visibilityState === "hidden" && hiddenMs !== undefined) {
          if (timer !== null) {
            clearTimeout(timer);
          }
          timer = setTimeout(() => {
            cleanup();
            resolve();
          }, hiddenMs);
        }
      };

      signal.addEventListener("abort", handleAbort, { once: true });
      if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
        document.addEventListener("visibilitychange", handleVisibilityChange);
      }

      const initialMs =
        typeof document !== "undefined" &&
        document.visibilityState === "hidden" &&
        hiddenMs !== undefined
          ? hiddenMs
          : ms;

      timer = setTimeout(() => {
        cleanup();
        resolve();
      }, initialMs);
    });
  }

  /**
   * After a fileUploadTrigger workflow mints an upload link, the canvas run ends
   * with status "awaiting_file_upload". The actual file upload happens out of band
   * (the caller runs the returned curl) and triggers a separate run. Poll the slot
   * so the canvas advances to show that run's results once the file arrives.
   */
  async function pollFileUploadSlot(
    slotId: string,
    signal: AbortSignal,
    workflowId: string,
    expiresAtIso?: string,
  ): Promise<void> {
    let expiresAtMs: number | null = null;
    if (expiresAtIso) {
      const parsed = Date.parse(expiresAtIso);
      if (!Number.isNaN(parsed)) {
        expiresAtMs = parsed;
      }
    }

    const pollStartMs = Date.now();
    let isAcceptedUpload = false;
    let consumedAtMs: number | null = null;

    while (!signal.aborted) {
      if (!isWorkflowOpen(workflowId)) return;
      // Stop if the user started another run or cleared the result.
      if (executionResult.value?.status !== "awaiting_file_upload") return;

      let delayMs: number;
      let hiddenDelayMs: number;
      const isHidden = typeof document !== "undefined" && document.visibilityState === "hidden";

      if (isAcceptedUpload) {
        const elapsedAcceptedMs = Date.now() - (consumedAtMs ?? pollStartMs);
        if (elapsedAcceptedMs < 30_000) {
          delayMs = 2500;
        } else if (elapsedAcceptedMs < 120_000) {
          delayMs = 5000;
        } else if (elapsedAcceptedMs < 600_000) {
          delayMs = 10000;
        } else {
          delayMs = 30000;
        }
        hiddenDelayMs = Math.max(delayMs, 15000);
      } else if (isHidden) {
        delayMs = 60000;
        hiddenDelayMs = 60000;
      } else {
        const elapsedPendingMs = Date.now() - pollStartMs;
        if (elapsedPendingMs < 30_000) {
          delayMs = 2500;
        } else if (elapsedPendingMs < 120_000) {
          delayMs = 5000;
        } else if (elapsedPendingMs < 600_000) {
          delayMs = 10000;
        } else {
          delayMs = 30000;
        }
        hiddenDelayMs = 60000;
      }

      // The local expiry timestamp serves only as a scheduling hint to align the
      // wake-up with the expected expiry, not as proof that the slot expired.
      // Expiration is determined authoritatively by the backend status response.
      if (!isAcceptedUpload && expiresAtMs !== null) {
        const remainingToExpiry = expiresAtMs - Date.now();
        if (remainingToExpiry > 0) {
          if (remainingToExpiry < delayMs) {
            delayMs = remainingToExpiry;
          }
          if (remainingToExpiry < hiddenDelayMs) {
            hiddenDelayMs = remainingToExpiry;
          }
        }
      }

      await sleepWithWake(delayMs, signal, hiddenDelayMs);
      if (signal.aborted) return;
      if (!isWorkflowOpen(workflowId)) return;
      if (executionResult.value?.status !== "awaiting_file_upload") return;

      let slot: FileUploadSlotStatus;
      try {
        slot = await workflowApi.getFileUploadSlot(slotId);
      } catch (err) {
        const is404 =
          (axios.isAxiosError(err) && err.response?.status === 404) ||
          ((err as { response?: { status?: number } })?.response?.status === 404);
        if (is404) {
          if (!isWorkflowOpen(workflowId)) return;
          executionResult.value = {
            workflow_id: workflowId,
            status: "error",
            outputs: {
              error: "Upload slot not found",
              slot_id: slotId,
            },
            node_results: [],
            execution_time_ms: 0,
          };
          return;
        }
        continue;
      }

      if (signal.aborted) return;
      if (!isWorkflowOpen(workflowId)) return;
      if (executionResult.value?.status !== "awaiting_file_upload") return;

      if (expiresAtMs === null && slot.expires_at) {
        const parsed = Date.parse(slot.expires_at);
        if (!Number.isNaN(parsed)) {
          expiresAtMs = parsed;
        }
      }

      // Backend status is authoritative. If the backend reports expired, transition
      // the canvas to the explicit error state and stop polling.
      if (slot.status === "expired") {
        if (!isWorkflowOpen(workflowId)) return;
        executionResult.value = {
          workflow_id: workflowId,
          status: "error",
          outputs: {
            error: "Upload link expired before a file was uploaded",
            slot_id: slotId,
          },
          node_results: [],
          execution_time_ms: 0,
        };
        return;
      }

      if (slot.run) {
        if (!isWorkflowOpen(workflowId)) return;
        const finalRows = (slot.run.node_results || []) as NodeResult[];
        nodeResults.value = finalRows;
        executionResult.value = {
          workflow_id: workflowId,
          status: (slot.run.status as ExecutionResult["status"]) ?? "success",
          outputs: slot.run.outputs,
          node_results: finalRows,
          execution_time_ms: slot.run.execution_time_ms,
          execution_history_id: slot.run.execution_history_id,
        };
        for (const nodeResult of finalRows) {
          setNodeStatus(
            nodeResult.node_id,
            nodeResult.status as "pending" | "running" | "success" | "error" | "skipped",
          );
        }
        return;
      }

      // If the upload was accepted, continue polling for the execution result even if
      // the slot's original upload expiry timestamp has passed.
      if (slot.status === "consumed") {
        isAcceptedUpload = true;
        if (consumedAtMs === null) {
          consumedAtMs = Date.now();
        }
        const configuredTimeout = currentWorkflow.value?.workflow_timeout_seconds;
        if (typeof configuredTimeout === "number" && configuredTimeout > 0) {
          const executionBudgetMs = (configuredTimeout + 30) * 1000;
          if (Date.now() - consumedAtMs > executionBudgetMs) {
            if (!isWorkflowOpen(workflowId)) return;
            executionResult.value = {
              workflow_id: workflowId,
              status: "error",
              outputs: {
                error: `Workflow execution timed out after ${configuredTimeout}s without reporting a result`,
                slot_id: slotId,
              },
              node_results: [],
              execution_time_ms: 0,
            };
            return;
          }
        }
      }
    }
  }

  async function executeWorkflow(
    body: unknown,
    targetNodeId?: string,
    options?: { pinnedOutputs?: Record<string, unknown>; triggerSource?: string },
  ): Promise<void> {
    const wf = currentWorkflow.value;
    if (!wf || isExecuting.value || collabHooks?.isSpectating()) return;
    const pinnedOutputs =
      options?.pinnedOutputs && Object.keys(options.pinnedOutputs).length > 0
        ? options.pinnedOutputs
        : undefined;
    const triggerSource = options?.triggerSource || "Canvas";
    runUntilNodeId.value = targetNodeId ?? null;
    fileUploadPollAbortController.value?.abort();
    fileUploadPollAbortController.value = null;

    // Check freshness before touching any execution state, so cancelling leaves the editor
    // exactly as it was. The dialog resumes the run through `forceSaveWorkflow` /
    // `reloadStaleWorkflowAndRun`, or drops it through `cancelStaleSave`.
    //
    // The two stale cases need different remedies. With local edits, the run would save over the
    // newer version, so the user is asked to confirm the overwrite. Without them there is nothing
    // to overwrite, but the execution request carries only inputs — the backend runs the *stored*
    // workflow — so the run would silently execute a definition this tab is not showing.
    if (hasUnsavedChanges.value && !isReadOnly.value) {
      if (!(await saveWorkflow())) {
        pendingStaleSaveRun.value = { body, targetNodeId, pinnedOutputs, triggerSource };
        return;
      }
    } else {
      const serverUpdatedAt = await outOfDateServerRevision(wf.id);
      if (serverUpdatedAt) {
        staleSaveMode.value = "reload";
        staleSaveServerUpdatedAt.value = serverUpdatedAt;
        staleSaveDialogOpen.value = true;
        pendingStaleSaveRun.value = { body, targetNodeId, pinnedOutputs, triggerSource };
        return;
      }
    }

    dismissBroughtHistoryBar();
    isExecuting.value = true;
    currentExecutionWorkflowId.value = wf.id;
    executionResult.value = null;
    timelinePickedNodeResultIndex.value = null;
    clearEvaluateLoopSelection();
    nodeResults.value = [];
    agentProgressLogs.value = new Map();
    llmBatchProgressLogs.value = new Map();
    clearNodeStatuses();

    abortController.value = new AbortController();
    const streamAbort = abortController.value;
    currentExecutionId.value = null;
    serverClockOffsetMs.value = 0;

    try {
      const scope = targetNodeId ? workflowRunNodeIds(nodes.value, edges.value, targetNodeId) : null;
      nodes.value.forEach((node) => {
        if (!scope || scope.has(node.id)) setNodeStatus(node.id, "pending");
      });

      let receivedFinalOutput = false;

      await new Promise<void>((resolve, reject) => {
        let settled = false;
        const settle = (fn: () => void): void => {
          if (settled) {
            return;
          }
          settled = true;
          fn();
        };

        workflowApi.executeStream(
          wf.id,
          body,
          (data) => {
            if (!isActiveExecutionStream(wf.id, streamAbort)) return;
            currentExecutionId.value = data.execution_id;
            synchronizeServerClock(data.server_now_ms);
          },
          (data) => {
            if (!isActiveExecutionStream(wf.id, streamAbort)) return;
            setNodeStatus(data.node_id, "running");
            appendLiveRunningNodeResult(data.node_id, data.started_at_ms);
          },
          (data) => {
            if (!isActiveExecutionStream(wf.id, streamAbort)) return;
            setNodeStatus(
              data.node_id,
              data.status as "success" | "error" | "pending" | "skipped",
            );

            const completedNode = nodes.value.find((n) => n.id === data.node_id);
            if (completedNode && completedNode.data.retryAttempt) {
              completedNode.data = {
                ...completedNode.data,
                retryAttempt: undefined,
              };
            }

            const row: NodeResult = {
              node_id: data.node_id,
              node_label: data.node_label || data.node_id,
              node_type: data.node_type || "unknown",
              status: data.status as "success" | "error" | "pending" | "skipped",
              output: data.output,
              execution_time_ms: data.execution_time_ms,
              error: data.error ?? null,
            };
            if (data.metadata && typeof data.metadata === "object") {
              row.metadata = data.metadata;
            }
            replaceLiveRunningNodeResult(row);

            if (
              (data.node_type === "disableNode" || data.node_type === "enableNode") &&
              data.status === "success" &&
              data.output?.targetNode
            ) {
              const targetNode = nodes.value.find(
                (n) => n.data.label === data.output.targetNode,
              );
              if (targetNode) {
                targetNode.data = {
                  ...targetNode.data,
                  active: data.node_type === "enableNode",
                };
              }
            }
          },
          (result) => {
            if (!isActiveExecutionStream(wf.id, streamAbort)) {
              settle(resolve);
              return;
            }
            if (result.status === "awaiting_file_upload") {
              // The run minted an upload link; reset node states and poll for the
              // upload-triggered run so the canvas advances once the file arrives.
              timelinePickedNodeResultIndex.value = null;
              nodeResults.value = [];
              executionResult.value = { ...result, node_results: [] };
              clearNodeStatuses();
              isExecuting.value = false;
              runningNodeIds.value.clear();
              abortController.value = null;
              currentExecutionId.value = null;
              currentExecutionWorkflowId.value = null;
              const outputs = result.outputs as Record<string, unknown> | undefined;
              const slotId = outputs?.slot_id;
              const expiresAt = outputs?.expires_at;
              if (typeof slotId === "string") {
                const pollAbort = new AbortController();
                fileUploadPollAbortController.value = pollAbort;
                void pollFileUploadSlot(
                  slotId,
                  pollAbort.signal,
                  wf.id,
                  typeof expiresAt === "string" ? expiresAt : undefined,
                ).finally(() => {
                  if (fileUploadPollAbortController.value === pollAbort) {
                    fileUploadPollAbortController.value = null;
                  }
                });
              }
              settle(() => resolve());
              return;
            }

            // A run that fails without per-node results (e.g. a workflow timeout)
            // sends an empty node_results; keep the rows we already streamed so the
            // prior node history stays visible instead of being wiped.
            const finalRows =
              result.node_results && result.node_results.length > 0
                ? (result.node_results as NodeResult[])
                : nodeResults.value;
            timelinePickedNodeResultIndex.value = null;
            nodeResults.value = finalRows;

            if (receivedFinalOutput) {
              executionResult.value = {
                ...result,
                node_results: finalRows,
                status: executionResult.value?.status || result.status,
                outputs: executionResult.value?.outputs || result.outputs,
              };
            } else {
              executionResult.value = {
                ...result,
                node_results: finalRows,
              };
            }

            const completedNodeIds = new Set(finalRows.map((r) => r.node_id));
            for (const nodeResult of finalRows) {
              setNodeStatus(
                nodeResult.node_id,
                nodeResult.status as "success" | "error" | "pending" | "skipped",
              );
            }
            for (const node of nodes.value) {
              if (!completedNodeIds.has(node.id)) {
                const currentStatus = node.data.status;
                if (currentStatus === "running" || currentStatus === "pending") {
                  setNodeStatus(node.id, "skipped");
                }
              }
            }

            isExecuting.value = false;
            runningNodeIds.value.clear();
            abortController.value = null;
            currentExecutionId.value = result.execution_history_id || null;
            currentExecutionWorkflowId.value = null;
            settle(() => resolve());
          },
          (error: Error) => {
            if (!isActiveExecutionStream(wf.id, streamAbort)) {
              settle(resolve);
              return;
            }
            clearNodeStatuses();
            isExecuting.value = false;
            runningNodeIds.value.clear();
            abortController.value = null;
            currentExecutionId.value = null;
            currentExecutionWorkflowId.value = null;
            settle(() => reject(error));
          },
          true,
          streamAbort.signal,
        (data) => {
          if (!isActiveExecutionStream(wf.id, streamAbort)) return;
          receivedFinalOutput = true;
          const mapperNode = nodes.value.find((n) => n.id === data.node_id);
          const unwrappedJsonMapper =
            (data.node_type === "jsonOutputMapper" || mapperNode?.type === "jsonOutputMapper")
            && data.output !== null
            && typeof data.output === "object"
            && !Array.isArray(data.output);
          const outputs: Record<string, unknown> = unwrappedJsonMapper
            ? { ...(data.output as Record<string, unknown>) }
            : { [data.node_label]: data.output };
          executionResult.value = {
            workflow_id: currentWorkflow.value?.id || "",
            status: "success",
            outputs,
            execution_time_ms: data.execution_time_ms,
            node_results: nodeResults.value,
          };
        },
        (data) => {
          if (!isActiveExecutionStream(wf.id, streamAbort)) return;
          const node = nodes.value.find((n) => n.id === data.node_id);
          if (node) {
            node.data = {
              ...node.data,
              retryAttempt: data.attempt,
            };
          }

          const retryResult = data.retry_result;
          if (!retryResult || typeof retryResult !== "object") {
            return;
          }

          const row: NodeResult = {
            node_id: retryResult.node_id,
            node_label: retryResult.node_label || retryResult.node_id,
            node_type: retryResult.node_type || "unknown",
            status: retryResult.status as "success" | "error" | "pending" | "skipped",
            output: retryResult.output,
            execution_time_ms: retryResult.execution_time_ms,
            error: retryResult.error ?? null,
          };
          if (retryResult.metadata && typeof retryResult.metadata === "object") {
            row.metadata = retryResult.metadata;
          }
          nodeResults.value = [...nodeResults.value, row];
        },
        (data) => {
          if (!isActiveExecutionStream(wf.id, streamAbort)) return;
          const m = new Map(agentProgressLogs.value);
          const arr = m.get(data.node_id) ?? [];
          const entry = data.entry;
          const toolCallId = entry.tool_call_id;
          const phase = entry.phase;
          if (toolCallId && phase && phase !== "start") {
            const idx = [...arr]
              .map((e) => e.tool_call_id)
              .lastIndexOf(toolCallId);
            if (idx >= 0) {
              const next = [...arr];
              next[idx] = { ...next[idx], ...entry };
              m.set(data.node_id, next);
              agentProgressLogs.value = m;
              return;
            }
          }
          arr.push(entry);
          m.set(data.node_id, arr);
          agentProgressLogs.value = m;
        },
        (data) => {
          if (!isActiveExecutionStream(wf.id, streamAbort)) return;
          const m = new Map(llmBatchProgressLogs.value);
          const arr = m.get(data.node_id) ?? [];
          arr.push(data.entry);
          m.set(data.node_id, arr);
          llmBatchProgressLogs.value = m;

          const node = nodes.value.find((n) => n.id === data.node_id);
          if (node) {
            node.data = {
              ...node.data,
              batchRuntimeStatus: data.entry.status,
              batchRuntimeRawStatus: data.entry.rawStatus,
              batchRuntimeRequestCounts: data.entry.requestCounts,
            };
          }
        },
        {
          bodyMode: wf.webhook_body_mode,
          triggerSource,
          runUntilNodeId: targetNodeId,
          pinnedOutputs,
        },
      );
      });
    } catch (e: unknown) {
      clearNodeStatuses();
      isExecuting.value = false;
      runningNodeIds.value.clear();
      abortController.value = null;
      currentExecutionId.value = null;
      currentExecutionWorkflowId.value = null;
      throw e;
    }
  }

  /** An encrypted run that needs an audited unlock before this canvas may show it. */
  const lockedLiveExecutionId = ref<string | null>(null);
  /** "live": a running run to stream; "history": a recorded run, such as one paused for review. */
  const lockedRunKind = ref<"live" | "history">("live");

  function requestHistoryUnlock(entryId: string): void {
    lockedRunKind.value = "history";
    lockedLiveExecutionId.value = entryId;
  }

  /** Re-reads an encrypted run through the audited unlock and keeps it unlocked. */
  async function refreshUnlockedEntry(entryId: string): Promise<ExecutionHistoryEntry | null> {
    const unlocked = await workflowApi.unlockHistoryEntry(entryId);
    applyUnlockedHistoryEntry(unlocked);
    return executionHistoryDetails.value.get(entryId) ?? null;
  }

  async function unlockHistoryOnCanvas(entryId: string): Promise<void> {
    const entry = await refreshUnlockedEntry(entryId);
    if (entry) applyExecutionHistoryEntry(entry);
  }

  function unlockLiveExecution(): void {
    const executionId = lockedLiveExecutionId.value;
    const kind = lockedRunKind.value;
    lockedLiveExecutionId.value = null;
    lockedRunKind.value = "live";
    if (!executionId) return;
    if (kind === "history") {
      void unlockHistoryOnCanvas(executionId);
      return;
    }
    void observeExecution(executionId, { unlock: true });
  }

  function dismissLockedLiveExecution(): void {
    lockedLiveExecutionId.value = null;
    lockedRunKind.value = "live";
  }

  async function observeExecution(
    executionId: string,
    options: { unlock?: boolean } = {},
  ): Promise<void> {
    const workflowId = currentWorkflow.value?.id;
    if (!workflowId || !executionId) return;
    if (isExecuting.value && currentExecutionId.value === executionId) return;

    if (abortController.value) {
      abortController.value.abort();
    }
    abortController.value = new AbortController();
    const streamAbort = abortController.value;
    isExecuting.value = true;
    isObservingExecution.value = true;
    serverClockOffsetMs.value = 0;
    currentExecutionId.value = executionId;
    currentExecutionWorkflowId.value = workflowId;
    executionResult.value = null;
    timelinePickedNodeResultIndex.value = null;
    clearEvaluateLoopSelection();
    nodeResults.value = [];
    agentProgressLogs.value = new Map();
    llmBatchProgressLogs.value = new Map();
    clearNodeStatuses();
    nodes.value.forEach((node) => setNodeStatus(node.id, "pending"));

    while (!streamAbort.signal.aborted) {
      let completed = false;
      let executionGone = false;
      let locked = false;
      let terminalErrorStatus: number | null = null;

      await new Promise<void>((resolve) => {
        workflowApi.streamActiveExecution(
          workflowId,
          executionId,
          (data) => {
            currentExecutionId.value = data.execution_id;
            synchronizeServerClock(data.server_now_ms);
            loadHistoryInputs(data.inputs);
            nodeResults.value = [];
            // Each (re)connect replays the run's live events from the start, so the
            // agent/batch logs are rebuilt rather than appended to.
            agentProgressLogs.value = new Map();
            llmBatchProgressLogs.value = new Map();
            clearNodeStatuses();
            nodes.value.forEach((node) => setNodeStatus(node.id, "pending"));
          },
          (data) => {
            setNodeStatus(data.node_id, "running");
            appendLiveRunningNodeResult(data.node_id, data.started_at_ms);
          },
          (data) => {
            setNodeStatus(
              data.node_id,
              data.status as "success" | "error" | "pending" | "skipped",
            );
            const row: NodeResult = {
              node_id: data.node_id,
              node_label: data.node_label || data.node_id,
              node_type: data.node_type || "unknown",
              status: data.status as "success" | "error" | "pending" | "skipped",
              output: data.output,
              execution_time_ms: data.execution_time_ms,
              error: data.error ?? null,
            };
            if (data.metadata && typeof data.metadata === "object") {
              row.metadata = data.metadata;
            }
            replaceLiveRunningNodeResult(row);
          },
          async (result) => {
            completed = true;
            const historyId = result.execution_history_id;
            // The stream already carries an unlocked run's real result.
            const historyEntry =
              historyId && !options.unlock
                ? await fetchExecutionHistoryEntry(historyId, true)
                : null;
            // A cancelled run is persisted without per-node results; keep what was
            // streamed so the log does not empty out on Stop.
            const streamedRows = nodeResults.value.filter(
              (nodeResult) => nodeResult.status !== "running",
            );
            if (historyEntry?.result) {
              applyExecutionHistoryEntry(historyEntry);
            } else {
              applyExecutionResultSnapshot(result);
            }
            if (nodeResults.value.length === 0 && streamedRows.length > 0) {
              nodeResults.value = streamedRows;
            }
            isObservingExecution.value = false;
            resolve();
          },
          (error) => {
            locked = error instanceof EncryptedRunLockedError;
            if (
              error instanceof StreamHttpError &&
              isTerminalStreamHttpStatus(error.status)
            ) {
              terminalErrorStatus = error.status;
            }
            resolve();
          },
          () => resolve(),
          streamAbort.signal,
          (data) => {
            const node = nodes.value.find((n) => n.id === data.node_id);
            if (node) {
              node.data = { ...node.data, retryAttempt: data.attempt };
            }

            const retryResult = data.retry_result;
            if (!retryResult || typeof retryResult !== "object") {
              return;
            }
            const row: NodeResult = {
              node_id: retryResult.node_id,
              node_label: retryResult.node_label || retryResult.node_id,
              node_type: retryResult.node_type || "unknown",
              status: retryResult.status as "success" | "error" | "pending" | "skipped",
              output: retryResult.output,
              execution_time_ms: retryResult.execution_time_ms,
              error: retryResult.error ?? null,
            };
            if (retryResult.metadata && typeof retryResult.metadata === "object") {
              row.metadata = retryResult.metadata;
            }
            nodeResults.value = [...nodeResults.value, row];
          },
          (data) => {
            const m = new Map(agentProgressLogs.value);
            const arr = m.get(data.node_id) ?? [];
            const entry = data.entry;
            const toolCallId = entry.tool_call_id;
            const phase = entry.phase;
            if (toolCallId && phase && phase !== "start") {
              const idx = [...arr].map((e) => e.tool_call_id).lastIndexOf(toolCallId);
              if (idx >= 0) {
                const next = [...arr];
                next[idx] = { ...next[idx], ...entry };
                m.set(data.node_id, next);
                agentProgressLogs.value = m;
                return;
              }
            }
            arr.push(entry);
            m.set(data.node_id, arr);
            agentProgressLogs.value = m;
          },
          (data) => {
            const m = new Map(llmBatchProgressLogs.value);
            const arr = m.get(data.node_id) ?? [];
            arr.push(data.entry);
            m.set(data.node_id, arr);
            llmBatchProgressLogs.value = m;

            const node = nodes.value.find((n) => n.id === data.node_id);
            if (node) {
              node.data = {
                ...node.data,
                batchRuntimeStatus: data.entry.status,
                batchRuntimeRawStatus: data.entry.rawStatus,
                batchRuntimeRequestCounts: data.entry.requestCounts,
              };
            }
          },
          () => {
            executionGone = true;
            resolve();
          },
          options.unlock === true,
        );
      });

      if (completed || streamAbort.signal.aborted) return;

      if (locked) {
        // Encrypted run: nothing is shown until the viewer confirms the audited unlock.
        lockedRunKind.value = "live";
        lockedLiveExecutionId.value = executionId;
        isObservingExecution.value = false;
        isExecuting.value = false;
        runningNodeIds.value.clear();
        abortController.value = null;
        currentExecutionId.value = null;
        currentExecutionWorkflowId.value = null;
        clearNodeStatuses();
        return;
      }

      if (terminalErrorStatus !== null) {
        // Non-retryable 4xx (e.g. 422 invalid UUID, 404 missing run, 401/403 access denied):
        // stop observing immediately instead of looping forever in "Executing..." state.
        isObservingExecution.value = false;
        isExecuting.value = false;
        runningNodeIds.value.clear();
        abortController.value = null;
        currentExecutionId.value = null;
        currentExecutionWorkflowId.value = null;
        dropUnresolvedNodeResults();
        clearNodeStatuses();
        if (terminalErrorStatus === 404 || terminalErrorStatus === 422) {
          showToast("Execution not found", "error", 3000);
        }
        return;
      }

      // An unlocked view reconnects instead: History would only return placeholders.
      const historyEntry = options.unlock
        ? null
        : await fetchExecutionHistoryEntry(executionId, true);
      if (historyEntry?.result) {
        applyExecutionHistoryEntry(historyEntry);
        isObservingExecution.value = false;
        return;
      }

      if (executionGone) {
        // The run is neither active nor recorded (cancelled mid-flight): settle the
        // canvas instead of reconnecting to a stream that will never report again.
        isObservingExecution.value = false;
        isExecuting.value = false;
        runningNodeIds.value.clear();
        abortController.value = null;
        currentExecutionId.value = null;
        currentExecutionWorkflowId.value = null;
        dropUnresolvedNodeResults();
        clearNodeStatuses();
        return;
      }

      await new Promise<void>((resolve) => {
        const handleAbort = (): void => {
          window.clearTimeout(timeoutId);
          resolve();
        };
        const timeoutId = window.setTimeout(() => {
          streamAbort.signal.removeEventListener("abort", handleAbort);
          resolve();
        }, 1500);
        streamAbort.signal.addEventListener("abort", handleAbort, { once: true });
      });
    }
  }

  /** Drop the placeholder rows observation adds on node_start but never resolved.
   *
   * They carry no output and would otherwise keep spinning at 0.00ms once the run
   * is stopped or disappears. A finished run replaces nodeResults wholesale, so
   * this only ever touches an interrupted observation.
   */
  function dropUnresolvedNodeResults(): void {
    if (!nodeResults.value.some((result) => result.status === "running")) return;
    nodeResults.value = nodeResults.value.filter((result) => result.status !== "running");
  }

  function disconnectExecutionObservation(): void {
    if (!isObservingExecution.value) return;
    abortController.value?.abort();
    abortController.value = null;
    isObservingExecution.value = false;
    isExecuting.value = false;
    currentExecutionId.value = null;
    currentExecutionWorkflowId.value = null;
    dropUnresolvedNodeResults();
    clearNodeStatuses();
  }

  async function stopExecution(): Promise<void> {
    const workflowId = currentWorkflow.value?.id;
    const executionId = currentExecutionId.value;
    if (workflowId && executionId) {
      try {
        await workflowApi.cancelExecution(workflowId, executionId);
      } catch {
        // Ignore already-finished or not-yet-registered executions.
      }
    }
    if (abortController.value) {
      abortController.value.abort();
      abortController.value = null;
    }
    fileUploadPollAbortController.value?.abort();
    fileUploadPollAbortController.value = null;
    isExecuting.value = false;
    isObservingExecution.value = false;
    runningNodeIds.value.clear();
    dropUnresolvedNodeResults();
    clearNodeStatuses();
    currentExecutionId.value = null;
    currentExecutionWorkflowId.value = null;
  }

  /** Stop the canvas run only when it is the cancelled one, so a sibling run keeps going. */
  async function stopExecutionIfCurrent(executionId: string): Promise<void> {
    if (!isExecuting.value || currentExecutionId.value !== executionId) return;
    await stopExecution();
  }

  function clearWorkflow(): void {
    abortController.value?.abort();
    abortController.value = null;
    fileUploadPollAbortController.value?.abort();
    fileUploadPollAbortController.value = null;
    runUntilNodeId.value = null;
    currentWorkflow.value = null;
    nodes.value = [];
    edges.value = [];
    selectedNodeId.value = null;
    closeMobileNodeExecutionDetail();
    mobileEditorTab.value = "nodes";
    clearEvaluateLoopSelection();
    executionHistoryList.value = [];
    executionHistoryDetails.value = new Map();
    executionHistoryTotal.value = 0;
    clearRunInputs();
    executionResult.value = null;
    nodeResults.value = [];
    agentProgressLogs.value = new Map();
    llmBatchProgressLogs.value = new Map();
    isExecuting.value = false;
    isObservingExecution.value = false;
    currentExecutionId.value = null;
    currentExecutionWorkflowId.value = null;
    runningNodeIds.value.clear();
    hasUnsavedChanges.value = false;
    workflowLoadedAt.value = null;
    staleSaveDialogOpen.value = false;
    staleSaveServerUpdatedAt.value = null;
    pendingStaleSaveRun.value = null;
    dismissBroughtHistoryBar();
  }

  function clearExecution(): void {
    closeMobileNodeExecutionDetail();
    executionResult.value = null;
    timelinePickedNodeResultIndex.value = null;
    nodeResults.value = [];
    agentProgressLogs.value = new Map();
    llmBatchProgressLogs.value = new Map();
    clearNodeStatuses();
  }

  function getLatestNodeResult(nodeId: string): NodeResult | null {
    const streamedResults = nodeResults.value.filter((result) => result.node_id === nodeId);
    if (streamedResults.length > 0) {
      return streamedResults.at(-1) ?? null;
    }

    const snapshotResults = executionResult.value?.node_results.filter(
      (result) => result.node_id === nodeId,
    );
    return snapshotResults?.at(-1) ?? null;
  }

  function clearCanvas(): void {
    if (nodes.value.length === 0 && edges.value.length === 0) return;
    saveToHistory();
    nodes.value = [];
    edges.value = [];
    selectedNodeId.value = null;
    clearEvaluateLoopSelection();
    dismissBroughtHistoryBar();
    hasUnsavedChanges.value = true;
  }

  async function clearExecutionHistory(): Promise<void> {
    if (!currentWorkflow.value) return;
    try {
      await workflowApi.clearHistory(currentWorkflow.value.id);
      executionHistoryList.value = [];
      executionHistoryDetails.value = new Map();
      executionHistoryTotal.value = 0;
    } catch (error) {
      showToast("Failed to clear execution history", "error", 3000);
      throw error;
    }
  }

  async function deleteExecutionHistoryEntry(entryId: string): Promise<void> {
    if (!currentWorkflow.value) return;
    try {
      await workflowApi.deleteWorkflowHistoryEntry(currentWorkflow.value.id, entryId);
    } catch (error) {
      showToast("Failed to delete the run", "error", 3000);
      throw error;
    }
    executionHistoryList.value = executionHistoryList.value.filter((item) => item.id !== entryId);
    const nextDetails = new Map(executionHistoryDetails.value);
    nextDetails.delete(entryId);
    executionHistoryDetails.value = nextDetails;
    executionHistoryTotal.value = Math.max(0, executionHistoryTotal.value - 1);
  }

  function openPropertiesPanel(
    fieldToFocus?: string,
    options?: { skipPrimaryExpand?: boolean },
  ): void {
    skipPrimaryExpandOnNextPropertiesOpen.value = options?.skipPrimaryExpand ?? false;
    propertiesPanelOpen.value = true;
    focusField.value = fieldToFocus || null;
  }

  function openMobileNodeExecutionDetail(nodeId: string): void {
    mobileNodeExecutionDetailNodeId.value = nodeId;
  }

  function closeMobileNodeExecutionDetail(): void {
    mobileNodeExecutionDetailNodeId.value = null;
  }

  function clearSkipPrimaryExpandOnNextPropertiesOpen(): void {
    skipPrimaryExpandOnNextPropertiesOpen.value = false;
  }

  function setPropertiesPanelVisible(value: boolean): void {
    propertiesPanelVisible.value = value;
  }

  function clearFocusField(): void {
    focusField.value = null;
  }

  function setDebugPanelHeight(height: number): void {
    debugPanelHeight.value = height;
  }

  function setNodeSearchQuery(query: string): void {
    nodeSearchQuery.value = query;
  }

  function clearNodeSearchQuery(): void {
    nodeSearchQuery.value = "";
  }

  function setPendingConnectionSource(
    source: {
      nodeId: string;
      handleId: string | null;
      handleType?: "source" | "target" | null;
    } | null,
  ): void {
    pendingConnectionSource.value = source;
  }

  function clearPendingConnectionSource(): void {
    pendingConnectionSource.value = null;
  }

  function setPendingInsertEdge(
    edge: {
      edgeId: string;
      sourceId: string;
      targetId: string;
      sourceHandle?: string;
      targetHandle?: string;
    } | null,
  ): void {
    pendingInsertEdge.value = edge;
  }

  function clearPendingInsertEdge(): void {
    pendingInsertEdge.value = null;
  }

  function insertNodeBetween(newNode: WorkflowNode): void {
    if (!pendingInsertEdge.value) return;

    const { edgeId, sourceId, targetId, sourceHandle, targetHandle } =
      pendingInsertEdge.value;

    saveToHistory();

    const sourceNode = nodes.value.find((n) => n.id === sourceId);
    const targetNode = nodes.value.find((n) => n.id === targetId);

    if (sourceNode && targetNode) {
      newNode.position = {
        x: (sourceNode.position.x + targetNode.position.x) / 2,
        y: (sourceNode.position.y + targetNode.position.y) / 2,
      };
    }

    const uniqueLabel = generateUniqueNodeLabel(newNode.data.label);
    newNode.data = { ...newNode.data, label: uniqueLabel };
    nodes.value.push(newNode);

    edges.value = edges.value.filter((e) => e.id !== edgeId);

    const timestamp = Date.now();
    const edge1: WorkflowEdge = {
      id: `edge_${sourceId}_${newNode.id}_${timestamp}`,
      source: sourceId,
      target: newNode.id,
      sourceHandle: sourceHandle,
      targetHandle: "input",
    };

    const edge2: WorkflowEdge = {
      id: `edge_${newNode.id}_${targetId}_${timestamp + 1}`,
      source: newNode.id,
      target: targetId,
      sourceHandle: undefined,
      targetHandle: targetHandle,
    };

    if (isEdgeAllowed(edge1)) edges.value.push(edge1);
    if (isEdgeAllowed(edge2)) edges.value.push(edge2);

    pendingInsertEdge.value = null;
    hasUnsavedChanges.value = true;
  }

  const shouldTidyUp = ref(false);

  function requestTidyUp(): void {
    shouldTidyUp.value = true;
  }

  function clearTidyUp(): void {
    shouldTidyUp.value = false;
  }

  function isValidUUID(value: string | undefined): boolean {
    if (!value) return false;
    const uuidRegex =
      /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
    return uuidRegex.test(value);
  }

  function isValidJsonObjectLike(value: string | undefined): boolean {
    const trimmed = (value || "").trim();
    if (!trimmed) {
      return true;
    }
    if (trimmed.startsWith("$")) {
      return true;
    }
    try {
      const parsed = JSON.parse(trimmed) as unknown;
      return !!parsed && typeof parsed === "object" && !Array.isArray(parsed);
    } catch {
      return false;
    }
  }

  function getLoopBranchNodes(loopNodeId: string): Set<string> {
    const loopBranchNodes = new Set<string>();
    const forwardEdges = edges.value.filter((e) => e.targetHandle !== "loop");
    const loopOutEdges = forwardEdges.filter(
      (e) => e.source === loopNodeId && e.sourceHandle === "loop",
    );
    const toVisit = loopOutEdges.map((e) => e.target);

    while (toVisit.length > 0) {
      const nodeId = toVisit.shift()!;
      if (loopBranchNodes.has(nodeId) || nodeId === loopNodeId) continue;
      loopBranchNodes.add(nodeId);

      const childEdges = forwardEdges.filter((e) => e.source === nodeId);
      childEdges.forEach((e) => {
        if (!loopBranchNodes.has(e.target) && e.target !== loopNodeId) {
          toVisit.push(e.target);
        }
      });
    }

    return loopBranchNodes;
  }

  function validateWorkflow(targetNodeId?: string): ValidationResult {
    const scope = targetNodeId ? workflowRunNodeIds(nodes.value, edges.value, targetNodeId) : null;
    const errors: ValidationError[] = [];

    const loopNodes = nodes.value.filter((n) => n.type === "loop");
    const allLoopBranchNodes = new Set<string>();

    for (const loopNode of loopNodes) {
      const branchNodes = getLoopBranchNodes(loopNode.id);
      branchNodes.forEach((id) => allLoopBranchNodes.add(id));
    }

    for (const node of nodes.value) {
      if (node.data.active === false || (scope && !scope.has(node.id))) continue;

      if (
        (node.type === "output" || node.type === "jsonOutputMapper")
        && allLoopBranchNodes.has(node.id)
      ) {
        errors.push({
          nodeId: node.id,
          nodeLabel: node.data.label,
          nodeType: node.type === "jsonOutputMapper" ? "JSON output mapper" : "Output",
          message:
            "Output and JSON output mapper nodes cannot be used inside loop branches. Use a Set node instead, or connect to the loop's 'done' branch.",
        });
      }

      if (node.type === "llm") {
        if (!node.data.credentialId || !isValidUUID(node.data.credentialId)) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "LLM",
            message: "Credential is not selected",
          });
        }
        if (!node.data.model || node.data.model.trim() === "") {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "LLM",
            message: "Model is not selected",
          });
        }
        if (node.data.batchModeEnabled && node.data.outputType === "image") {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "LLM",
            message: "Batch mode works only with text output.",
          });
        }
        if (node.data.batchModeEnabled && node.data.imageInputEnabled) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "LLM",
            message: "Batch mode does not support image input.",
          });
        }
        if (node.data.guardrailsEnabled) {
          if (
            !node.data.guardrailCredentialId ||
            !isValidUUID(node.data.guardrailCredentialId)
          ) {
            errors.push({
              nodeId: node.id,
              nodeLabel: node.data.label,
              nodeType: "LLM",
              message:
                "Guardrails are enabled. Please select a Guardrail Credential.",
            });
          }
          if (
            !node.data.guardrailModel ||
            node.data.guardrailModel.trim() === ""
          ) {
            errors.push({
              nodeId: node.id,
              nodeLabel: node.data.label,
              nodeType: "LLM",
              message:
                "Guardrails are enabled. Please select a Guardrail Model.",
            });
          }
        }
      }

      if (node.type === "agent") {
        if (node.data.guardrailsEnabled) {
          if (
            !node.data.guardrailCredentialId ||
            !isValidUUID(node.data.guardrailCredentialId)
          ) {
            errors.push({
              nodeId: node.id,
              nodeLabel: node.data.label,
              nodeType: "AI Agent",
              message:
                "Guardrails are enabled. Please select a Guardrail Credential.",
            });
          }
          if (
            !node.data.guardrailModel ||
            node.data.guardrailModel.trim() === ""
          ) {
            errors.push({
              nodeId: node.id,
              nodeLabel: node.data.label,
              nodeType: "AI Agent",
              message:
                "Guardrails are enabled. Please select a Guardrail Model.",
            });
          }
        }
      }

      if (node.type === "telegram") {
        if (!node.data.credentialId || !isValidUUID(node.data.credentialId)) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Telegram",
            message: "Credential is not selected",
          });
        }
        if (!node.data.chatId || node.data.chatId.trim() === "") {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Telegram",
            message: "Chat ID is not specified",
          });
        }
      }

      if (node.type === "slack") {
        if (!node.data.credentialId || !isValidUUID(node.data.credentialId)) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Slack",
            message: "Credential is not selected",
          });
        }
      }

      if (node.type === "approval") {
        for (const message of approvalStepProblems(node.data)) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Approval",
            message,
          });
        }
      }

      if (node.type === "execute") {
        const executeWorkflowId = (node.data.executeWorkflowId as string | undefined) ?? "";
        const executeWorkflowIdValid = !!executeWorkflowId && isValidUUID(executeWorkflowId);
        if (
          !executeWorkflowId ||
          !executeWorkflowIdValid
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Execute",
            message: "Target workflow is not selected",
          });
        }
      }

      if (isEmailSendNodeType(node.type)) {
        const nodeType = EMAIL_SEND_NODE_LABELS[node.type];
        if (!node.data.credentialId || !isValidUUID(node.data.credentialId)) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType,
            message: "Credential is not selected",
          });
        }
        if (!node.data.to || node.data.to.trim() === "") {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType,
            message: "Recipient (To) is not specified",
          });
        }
      }

      if (node.type === "telegramTrigger") {
        if (!node.data.credentialId || !isValidUUID(node.data.credentialId)) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Telegram Trigger",
            message: "Credential is not selected",
          });
        }
      }

      if (node.type === "imapTrigger") {
        if (!node.data.credentialId || !isValidUUID(node.data.credentialId)) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "IMAP Trigger",
            message: "Credential is not selected",
          });
        }
        const pollInterval =
          typeof node.data.pollIntervalMinutes === "number"
            ? node.data.pollIntervalMinutes
            : Number.parseInt(String(node.data.pollIntervalMinutes || ""), 10);
        if (!Number.isInteger(pollInterval) || pollInterval < 1) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "IMAP Trigger",
            message: "Poll interval must be at least 1 minute",
          });
        }
      }

      if (node.type === "gmailTrigger") {
        if (!node.data.credentialId || !isValidUUID(node.data.credentialId)) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Gmail Trigger",
            message: "Credential is not selected",
          });
        }
        for (const message of gmailTriggerProblems(node.data)) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Gmail Trigger",
            message,
          });
        }
      }

      if (node.type === "outlookTrigger") {
        if (!node.data.credentialId || !isValidUUID(node.data.credentialId)) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Outlook Trigger",
            message: "Credential is not selected",
          });
        }
        for (const message of outlookTriggerProblems(node.data)) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Outlook Trigger",
            message,
          });
        }
      }

      if (node.type === "googleDriveTrigger" || node.type === "googleSheetsTrigger") {
        const nodeType =
          node.type === "googleDriveTrigger" ? "Google Drive Trigger" : "Google Sheets Trigger";
        if (!node.data.credentialId || !isValidUUID(node.data.credentialId)) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType,
            message: "Credential is not selected",
          });
        }
        for (const message of googleTriggerProblems(node.type, node.data)) {
          errors.push({ nodeId: node.id, nodeLabel: node.data.label, nodeType, message });
        }
      }

      if (node.type === "heym" && isHeymChatOperation(node.data.heymOperation)) {
        const isTool = edges.value.some(
          (edge) => edge.source === node.id && edge.targetHandle === "tool-input",
        );
        const messageFromAgent = isTool && node.data.agentProvidedFields?.includes("heymChatMessage");
        if (!node.data.heymChatMessage?.trim() && !messageFromAgent) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Heym",
            message: "Message is required",
          });
        }
        if (node.data.heymChatNoHistory === true && node.data.heymChatContinue === true) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Heym",
            message: "Turn off either Don't save chat history or Continue a conversation",
          });
        }
      } else if (node.type === "heym") {
        const operation = node.data.heymOperation || "listWorkflows";
        const boardField = getHeymBoardOperation(operation)?.field;
        const missingTarget = boardField
          ? !node.data[boardField.key]?.trim() && !(
            node.data.agentProvidedFields?.includes(boardField.key) &&
            edges.value.some((edge) => edge.source === node.id && edge.targetHandle === "tool-input")
          )
          : operation !== "listWorkflows" && !node.data.heymWorkflowId;
        if (missingTarget) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Heym",
            message: boardField ? `${boardField.label} is required` : "Workflow is not selected",
          });
        }
      }

      if (node.type === "websocketTrigger") {
        if (!node.data.websocketUrl || node.data.websocketUrl.trim() === "") {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "WebSocket Trigger",
            message: "WebSocket URL is required",
          });
        }
        if (!isValidJsonObjectLike(node.data.websocketHeaders)) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "WebSocket Trigger",
            message: "Headers must be empty, a JSON object, or a full expression",
          });
        }
        if ((node.data.websocketTriggerEvents || []).length === 0) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "WebSocket Trigger",
            message: "Select at least one emitted event",
          });
        }
        if (node.data.retryEnabled !== false) {
          const retryWaitSeconds =
            typeof node.data.retryWaitSeconds === "number"
              ? node.data.retryWaitSeconds
              : Number.parseInt(String(node.data.retryWaitSeconds || ""), 10);
          if (!Number.isInteger(retryWaitSeconds) || retryWaitSeconds < 1) {
            errors.push({
              nodeId: node.id,
              nodeLabel: node.data.label,
              nodeType: "WebSocket Trigger",
              message: "Retry wait must be at least 1 second",
            });
          }
        }
      }

      if (node.type === "websocketSend") {
        if (!node.data.websocketUrl || node.data.websocketUrl.trim() === "") {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "WebSocket Send",
            message: "WebSocket URL is required",
          });
        }
        if (!node.data.websocketMessage || node.data.websocketMessage.trim() === "") {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "WebSocket Send",
            message: "Message is required",
          });
        }
        if (!isValidJsonObjectLike(node.data.websocketHeaders)) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "WebSocket Send",
            message: "Headers must be empty, a JSON object, or a full expression",
          });
        }
      }

      if (node.type === "disableNode" || node.type === "enableNode") {
        if (
          !node.data.targetNodeLabel ||
          node.data.targetNodeLabel.trim() === ""
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: node.type === "disableNode" ? "Disable Node" : "Enable Node",
            message: "Target node is not selected",
          });
        }
      }

      if (node.type === "throwError") {
        const hasMessage =
          node.data.errorMessage && node.data.errorMessage.trim() !== "";
        const hasHttpCode =
          node.data.httpStatusCode !== undefined &&
          node.data.httpStatusCode !== null;
        if (!hasMessage && !hasHttpCode) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Throw Error",
            message: "Error message or HTTP status code is required",
          });
        }
      }

      if (node.type === "redis") {
        if (!node.data.credentialId || !isValidUUID(node.data.credentialId)) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Redis",
            message: "Credential is not selected",
          });
        }
        if (!node.data.redisOperation) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Redis",
            message: "Operation is not selected",
          });
        }
        if (!node.data.redisKey || node.data.redisKey.trim() === "") {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Redis",
            message: "Key is not specified",
          });
        }
        if (
          node.data.redisOperation === "set" &&
          (!node.data.redisValue || node.data.redisValue.trim() === "")
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Redis",
            message: "Value is required for set operation",
          });
        }
      }

      if (node.type === "s3") {
        if (!node.data.credentialId || !isValidUUID(node.data.credentialId)) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Amazon S3",
            message: "Credential is not selected",
          });
        }
        if (!node.data.s3Operation) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Amazon S3",
            message: "Operation is not selected",
          });
        }
        if (
          node.data.s3Operation !== "listBuckets" &&
          (!node.data.s3Bucket || node.data.s3Bucket.trim() === "")
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Amazon S3",
            message: "Bucket is required",
          });
        }
        if (
          (node.data.s3Operation === "createFolder" ||
            node.data.s3Operation === "deleteFolder" ||
            node.data.s3Operation === "getAllFolder") &&
          (!node.data.s3Key || node.data.s3Key.trim() === "")
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Amazon S3",
            message: "Folder path is required",
          });
        }
        if (
          node.data.s3Operation &&
          node.data.s3Operation !== "listObjects" &&
          node.data.s3Operation !== "createBucket" &&
          node.data.s3Operation !== "deleteBucket" &&
          node.data.s3Operation !== "listBuckets" &&
          node.data.s3Operation !== "createFolder" &&
          node.data.s3Operation !== "deleteFolder" &&
          node.data.s3Operation !== "getAllFolder" &&
          (!node.data.s3Key || node.data.s3Key.trim() === "")
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Amazon S3",
            message: "Object key is required for this operation",
          });
        }
        if (
          node.data.s3Operation === "copyObject" &&
          (!node.data.s3SourceKey || node.data.s3SourceKey.trim() === "")
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Amazon S3",
            message: "Source object key is required for copy operation",
          });
        }
      }

      if (node.type === "github") {
        const operation = node.data.githubOperation;
        const repoOptionalOperations = new Set([
          "listOrganizationRepositories",
          "listUserRepositories",
          "getUserRepositories",
          "getUserIssues",
          "inviteUser",
        ]);
        const ownerOptionalOperations = new Set(["getUserIssues", "inviteUser"]);

        // When this GitHub node is attached to an agent as a tool, fields the
        // agent fills at runtime ("Agent will provide this at runtime.") are
        // intentionally left blank in the editor. Skip required-field checks
        // for those so validation does not block running the workflow.
        const isAgentToolNode = edges.value.some(
          (e) => e.source === node.id && e.targetHandle === "tool-input",
        );
        const agentProvidedFields = new Set<string>(
          isAgentToolNode ? (node.data.agentProvidedFields ?? []) : [],
        );
        const fieldAgentProvided = (fieldKey: string): boolean =>
          agentProvidedFields.has(fieldKey);

        if (!node.data.credentialId || !isValidUUID(node.data.credentialId)) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "GitHub",
            message: "Credential is not selected",
          });
        }
        if (!node.data.githubOperation) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "GitHub",
            message: "Operation is not selected",
          });
        }
        if (
          !ownerOptionalOperations.has(operation ?? "") &&
          !fieldAgentProvided("githubOwner") &&
          (!node.data.githubOwner || node.data.githubOwner.trim() === "")
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "GitHub",
            message: "Owner is required",
          });
        }
        if (
          !repoOptionalOperations.has(operation ?? "") &&
          !fieldAgentProvided("githubRepo") &&
          (!node.data.githubRepo || node.data.githubRepo.trim() === "")
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "GitHub",
            message: "Repository is required",
          });
        }
        if (
          operation === "inviteUser" &&
          !(fieldAgentProvided("githubOrganization") && fieldAgentProvided("githubInviteEmail")) &&
          (
            !node.data.githubOrganization ||
            node.data.githubOrganization.trim() === "" ||
            !node.data.githubInviteEmail ||
            node.data.githubInviteEmail.trim() === ""
          )
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "GitHub",
            message: "Organization and email are required to invite a user",
          });
        }

        if (
          (
            operation === "getIssue" ||
            operation === "updateIssue" ||
            operation === "createComment" ||
            operation === "lockIssue"
          ) &&
          !fieldAgentProvided("githubIssueNumber") &&
          (!node.data.githubIssueNumber || node.data.githubIssueNumber.trim() === "")
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "GitHub",
            message: "Issue number is required for this operation",
          });
        }
        if (
          operation === "createComment" &&
          !fieldAgentProvided("githubCommentBody") &&
          (!node.data.githubCommentBody || node.data.githubCommentBody.trim() === "")
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "GitHub",
            message: "Comment body is required for create comment",
          });
        }
        if (
          (
            operation === "createIssue" ||
            operation === "createPullRequest"
          ) &&
          !fieldAgentProvided("githubTitle") &&
          (!node.data.githubTitle || node.data.githubTitle.trim() === "")
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "GitHub",
            message: "Title is required for this operation",
          });
        }
        if (
          operation === "createPullRequest" &&
          !(fieldAgentProvided("githubHead") && fieldAgentProvided("githubBase")) &&
          (
            !node.data.githubHead ||
            node.data.githubHead.trim() === "" ||
            !node.data.githubBase ||
            node.data.githubBase.trim() === ""
          )
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "GitHub",
            message: "Head and base branches are required for create pull request",
          });
        }
        if (
          (
            operation === "createReview" ||
            operation === "getReview" ||
            operation === "listReviews" ||
            operation === "updateReview"
          ) &&
          !fieldAgentProvided("githubPullRequestNumber") &&
          (!node.data.githubPullRequestNumber ||
            node.data.githubPullRequestNumber.trim() === "")
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "GitHub",
            message: "Pull request number is required for review operations",
          });
        }
        if (
          (operation === "getReview" || operation === "updateReview") &&
          !fieldAgentProvided("githubReviewId") &&
          (!node.data.githubReviewId || node.data.githubReviewId.trim() === "")
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "GitHub",
            message: "Review ID is required for this operation",
          });
        }
        if (
          operation === "updateReview" &&
          !fieldAgentProvided("githubReviewBody") &&
          (!node.data.githubReviewBody || node.data.githubReviewBody.trim() === "")
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "GitHub",
            message: "Review body is required for update review",
          });
        }
        if (
          operation === "createReview" &&
          (
            node.data.githubReviewEvent === "REQUEST_CHANGES" ||
            node.data.githubReviewEvent === "COMMENT"
          ) &&
          !fieldAgentProvided("githubReviewBody") &&
          (!node.data.githubReviewBody || node.data.githubReviewBody.trim() === "")
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "GitHub",
            message: "Review body is required for comment and request changes events",
          });
        }
        if (
          (
            operation === "getFile" ||
            operation === "upsertFile" ||
            operation === "deleteFile"
          ) &&
          !fieldAgentProvided("githubFilePath") &&
          (!node.data.githubFilePath || node.data.githubFilePath.trim() === "")
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "GitHub",
            message: "File path is required for this operation",
          });
        }
        if (
          (operation === "upsertFile" || operation === "deleteFile") &&
          !fieldAgentProvided("githubCommitMessage") &&
          (!node.data.githubCommitMessage || node.data.githubCommitMessage.trim() === "")
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "GitHub",
            message: "Commit message is required for file updates",
          });
        }
        if (
          (operation === "getRelease" || operation === "updateRelease" || operation === "deleteRelease") &&
          !fieldAgentProvided("githubReleaseId") &&
          (!node.data.githubReleaseId || node.data.githubReleaseId.trim() === "")
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "GitHub",
            message: "Release ID is required for this operation",
          });
        }
        if (
          operation === "createRelease" &&
          !fieldAgentProvided("githubTagName") &&
          (!node.data.githubTagName || node.data.githubTagName.trim() === "")
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "GitHub",
            message: "Tag name is required for this operation",
          });
        }
        if (
          (
            operation === "getWorkflow" ||
            operation === "dispatchWorkflow" ||
            operation === "enableWorkflow" ||
            operation === "disableWorkflow" ||
            operation === "getWorkflowUsage"
            || operation === "dispatchWorkflowAndWait"
          ) &&
          !fieldAgentProvided("githubWorkflowId") &&
          (!node.data.githubWorkflowId || node.data.githubWorkflowId.trim() === "")
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "GitHub",
            message: "Workflow ID or file name is required for this operation",
          });
        }
        if (
          (operation === "dispatchWorkflow" || operation === "dispatchWorkflowAndWait") &&
          !fieldAgentProvided("githubBranch") &&
          (!node.data.githubBranch || node.data.githubBranch.trim() === "")
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "GitHub",
            message: "Ref or branch is required for workflow dispatch",
          });
        }
      }

      if (node.type === "linear") {
        const operation = node.data.linearOperation;
        if (!node.data.credentialId || !isValidUUID(node.data.credentialId)) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Linear",
            message: "Credential is not selected",
          });
        }
        if (!operation) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Linear",
            message: "Operation is not selected",
          });
        }
        if (
          operation === "createIssue" &&
          (!node.data.linearTeamId?.trim() || !node.data.linearTitle?.trim())
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Linear",
            message: "Team ID and title are required to create an issue",
          });
        }
        if (
          (operation === "getIssue" ||
            operation === "updateIssue" ||
            operation === "deleteIssue" ||
            operation === "addIssueLink" ||
            operation === "createComment" ||
            operation === "listComments") &&
          !node.data.linearIssueId?.trim()
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Linear",
            message: "Issue ID or identifier is required for this operation",
          });
        }
        if (operation === "createComment" && !node.data.linearCommentBody?.trim()) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Linear",
            message: "Comment body is required",
          });
        }
        if (
          (operation === "updateComment" ||
            operation === "deleteComment" ||
            operation === "resolveComment" ||
            operation === "unresolveComment") &&
          !node.data.linearCommentId?.trim()
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Linear",
            message: "Comment ID is required for this operation",
          });
        }
        if (operation === "updateComment" && !node.data.linearCommentBody?.trim()) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Linear",
            message: "Comment body is required",
          });
        }
        if (operation === "addIssueLink" && !node.data.linearIssueLinkUrl?.trim()) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Linear",
            message: "Link URL is required",
          });
        }
      }

      if (node.type === "jira") {
        const operation = node.data.jiraOperation;
        if (!node.data.credentialId || !isValidUUID(node.data.credentialId)) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Jira",
            message: "Credential is not selected",
          });
        }
        if (!operation) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Jira",
            message: "Operation is not selected",
          });
        }
        if (
          operation === "createIssue" &&
          (!node.data.jiraProjectKey?.trim() || !node.data.jiraSummary?.trim())
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Jira",
            message: "Project key and summary are required to create an issue",
          });
        }
        if (operation === "updateIssue") {
          const hasUpdateField =
            !!node.data.jiraSummary?.trim() ||
            !!node.data.jiraDescription?.trim() ||
            !!node.data.jiraAssigneeAccountId?.trim() ||
            !!node.data.jiraLabels?.trim();
          if (!hasUpdateField) {
            errors.push({
              nodeId: node.id,
              nodeLabel: node.data.label,
              nodeType: "Jira",
              message: "At least one field to update is required",
            });
          }
        }
        if (
          (
            operation === "getIssue" ||
            operation === "updateIssue" ||
            operation === "deleteIssue" ||
            operation === "getIssueChangelog" ||
            operation === "notifyIssue" ||
            operation === "listComments" ||
            operation === "createComment" ||
            operation === "getComment" ||
            operation === "updateComment" ||
            operation === "deleteComment" ||
            operation === "listTransitions" ||
            operation === "transitionIssue" ||
            operation === "addAttachment" ||
            operation === "listAttachments"
          ) &&
          !node.data.jiraIssueKey?.trim()
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Jira",
            message: "Issue key or ID is required for this operation",
          });
        }
        if (
          (operation === "getComment" ||
            operation === "updateComment" ||
            operation === "deleteComment") &&
          !node.data.jiraCommentId?.trim()
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Jira",
            message: "Comment ID is required",
          });
        }
        if (
          (operation === "createComment" || operation === "updateComment") &&
          !node.data.jiraCommentBody?.trim()
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Jira",
            message: "Comment body is required",
          });
        }
        if (
          operation === "notifyIssue" &&
          (!node.data.jiraNotifySubject?.trim() || !node.data.jiraNotifyTextBody?.trim())
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Jira",
            message: "Notification subject and text body are required",
          });
        }
        if (operation === "transitionIssue" && !node.data.jiraTransitionId?.trim()) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Jira",
            message: "Transition ID is required",
          });
        }
        if (
          (operation === "getAttachment" || operation === "deleteAttachment") &&
          !node.data.jiraAttachmentId?.trim()
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Jira",
            message: "Attachment ID is required",
          });
        }
        if (
          operation === "addAttachment" &&
          (!node.data.jiraAttachmentFilename?.trim() ||
            !node.data.jiraAttachmentBase64?.trim())
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Jira",
            message: "Attachment filename and base64 content are required",
          });
        }
        if (
          (operation === "getUser" || operation === "deleteUser") &&
          !node.data.jiraAccountId?.trim()
        ) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Jira",
            message: "Account ID is required",
          });
        }
        if (operation === "createUser" && !node.data.jiraUserEmail?.trim()) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Jira",
            message: "User email is required",
          });
        }
      }

      if (node.type === "sentry") {
        const operation = node.data.sentryOperation;

        if (!node.data.credentialId || !isValidUUID(node.data.credentialId)) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Sentry",
            message: "Credential is not selected",
          });
        }
        if (!operation) {
          errors.push({
            nodeId: node.id,
            nodeLabel: node.data.label,
            nodeType: "Sentry",
            message: "Operation is not selected",
          });
        }

        if (operation) {
          const metadata = getSentryOperationMetadata(operation);
          metadata.requiredFields.forEach((fieldKey) => {
            const value = node.data[fieldKey];
            if (typeof value !== "string" || !value.trim()) {
              const field = metadata.fields.find((item) => item.key === fieldKey);
              errors.push({
                nodeId: node.id,
                nodeLabel: node.data.label,
                nodeType: "Sentry",
                message: `${field?.label ?? "Field"} is required`,
              });
            }
          });
          if (
            metadata.requiredFields.includes("sentryPayload") &&
            (!node.data.sentryPayload?.trim() || node.data.sentryPayload.trim() === "{}")
          ) {
            errors.push({
              nodeId: node.id,
              nodeLabel: node.data.label,
              nodeType: "Sentry",
              message: "Payload JSON must include at least one field",
            });
          }
          if (
            operation === "updateIssue" &&
            !node.data.sentryStatus?.trim() &&
            !node.data.sentryAssignedTo?.trim()
          ) {
            errors.push({
              nodeId: node.id,
              nodeLabel: node.data.label,
              nodeType: "Sentry",
              message: "Status or Assigned To is required",
            });
          }
        }
      }
    }

    return {
      isValid: errors.length === 0,
      errors,
    };
  }

  async function validateExecuteTargetsExist(targetNodeId?: string): Promise<ValidationResult> {
    const scope = targetNodeId ? workflowRunNodeIds(nodes.value, edges.value, targetNodeId) : null;
    const errors: ValidationError[] = [];
    let validWorkflowIds = new Set<string>();

    try {
      const workflows = await workflowApi.list();
      validWorkflowIds = new Set(workflows.map((workflow) => workflow.id));
    } catch {
      return { isValid: true, errors: [] };
    }

    for (const node of nodes.value) {
      if (node.data.active === false || node.type !== "execute" || (scope && !scope.has(node.id))) continue;

      const executeWorkflowId = (node.data.executeWorkflowId as string | undefined) ?? "";
      const existsInOptions = !!executeWorkflowId && validWorkflowIds.has(executeWorkflowId);
      if (!executeWorkflowId || !existsInOptions) {
        errors.push({
          nodeId: node.id,
          nodeLabel: node.data.label,
          nodeType: "Execute",
          message: "Target workflow is not selected",
        });
      }
    }

    return {
      isValid: errors.length === 0,
      errors,
    };
  }

  function setAgentMemoryGraphDialogOpen(open: boolean): void {
    agentMemoryGraphDialogOpen.value = open;
  }

  function duplicateSelectedNodes(): void {
    if (selectedNodeIds.value.size === 0) return;

    saveToHistory();

    const nodesToDuplicate = nodes.value.filter((n) =>
      selectedNodeIds.value.has(n.id),
    );

    const oldToNewIdMap = new Map<string, string>();
    const newNodes: WorkflowNode[] = [];

    for (const node of nodesToDuplicate) {
      const newId = `node_${Date.now()}_${Math.random().toString(36).substr(2, 9)}`;
      oldToNewIdMap.set(node.id, newId);

      const uniqueLabel = generateUniqueNodeLabel(node.data.label);
      const newNode: WorkflowNode = {
        id: newId,
        type: node.type,
        position: {
          x: node.position.x + 50,
          y: node.position.y + 50,
        },
        data: { ...node.data, label: uniqueLabel },
      };
      newNodes.push(newNode);
      nodes.value.push(newNode);
    }

    const nodeIdSet = new Set(nodesToDuplicate.map((n) => n.id));
    const edgesToDuplicate = edges.value.filter(
      (e) => nodeIdSet.has(e.source) && nodeIdSet.has(e.target),
    );

    for (const edge of edgesToDuplicate) {
      const newSourceId = oldToNewIdMap.get(edge.source);
      const newTargetId = oldToNewIdMap.get(edge.target);
      if (newSourceId && newTargetId) {
        const newEdge: WorkflowEdge = {
          id: `edge_${newSourceId}_${newTargetId}_${Date.now()}`,
          source: newSourceId,
          target: newTargetId,
          sourceHandle: edge.sourceHandle,
          targetHandle: edge.targetHandle,
        };
        if (isEdgeAllowed(newEdge)) {
          edges.value.push(newEdge);
        }
      }
    }

    hasUnsavedChanges.value = true;
    selectNodes(newNodes.map((n) => n.id));
  }

  interface ExtractInfo {
    nodes: WorkflowNode[];
    edges: WorkflowEdge[];
    externalInputs: Array<{
      sourceNodeId: string;
      sourceNodeLabel: string;
      targetNodeId: string;
      sourceHandle?: string;
    }>;
    externalOutputs: Array<{
      sourceNodeId: string;
      targetNodeId: string;
      targetNodeLabel: string;
      sourceHandle?: string;
    }>;
  }

  function getExtractInfo(): ExtractInfo {
    const selectedIds = new Set(selectedNodeIds.value);
    const selectedNodesArr = nodes.value.filter((n) => selectedIds.has(n.id));
    const internalEdges = edges.value.filter(
      (e) => selectedIds.has(e.source) && selectedIds.has(e.target),
    );

    const externalInputs: ExtractInfo["externalInputs"] = [];
    const externalOutputs: ExtractInfo["externalOutputs"] = [];

    for (const edge of edges.value) {
      if (!selectedIds.has(edge.source) && selectedIds.has(edge.target)) {
        const sourceNode = nodes.value.find((n) => n.id === edge.source);
        if (sourceNode) {
          externalInputs.push({
            sourceNodeId: edge.source,
            sourceNodeLabel: sourceNode.data.label,
            targetNodeId: edge.target,
            sourceHandle: edge.sourceHandle,
          });
        }
      }

      if (selectedIds.has(edge.source) && !selectedIds.has(edge.target)) {
        const targetNode = nodes.value.find((n) => n.id === edge.target);
        if (targetNode) {
          externalOutputs.push({
            sourceNodeId: edge.source,
            targetNodeId: edge.target,
            targetNodeLabel: targetNode.data.label,
            sourceHandle: edge.sourceHandle,
          });
        }
      }
    }

    return {
      nodes: selectedNodesArr,
      edges: internalEdges,
      externalInputs,
      externalOutputs,
    };
  }

  function replaceNodesWithExecute(
    nodeIds: string[],
    executeWorkflowId: string,
    executeWorkflowName: string,
    extractedNodeLabels: string[] = [],
  ): void {
    saveToHistory();

    const nodeIdSet = new Set(nodeIds);
    const extractInfo = getExtractInfo();

    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;

    for (const node of extractInfo.nodes) {
      minX = Math.min(minX, node.position.x);
      minY = Math.min(minY, node.position.y);
      maxX = Math.max(maxX, node.position.x);
      maxY = Math.max(maxY, node.position.y);
    }

    const centerX = (minX + maxX) / 2;
    const centerY = (minY + maxY) / 2;

    const executeNodeId = `node_${Date.now()}_${Math.random().toString(36).substr(2, 9)}`;
    const uniqueLabel = generateUniqueNodeLabel("execute");

    let executeInputRef = "$input";
    if (extractInfo.externalInputs.length > 0) {
      const firstInput = extractInfo.externalInputs[0];
      const sourceNode = nodes.value.find(
        (n) => n.id === firstInput.sourceNodeId,
      );
      if (sourceNode) {
        const isTextInput = sourceNode.type === "textInput";
        if (isTextInput) {
          const inputFields = sourceNode.data.inputFields as
            | Array<{ key: string }>
            | undefined;
          const fieldKey = inputFields?.[0]?.key || "text";
          executeInputRef = `$${firstInput.sourceNodeLabel}.body.${fieldKey}`;
        } else {
          executeInputRef = `$${firstInput.sourceNodeLabel}`;
        }
      }
    }

    const executeNode: WorkflowNode = {
      id: executeNodeId,
      type: "execute",
      position: { x: centerX, y: centerY },
      data: {
        label: uniqueLabel,
        executeWorkflowId: executeWorkflowId,
        targetWorkflowName: executeWorkflowName,
        executeInput: executeInputRef,
        executeTargets: [],
        executeInputMappings: [{ key: "data", value: executeInputRef }],
        targetWorkflowInputFields: [{ key: "data" }],
      },
    };

    nodes.value.push(executeNode);

    for (const input of extractInfo.externalInputs) {
      const newEdge: WorkflowEdge = {
        id: `edge_${input.sourceNodeId}_${executeNodeId}_${Date.now()}`,
        source: input.sourceNodeId,
        target: executeNodeId,
        sourceHandle: input.sourceHandle,
        targetHandle: "input",
      };
      edges.value.push(newEdge);
    }

    for (const output of extractInfo.externalOutputs) {
      const newEdge: WorkflowEdge = {
        id: `edge_${executeNodeId}_${output.targetNodeId}_${Date.now()}`,
        source: executeNodeId,
        target: output.targetNodeId,
        sourceHandle: undefined,
        targetHandle: "input",
      };
      edges.value.push(newEdge);
    }

    edges.value = edges.value.filter(
      (e) => !nodeIdSet.has(e.source) && !nodeIdSet.has(e.target),
    );

    nodes.value = nodes.value.filter((n) => !nodeIdSet.has(n.id));

    if (extractedNodeLabels.length > 0) {
      const downstreamNodeIds = new Set(
        extractInfo.externalOutputs.map((o) => o.targetNodeId),
      );
      const labelMap = new Map<string, string>();

      for (const output of extractInfo.externalOutputs) {
        const sourceNode = extractInfo.nodes.find(
          (n) => n.id === output.sourceNodeId,
        );
        if (sourceNode) {
          const label = sourceNode.data.label;
          let fieldPath = "";
          if (sourceNode.type === "set") {
            const mappings = sourceNode.data.mappings as
              | Array<{ key: string }>
              | undefined;
            if (mappings && mappings.length > 0) {
              fieldPath = `.${mappings[0].key}`;
            }
          } else if (sourceNode.type === "llm") {
            fieldPath = ".text";
          }
          if (fieldPath) {
            labelMap.set(
              `${label}${fieldPath}`,
              `$${uniqueLabel}.outputs.output.result`,
            );
          }
          labelMap.set(label, `$${uniqueLabel}.outputs.output.result`);
        }
      }

      for (const node of nodes.value) {
        if (downstreamNodeIds.has(node.id)) {
          node.data = replaceNodeLabelRefs(node.data, labelMap);
        }
      }
    }

    clearSelection();
    selectNode(executeNodeId);
    hasUnsavedChanges.value = true;
  }

  return {
    currentWorkflow,
    nodes,
    edges,
    chartActionResultIds,
    graphLoadSeq,
    currentExecutionId,
    setCollabHooks,
    applyRemoteGraph,
    revertLocalGraph,
    replaceGraphFromPeer,
    adoptPeerSave,
    refreshWorkflowSettings,
    openExternalSaveConflict,
    selectedNodeId,
    selectedNodeIds,
    selectedNode,
    selectedNodes,
    executionResult,
    highlightPayload,
    nodeResults,
    agentProgressLogs,
    llmBatchProgressLogs,
    executionHistoryList,
    executionHistoryDetails,
    executionHistoryTotal,
    isHistoryLoading,
    isHistoryLoadingMore,
    isHistoryDetailLoading,
    fetchExecutionHistoryEntry,
    upsertExecutionHistoryEntry,
    applyUnlockedHistoryEntry,
    applyExecutionHistoryEntry,
    applyExecutionResultSnapshot,
    isExecuting,
    isObservingExecution,
    serverClockOffsetMs,
    isSaving,
    hasUnsavedChanges,
    isReadOnly,
    runningNodeIds,
    pendingNodeDeletion,
    clipboardNode,
    canUndo,
    canRedo,
    loadWorkflow,
    saveWorkflow,
    forceSaveWorkflow,
    cancelStaleSave,
    workflowLoadedAt,
    staleSaveDialogOpen,
    staleSaveServerUpdatedAt,
    staleSaveBlockedARun,
    staleSaveMode,
    reloadStaleWorkflowAndRun,
    updateMetadata,
    addNode,
    updateNode,
    toggleNodeActive,
    toggleSelectedNodesActive,
    prepareNodeDeletion,
    removeNode,
    addEdge,
    removeEdge,
    copyNode,
    cutNode,
    pasteNode,
    generateUniqueNodeLabel,
    selectNode,
    selectNodes,
    suppressVueFlowSelectionEcho,
    setSuppressVueFlowSelectionEcho,
    setExpressionGraphNavigateHandler,
    runExpressionGraphNavigate,
    expressionEvaluateFallbackOpen,
    expressionEvaluateFallbackNodeId,
    openExpressionEvaluateFallbackDialog,
    closeExpressionEvaluateFallbackDialog,
    addToSelection,
    removeFromSelection,
    toggleNodeSelection,
    selectAllNodes,
    clearSelection,
    isNodeSelected,
    removeSelectedNodes,
    updateNodePosition,
    setNodeStatus,
    clearNodeStatuses,
    executeWorkflow,
    observeExecution,
    lockedLiveExecutionId,
    lockedRunKind,
    requestHistoryUnlock,
    unlockLiveExecution,
    dismissLockedLiveExecution,
    disconnectExecutionObservation,
    stopExecution,
    stopExecutionIfCurrent,
    clearWorkflow,
    clearExecution,
    getLatestNodeResult,
    clearCanvas,
    clearExecutionHistory,
    deleteExecutionHistoryEntry,
    fetchExecutionHistory,
    fetchMoreExecutionHistory,
    propertiesPanelOpen,
    propertiesPanelVisible,
    setPropertiesPanelVisible,
    mobileNodeExecutionDetailNodeId,
    openMobileNodeExecutionDetail,
    closeMobileNodeExecutionDetail,
    mobileEditorTab,
    analysisPanelOpen,
    analysisNoteEmpty,
    refreshAnalysisNoteEmpty,
    agentMemoryGraphDialogOpen,
    setAgentMemoryGraphDialogOpen,
    propertiesPanelTab,
    openPropertiesPanel,
    timelinePickedNodeResultIndex,
    setTimelinePickedNodeResultIndex,
    evaluateLoopSelection,
    setEvaluateLoopSelection,
    clearEvaluateLoopSelection,
    skipPrimaryExpandOnNextPropertiesOpen,
    clearSkipPrimaryExpandOnNextPropertiesOpen,
    focusField,
    clearFocusField,
    debugPanelHeight,
    setDebugPanelHeight,
    nodeSearchQuery,
    setNodeSearchQuery,
    clearNodeSearchQuery,
    pendingConnectionSource,
    setPendingConnectionSource,
    clearPendingConnectionSource,
    pendingInsertEdge,
    setPendingInsertEdge,
    clearPendingInsertEdge,
    insertNodeBetween,
    shouldTidyUp,
    requestTidyUp,
    clearTidyUp,
    undo,
    redo,
    canTogglePin,
    togglePinnedData,
    toggleAllPinnedData,
    toggleSelectedNodesPinnedData,
    broughtHistoryExecutionId,
    broughtHistoryNodeResults,
    dirtyNodeIdsSinceHistoryBring,
    broughtHistoryHasFailedNodes,
    dismissBroughtHistoryBar,
    runUntilNodeId,
    runUntilNode,
    runInputFocusRequest,
    runInputFields,
    prepareNodeRun,
    aiFocusNodeId,
    aiFocusRequest,
    aiFocusNode,
    focusAssistantOnNode,
    canvasFocusRequest,
    goToNode,
    runInputText,
    runInputValues,
    runInputJson,
    allInputFields,
    webhookBodyMode,
    buildLegacyExecutionBody,
    resetRunInputJsonFromMode,
    buildExecutionRequestBody,
    validateWorkflow,
    validateExecuteTargetsExist,
    pendingHistoryInputs,
    pendingHistoryNodeResults,
    pendingHistoryExecutionResult,
    loadHistoryInputs,
    duplicateSelectedNodes,
    getExtractInfo,
    replaceNodesWithExecute,
  };
});
