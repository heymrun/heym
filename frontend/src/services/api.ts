import axios, { type InternalAxiosRequestConfig } from "axios";

import { heymClientHeaders } from "@/constants/httpIdentity";
import { StreamHttpError } from "@/lib/streamErrors";
import type {
  Alert,
  AlertDraftRequest,
  AlertDraftResponse,
  AlertEvent,
  AlertEventListResponse,
  AlertEventTimeRange,
  AlertListFilters,
  AlertListResponse,
  AlertPayload,
  AlertPreview,
  AlertPreviewRequest,
  AlertShareEntry,
  AlertTeamShareEntry,
  AlertUpdatePayload,
} from "@/types/alerts";
import type {
  LoginRequest,
  LoginResponse,
  PasswordChangeRequest,
  RegisterRequest,
  User,
  UserUpdateRequest,
} from "@/types/auth";
import type { FileAttachmentPayload } from "@/types/chat";
import type {
  CreateTemplateRequest,
  NodeTemplate,
  TemplateListResponse,
  WorkflowTemplate,
} from "@/features/templates/types/template.types";
import type {
  BrowserVaultEntry,
  BrowserVaultEntryInput,
  CodexDeviceSignInPoll,
  CodexDeviceSignInStart,
  CodexUsage,
  Credential,
  CredentialForIntellisense,
  CredentialListItem,
  ModelRouterConfigResponse,
  CredentialShare,
  CredentialType,
  CreateCredentialRequest,
  CredentialTestRequest,
  CredentialTestResponse,
  LLMModel,
  NotionDataSourcesResponse,
  NotionPagesResponse,
  OpenCodeUsage,
  SupabaseColumnsResponse,
  ClickHouseColumnsResponse,
  SupabaseTablesResponse,
  UpdateCredentialRequest,
} from "@/types/credential";
import type {
  LLMPricingCustomPayload,
  LLMPricingPatchPayload,
  LLMPricingRow,
  LLMPricingSyncStatus,
} from "@/types/pricing";
import type {
  LLMTraceDetail,
  LLMTraceListResponse,
  TraceStatsResponse,
  TraceTimeRange,
} from "@/types/trace";
import type {
  ActiveExecutionItem,
  AgentProgressEvent,
  AllExecutionHistoryEntry,
  AllExecutionHistoryEntryLight,
  CodexFollowup,
  CodexFollowupAnswerPayload,
  ExpressionCompletionPreviewRequest,
  ExpressionCompletionPreviewResponse,
  ExpressionEvaluateRequest,
  ExpressionEvaluateResponse,
  ExecutionResult,
  FileUploadSlotStatus,
  Folder,
  FolderTree,
  FolderWithContents,
  HITLDecisionPayload,
  HITLReview,
  HistoryListResponse,
  InputField,
  LLMBatchProgressEvent,
  NodeResult,
  QueuedRunEvent,
  ServerExecutionHistory,
  ExecutionToken,
  ExecutionTokenListItem,
  WebhookBodyMode,
  Workflow,
  WorkflowListItem,
  WorkflowEdit,
  WorkflowEditHistory,
  WorkflowVersion,
  WorkflowVersionDiff,
  WorkflowShare,
  WorkflowSharePermission,
  WorkflowTeamShare,
  DecisionQuestionsSuggestion,
} from "@/types/workflow";
import type {
  AnalyticsQueryOptions,
  AnalyticsStats,
  NodeTypeAnalytics,
  TimeSeriesMetrics,
  WorkflowBreakdownItem,
  WorkflowBreakdownResponse,
} from "@/types/analytics";
import type {
  CreateGlobalVariableRequest,
  GlobalVariable,
  GlobalVariableListItem,
  GlobalVariableShare,
  UpdateGlobalVariableRequest,
} from "@/types/globalVariable";
import type {
  AgentCandidate,
  AgentMetrics,
  AgentSuite,
  AgentSuiteReport,
  AgentSuiteRun,
  AgentSuiteRunInputs,
  AgentSuiteRunSummary,
  CreateAgentSuiteRunRequest,
  CreateAgentSuiteRequest,
  CreateSuiteRequest,
  CreateTestCaseRequest,
  EvalRun,
  EvalRunListItem,
  EvalSuite,
  EvalSuiteListItem,
  GenerateTestDataRequest,
  GenerateTestDataResponse,
  HistoryCasePreviewPage,
  HistorySourceNode,
  OptimizePromptRequest,
  OptimizePromptResponse,
  RunEvalsRequest,
  UpdateAgentSuiteRequest,
  UpdateSuiteRequest,
  UpdateTestCaseRequest,
} from "@/types/evals";
import type {
  AddTeamMemberRequest,
  CreateTeamRequest,
  Team,
  TeamDetail,
  TeamShare,
  TeamSharedEntities,
  UpdateTeamRequest,
} from "@/types/team";
import type {
  AgentMemoryAiInsertRequest,
  AgentMemoryAiInsertResponse,
  AgentMemoryClearResponse,
  AgentMemoryEdgeDTO,
  AgentMemoryGraphResponse,
  AgentMemoryNodeDTO,
} from "@/types/agentMemory";
import type { ExpressionGenerateRequest, ExpressionGenerateResponse } from "@/types/expression";
import type {
  ChatWidgetChange,
  DashboardData,
  DashboardShare,
  DashboardSharePermission,
  DashboardSummary,
  DashboardTeamShare,
  DashboardWidget,
  FileRunSlot,
  HitlFilter,
  HitlQueue,
  HitlSource,
  RecordFormat,
  WidgetRunResult,
  WidgetCreateRequest,
  WidgetActionEvent,
  WidgetDataResponse,
  WidgetUpdateRequest,
} from "@/types/dashboard";
import type { FileRunResult } from "@/types/quickDrawer";
import type { RagIngestJobList } from "@/types/ragIngest";
import type { ApprovalItem } from "@/types/review";
import type {
  BoardCard,
  BoardColumn,
  BoardCreatePayload,
  BoardMember,
  BoardShare,
  BoardTeamShare,
  BoardUpdatePayload,
  BoardState,
  BoardSummary,
  CardActivity,
  CardAttachment,
  CardCreatePayload,
  CardDetail,
  CardUpdatePayload,
  ColumnUpdatePayload,
} from "@/types/board";
import type {
  AssistantToolEndEvent,
  AssistantToolStartEvent,
  BrowserDecision,
  WaitingBrowser,
  ChatLiveEvent,
  Conversation,
  ConversationCreate,
  ConversationDetail,
  ConversationUpdate,
  ContextUsage,
  EvalSuitePreview,
  Message,
  NextPromptResponse,
  QueuedMessage,
  ReplyRegenerateResponse,
  ReplyVersionInfo,
  SendMessageResponse,
  ToolCallTerminalStatus,
  WorkflowPreview,
} from "@/types/chat";
import { decisionBody, parseBrowserEvent } from "@/lib/chatBrowser";
import { isProxyFailure, readPart, StreamLostError } from "@/lib/chatReconnect";
import { parseChatWidgetChange } from "@/lib/chatWidgetChange";
import { parseEvalSuiteSaved } from "@/lib/evalSuitePreview";
import { widgetItem } from "@/lib/reviewQuestion";
import { postResultStream } from "@/services/resultStream";

const API_URL = import.meta.env.VITE_API_URL || "";
const AI_REQUEST_TIMEOUT_MS = 120_000;
const TOOL_CALL_TERMINAL_STATUSES: readonly ToolCallTerminalStatus[] = [
  "success",
  "error",
  "pending",
  "timeout",
  "cancelled",
];

function parseToolCallTerminalStatus(value: unknown): ToolCallTerminalStatus {
  return TOOL_CALL_TERMINAL_STATUSES.includes(value as ToolCallTerminalStatus)
    ? (value as ToolCallTerminalStatus)
    : "error";
}

const api = axios.create({
  baseURL: `${API_URL}/api`,
  headers: {
    "Content-Type": "application/json",
    ...heymClientHeaders,
  },
  withCredentials: true,
});

let requestGuard: ((config: InternalAxiosRequestConfig) => string | null) | null = null;

/** A live run of a workflow with encrypted run history: watching it needs an audited unlock. */
export class EncryptedRunLockedError extends Error {
  constructor() {
    super("This run is encrypted. Unlock it to watch it live.");
    this.name = "EncryptedRunLockedError";
  }
}

/** Lets a mode refuse requests before they leave, e.g. writes while following someone. */
export function setRequestGuard(
  guard: ((config: InternalAxiosRequestConfig) => string | null) | null,
): void {
  requestGuard = guard;
}

api.interceptors.request.use((config) => {
  const reason = requestGuard?.(config);
  return reason ? Promise.reject(new axios.CanceledError(reason)) : config;
});

/** The server's `detail` for a failed request, else the error's message, else `fallback`. */
export function getErrorDetail(error: unknown, fallback: string): string {
  if (axios.isAxiosError(error)) {
    const detail = error.response?.data?.detail;
    if (typeof detail === "string" && detail.trim()) {
      return detail;
    }
  }
  if (error instanceof Error && error.message) {
    return error.message;
  }
  return fallback;
}

async function getFetchErrorDetail(response: Response): Promise<string> {
  const fallback = `HTTP error! status: ${response.status}`;
  try {
    const contentType = response.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
      const data = await response.json();
      if (typeof data?.detail === "string" && data.detail.trim()) {
        return data.detail;
      }
    } else {
      const text = await response.text();
      if (text.trim()) {
        return text;
      }
    }
  } catch {
    return fallback;
  }
  return fallback;
}

export interface AppVersionInfo {
  version: string;
  latest_version: string | null;
  update_available: boolean;
  release_url: string | null;
  compare_url: string | null;
  compare_label: string | null;
  source: string;
  checked_at: string | null;
  error: string | null;
}

export interface WorkflowExecuteOptions {
  bodyMode?: WebhookBodyMode;
  testRun?: boolean;
  triggerSource?: string;
  /** When false, request full JSON (node_results, etc.). Default API behavior is outputs-only (x-simple-response). */
  simpleResponse?: boolean;
  /** Streaming only: the run is waiting for a concurrency slot (sent again when its place changes). */
  onQueued?: (data: QueuedRunEvent) => void;
  /** Editor test run only: per-node outputs pinned ephemerally for this single execution. */
  pinnedOutputs?: Record<string, unknown>;
}

export function buildWorkflowExecuteRequest(
  body: unknown,
  options?: WorkflowExecuteOptions & { runUntilNodeId?: string },
): { payload: unknown; query: string; headers: Record<string, string> } {
  const bodyMode = options?.bodyMode || "legacy";
  const testRun = options?.testRun ?? false;
  const triggerSource = options?.triggerSource?.trim();
  const queryParams = new URLSearchParams();
  const headers: Record<string, string> = {};

  if (testRun) {
    queryParams.set("test_run", "true");
  }
  if (triggerSource) {
    queryParams.set("trigger_source", triggerSource);
  }
  if (options?.runUntilNodeId) {
    queryParams.set("run_until_node_id", options.runUntilNodeId);
  }
  const query = queryParams.toString() ? `?${queryParams.toString()}` : "";

  const pinnedOutputs = options?.pinnedOutputs;
  const hasPinnedOutputs =
    testRun &&
    pinnedOutputs != null &&
    Object.keys(pinnedOutputs).length > 0;

  if (hasPinnedOutputs) {
    headers["X-Heym-Execute-Envelope"] = "1";
    return {
      payload: {
        inputs: body === undefined ? {} : body,
        test_run: true,
        pinned_outputs: pinnedOutputs,
      },
      query,
      headers,
    };
  }

  if (bodyMode === "generic") {
    return {
      payload: body === undefined ? {} : body,
      query,
      headers,
    };
  }

  return {
    payload: {
      inputs: body === undefined ? {} : body,
      test_run: testRun,
    },
    query,
    headers,
  };
}

let _isRefreshing = false;
let _refreshQueue: Array<{ resolve: () => void; reject: (err: Error) => void }> = [];

const CHAT_RATE_LIMIT_MAX_RETRIES = 3;

function _getRetryAfterMs(error: { response?: { headers?: Record<string, unknown> } }): number | null {
  const headers = error.response?.headers;
  if (!headers) return null;
  const raw = headers["retry-after"] ?? headers["Retry-After"];
  if (typeof raw !== "string" || !raw.trim()) return null;
  const seconds = Number(raw);
  if (Number.isFinite(seconds) && seconds >= 0) return Math.min(seconds * 1000, 30_000);
  const date = Date.parse(raw);
  if (Number.isFinite(date)) return Math.max(0, Math.min(date - Date.now(), 30_000));
  return null;
}

api.interceptors.response.use(
  (response) => response,
  async (error) => {
    const originalRequest = error.config;

    if (
      error.response?.status === 429 &&
      typeof originalRequest?.url === "string" &&
      originalRequest.url.includes("/chats")
    ) {
      const attempts = (originalRequest._chatRateLimitRetries as number | undefined) ?? 0;
      if (attempts < CHAT_RATE_LIMIT_MAX_RETRIES) {
        originalRequest._chatRateLimitRetries = attempts + 1;
        const backoff = _getRetryAfterMs(error) ?? Math.min(500 * 2 ** attempts, 4_000);
        await new Promise<void>((resolve) => setTimeout(resolve, backoff));
        return api(originalRequest);
      }
    }

    // Only skip automatic token refresh for endpoints where retrying after a
    // refresh would be wrong or cause an infinite loop:
    //  - /auth/refresh  → refreshing a failed refresh = infinite loop
    //  - /auth/login    → a 401 here means wrong credentials, not an expired session
    //  - /auth/register → same as login
    //
    // /auth/me MUST be allowed to trigger a refresh: the access-token cookie
    // expires on a timer and the app calls /auth/me on every page load to
    // restore the session.  Without this, the user is logged out the moment the
    // access token expires even though the refresh token is still valid.
    const url = originalRequest.url as string | undefined;
    const shouldSkipRefresh =
      url?.includes("/auth/refresh") ||
      url?.includes("/auth/login") ||
      url?.includes("/auth/register");

    if (error.response?.status === 401 && !originalRequest._retry && !shouldSkipRefresh) {
      originalRequest._retry = true;

      if (_isRefreshing) {
        return new Promise<void>((resolve, reject) => {
          _refreshQueue.push({ resolve, reject });
        }).then(() => api(originalRequest));
      }

      _isRefreshing = true;
      try {
        await axios.post(
          `${API_URL}/api/auth/refresh`,
          {},
          { withCredentials: true, headers: { ...heymClientHeaders } },
        );
        _refreshQueue.forEach(({ resolve }) => resolve());
        _refreshQueue = [];
        return api(originalRequest);
      } catch (refreshError) {
        _refreshQueue.forEach(({ reject }) => reject(refreshError instanceof Error ? refreshError : new Error("Session expired")));
        _refreshQueue = [];
        // Avoid a full-page-reload loop when already on /login, and never
        // redirect portal pages (/chat/*) to the main app login — portals
        // handle their own authentication independently.
        const path = window.location.pathname;
        if (
          !path.startsWith("/login") &&
          !path.startsWith("/register") &&
          !path.startsWith("/chat/") &&
          !path.startsWith("/review/")
        ) {
          window.location.href = "/login";
        }
      } finally {
        _isRefreshing = false;
      }
    }
    return Promise.reject(error);
  },
);

export const authApi = {
  login: async (data: LoginRequest): Promise<LoginResponse> => {
    const response = await api.post<LoginResponse>("/auth/login", data);
    return response.data;
  },

  completeMfa: async (data: {
    challenge_token: string;
    code: string;
    setup_token?: string | null;
  }): Promise<LoginResponse> => {
    const response = await api.post<LoginResponse>("/auth/login/mfa", data);
    return response.data;
  },

  register: async (data: RegisterRequest): Promise<LoginResponse> => {
    const response = await api.post<LoginResponse>("/auth/register", data);
    return response.data;
  },

  logout: async (): Promise<void> => {
    await api.post("/auth/logout");
  },

  getMe: async (): Promise<User> => {
    const response = await api.get<User>("/auth/me");
    return response.data;
  },

  updateMe: async (data: UserUpdateRequest): Promise<User> => {
    const response = await api.put<User>("/auth/me", data);
    return response.data;
  },

  changePassword: async (data: PasswordChangeRequest): Promise<void> => {
    await api.post("/auth/change-password", {
      current_password: data.currentPassword,
      new_password: data.newPassword,
    });
  },
};

export const avatarApi = {
  // Same-origin <img> URL; the access-token cookie authenticates it. 404 means no Gravatar.
  url: (userId: string): string => `${API_URL}/api/avatars/${encodeURIComponent(userId)}`,
};

export const versionApi = {
  getInfo: async (): Promise<AppVersionInfo> => {
    const response = await api.get<AppVersionInfo>("/version", {
      params: { t: Date.now() },
    });
    return response.data;
  },
};

// Newest `updated_at` this tab has itself written, per workflow id. The stale-save check compares
// against it so a workflow the user edited from a settings dialog, the properties panel, or the
// dashboard is not mistaken for a concurrent edit by someone else. Recorded here rather than at
// each call site so new writers are covered without having to remember to opt in.
const lastWrittenWorkflowRevisions = new Map<string, string>();

export function lastWrittenWorkflowRevision(id: string): string | null {
  return lastWrittenWorkflowRevisions.get(id) ?? null;
}

function noteWorkflowRevision(workflow: Workflow): Workflow {
  if (workflow.id && workflow.updated_at) {
    lastWrittenWorkflowRevisions.set(workflow.id, workflow.updated_at);
  }
  return workflow;
}

export const workflowApi = {
  list: async (): Promise<WorkflowListItem[]> => {
    const response = await api.get<WorkflowListItem[]>("/workflows");
    return response.data;
  },

  listWithInputs: async (): Promise<WorkflowWithInputs[]> => {
    const response = await api.get<WorkflowWithInputs[]>(
      "/workflows/with-inputs",
    );
    return response.data;
  },

  get: async (id: string): Promise<Workflow> => {
    const response = await api.get<Workflow>(`/workflows/${id}`);
    return response.data;
  },

  getAnalysisNote: async (
    workflowId: string,
  ): Promise<AnalysisNoteResponse> => {
    const response = await api.get<AnalysisNoteResponse>(
      `/workflows/${workflowId}/analysis-note`,
    );
    return response.data;
  },

  saveAnalysisNote: async (
    workflowId: string,
    content: string,
    baseRevision: number,
  ): Promise<AnalysisNoteResponse> => {
    const response = await api.put<AnalysisNoteResponse>(
      `/workflows/${workflowId}/analysis-note`,
      { content, base_revision: baseRevision },
    );
    return response.data;
  },

  getAgentMemoryGraph: async (
    workflowId: string,
    canvasNodeId: string,
  ): Promise<AgentMemoryGraphResponse> => {
    const enc = encodeURIComponent(canvasNodeId);
    const response = await api.get<AgentMemoryGraphResponse>(
      `/workflows/${workflowId}/nodes/${enc}/agent-memory/graph`,
    );
    return response.data;
  },

  createAgentMemoryNode: async (
    workflowId: string,
    canvasNodeId: string,
    body: {
      entity_name: string;
      entity_type: string;
      properties?: Record<string, unknown>;
      confidence?: number;
    },
  ): Promise<AgentMemoryNodeDTO> => {
    const enc = encodeURIComponent(canvasNodeId);
    const response = await api.post<AgentMemoryNodeDTO>(
      `/workflows/${workflowId}/nodes/${enc}/agent-memory/nodes`,
      body,
    );
    return response.data;
  },

  updateAgentMemoryNode: async (
    workflowId: string,
    memoryNodeId: string,
    body: {
      entity_name?: string;
      entity_type?: string;
      properties?: Record<string, unknown>;
      confidence?: number;
    },
  ): Promise<AgentMemoryNodeDTO> => {
    const response = await api.put<AgentMemoryNodeDTO>(
      `/workflows/${workflowId}/agent-memory/nodes/${memoryNodeId}`,
      body,
    );
    return response.data;
  },

  deleteAgentMemoryNode: async (workflowId: string, memoryNodeId: string): Promise<void> => {
    await api.delete(`/workflows/${workflowId}/agent-memory/nodes/${memoryNodeId}`);
  },

  createAgentMemoryEdge: async (
    workflowId: string,
    canvasNodeId: string,
    body: {
      source_entity_name: string;
      target_entity_name: string;
      relationship_type: string;
      properties?: Record<string, unknown>;
      confidence?: number;
    },
  ): Promise<AgentMemoryEdgeDTO> => {
    const enc = encodeURIComponent(canvasNodeId);
    const response = await api.post<AgentMemoryEdgeDTO>(
      `/workflows/${workflowId}/nodes/${enc}/agent-memory/edges`,
      body,
    );
    return response.data;
  },

  updateAgentMemoryEdge: async (
    workflowId: string,
    memoryEdgeId: string,
    body: {
      relationship_type?: string;
      properties?: Record<string, unknown>;
      confidence?: number;
    },
  ): Promise<AgentMemoryEdgeDTO> => {
    const response = await api.put<AgentMemoryEdgeDTO>(
      `/workflows/${workflowId}/agent-memory/edges/${memoryEdgeId}`,
      body,
    );
    return response.data;
  },

  deleteAgentMemoryEdge: async (workflowId: string, memoryEdgeId: string): Promise<void> => {
    await api.delete(`/workflows/${workflowId}/agent-memory/edges/${memoryEdgeId}`);
  },

  aiInsertAgentMemory: async (
    workflowId: string,
    canvasNodeId: string,
    body: AgentMemoryAiInsertRequest,
  ): Promise<AgentMemoryAiInsertResponse> => {
    const enc = encodeURIComponent(canvasNodeId);
    return await postResultStream<AgentMemoryAiInsertResponse>(
      api,
      `/workflows/${workflowId}/nodes/${enc}/agent-memory/ai-insert`,
      body,
    );
  },

  clearAgentMemoryGraph: async (
    workflowId: string,
    canvasNodeId: string,
  ): Promise<AgentMemoryClearResponse> => {
    const enc = encodeURIComponent(canvasNodeId);
    const response = await api.delete<AgentMemoryClearResponse>(
      `/workflows/${workflowId}/nodes/${enc}/agent-memory/graph`,
    );
    return response.data;
  },

  create: async (data: {
    name: string;
    description?: string;
  }): Promise<Workflow> => {
    const response = await api.post<Workflow>("/workflows", data);
    return noteWorkflowRevision(response.data);
  },

  update: async (
    id: string,
    data: Partial<
      Pick<
        Workflow,
        | "name"
        | "description"
        | "nodes"
        | "edges"
        | "auth_type"
        | "auth_header_key"
        | "auth_header_value"
        | "webhook_body_mode"
        | "cache_ttl_seconds"
        | "rate_limit_requests"
        | "rate_limit_window_seconds"
        | "http_method"
        | "sse_enabled"
        | "sse_node_config"
        | "auto_recover_runs"
        | "error_workflow_id"
        | "minutes_saved_per_run"
        | "workflow_timeout_seconds"
        | "concurrency_limit"
        | "concurrency_max_queue"
        | "concurrency_max_wait_seconds"
      >
    > & {
      // Optimistic concurrency: the revision this edit is based on. The server answers 409 when
      // the stored workflow is newer. Omit to save unconditionally.
      base_updated_at?: string;
    },
    headers?: Record<string, string>,
  ): Promise<Workflow> => {
    const response = await api.put<Workflow>(
      `/workflows/${id}`,
      data,
      headers ? { headers } : undefined,
    );
    return noteWorkflowRevision(response.data);
  },

  clearResponseCache: async (id: string): Promise<void> => {
    await api.delete(`/workflows/${id}/cache`);
  },

  pauseTriggers: async (id: string): Promise<Workflow> => {
    const response = await api.post<Workflow>(`/workflows/${id}/pause-triggers`);
    return noteWorkflowRevision(response.data);
  },

  resumeTriggers: async (id: string): Promise<Workflow> => {
    const response = await api.post<Workflow>(`/workflows/${id}/resume-triggers`);
    return noteWorkflowRevision(response.data);
  },

  delete: async (id: string): Promise<void> => {
    await api.delete(`/workflows/${id}`);
  },

  scheduleForDeletion: async (id: string): Promise<WorkflowListItem> => {
    const response = await api.put<WorkflowListItem>(
      `/workflows/${id}/schedule-deletion`,
    );
    return response.data;
  },

  unscheduleForDeletion: async (id: string): Promise<WorkflowListItem> => {
    const response = await api.delete<WorkflowListItem>(
      `/workflows/${id}/schedule-deletion`,
    );
    return response.data;
  },

  getHistory: async (
    id: string,
    limit = 50,
    offset = 0,
    search?: string,
    triggerSource?: string,
    instanceId?: string,
    status?: string,
  ): Promise<HistoryListResponse<AllExecutionHistoryEntryLight>> => {
    const response = await api.get<HistoryListResponse<AllExecutionHistoryEntryLight>>(
      `/workflows/${id}/history`,
      {
        params: {
          limit,
          offset,
          search: search || undefined,
          trigger_source: triggerSource || undefined,
          instance_id: instanceId || undefined,
          status: status || undefined,
        },
      },
    );
    return response.data;
  },
  /** Newest run for a status badge. The server does not audit it as a history view. */
  getLatestRun: async (id: string): Promise<AllExecutionHistoryEntryLight | null> => {
    const response = await api.get<HistoryListResponse<AllExecutionHistoryEntryLight>>(
      `/workflows/${id}/history`,
      { params: { latest_only: true } },
    );
    return response.data.items[0] ?? null;
  },
  getWorkflowHistoryEntry: async (
    workflowId: string,
    entryId: string,
  ): Promise<ServerExecutionHistory> => {
    const response = await api.get<ServerExecutionHistory>(
      `/workflows/${workflowId}/history/${entryId}`,
    );
    return response.data;
  },
  streamWorkflowHistoryEntry: (
    workflowId: string,
    entryId: string,
    onEntry: (entry: ServerExecutionHistory) => void,
    onDone: () => void,
    onError: (error: Error) => void,
    signal?: AbortSignal,
    unlock = false,
  ): void => {
    const API_URL = import.meta.env.VITE_API_URL || "";
    const query = unlock ? "?unlock=true" : "";

    fetch(`${API_URL}/api/workflows/${workflowId}/history/${entryId}/stream${query}`, {
      method: "GET",
      credentials: "include",
      headers: { ...heymClientHeaders },
      signal,
    })
      .then(async (response) => {
        if (!response.ok) {
          const errorData = await response.json().catch(() => ({}));
          const detail =
            typeof errorData?.detail === "string" ? errorData.detail : undefined;
          throw new StreamHttpError(response.status, detail);
        }

        const reader = response.body?.getReader();
        if (!reader) {
          throw new Error("No response body");
        }

        const decoder = new TextDecoder();
        let buffer = "";
        let doneReceived = false;

        for (; ;) {
          const { done, value } = await reader.read();
          if (done) break;

          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split("\n\n");
          buffer = lines.pop() || "";

          for (const line of lines) {
            if (!line.startsWith("data: ")) continue;
            const data = JSON.parse(line.slice(6));

            if (data.type === "history_update" && data.entry) {
              onEntry(data.entry as ServerExecutionHistory);
            } else if (data.type === "done") {
              doneReceived = true;
              onDone();
              return;
            } else if (data.type === "error") {
              throw new Error(data.message || "History stream error");
            }
          }
        }

        if (!doneReceived && !signal?.aborted) {
          throw new Error("History stream disconnected");
        }
      })
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === "AbortError") {
          return;
        }
        onError(error instanceof Error ? error : new Error("History stream failed"));
      });
  },
  streamActiveExecution: (
    workflowId: string,
    executionId: string,
    onExecutionStarted: (data: {
      execution_id: string;
      inputs: Record<string, unknown>;
      server_now_ms?: number;
    }) => void,
    onNodeStart: (data: { node_id: string; started_at_ms?: number }) => void,
    onNodeComplete: (data: {
      node_id: string;
      node_label?: string;
      node_type?: string;
      status: string;
      output: Record<string, unknown>;
      execution_time_ms: number;
      error?: string;
      metadata?: Record<string, unknown>;
    }) => void,
    onComplete: (result: ExecutionResult) => void,
    onError: (error: Error) => void,
    onDisconnected: () => void,
    signal?: AbortSignal,
    onNodeRetry?: (data: {
      node_id: string;
      node_label: string;
      attempt: number;
      max_attempts: number;
      retry_result?: NodeResult;
    }) => void,
    onAgentProgress?: (data: AgentProgressEvent) => void,
    onLlmBatchProgress?: (data: LLMBatchProgressEvent) => void,
    onExecutionGone?: () => void,
    unlock = false,
  ): void => {
    const API_URL = import.meta.env.VITE_API_URL || "";
    const query = unlock ? "?unlock=true" : "";

    fetch(
      `${API_URL}/api/workflows/${workflowId}/executions/${executionId}/stream${query}`,
      {
        method: "GET",
        credentials: "include",
        headers: { ...heymClientHeaders },
        signal,
      },
    )
      .then(async (response) => {
        if (response.status === 423) {
          throw new EncryptedRunLockedError();
        }
        if (!response.ok) {
          const errorData = await response.json().catch(() => ({}));
          const detail =
            typeof errorData?.detail === "string" ? errorData.detail : undefined;
          throw new StreamHttpError(response.status, detail);
        }
        const reader = response.body?.getReader();
        if (!reader) throw new Error("No response body");

        const decoder = new TextDecoder();
        let buffer = "";
        let completionReceived = false;

        for (; ;) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const messages = buffer.split("\n\n");
          buffer = messages.pop() || "";

          for (const message of messages) {
            if (!message.startsWith("data: ")) continue;
            const data = JSON.parse(message.slice(6));
            if (data.type === "execution_started") {
              onExecutionStarted({
                execution_id: data.execution_id,
                inputs:
                  data.inputs && typeof data.inputs === "object" && !Array.isArray(data.inputs)
                    ? data.inputs
                    : {},
                server_now_ms:
                  typeof data.server_now_ms === "number" ? data.server_now_ms : undefined,
              });
            } else if (data.type === "node_start") {
              onNodeStart({
                node_id: data.node_id,
                started_at_ms:
                  typeof data.started_at_ms === "number" ? data.started_at_ms : undefined,
              });
            } else if (data.type === "node_retry" && onNodeRetry) {
              onNodeRetry(data);
            } else if (data.type === "agent_progress" && onAgentProgress) {
              onAgentProgress(data);
            } else if (data.type === "llm_batch_progress" && onLlmBatchProgress) {
              onLlmBatchProgress(data);
            } else if (data.type === "node_complete") {
              onNodeComplete(data);
            } else if (data.type === "execution_complete") {
              completionReceived = true;
              onComplete({
                workflow_id: data.workflow_id,
                status: data.status,
                outputs: data.outputs,
                execution_time_ms: data.execution_time_ms,
                node_results: data.node_results,
                execution_history_id: data.execution_history_id,
                highlight: data.highlight ?? null,
              });
              return;
            } else if (data.type === "error") {
              if (data.code === "execution_gone" && onExecutionGone) {
                // Terminal: the run left the registry without a history entry, so
                // reconnecting would spin forever.
                onExecutionGone();
                return;
              }
              throw new Error(data.message || "Live execution stream failed");
            }
          }
        }

        if (!completionReceived && !signal?.aborted) {
          throw new Error("Live execution stream disconnected");
        }
      })
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === "AbortError") {
          onDisconnected();
          return;
        }
        onError(error instanceof Error ? error : new Error("Live execution stream failed"));
      });
  },
  getAllHistory: async (
    limit = 50,
    offset = 0,
    search?: string,
    status?: string,
    triggerSource?: string,
    workflowId?: string,
    instanceId?: string,
  ): Promise<HistoryListResponse<AllExecutionHistoryEntryLight>> => {
    const response = await api.get<HistoryListResponse<AllExecutionHistoryEntryLight>>(
      "/workflows/history/all",
      {
        params: {
          limit,
          offset,
          search: search || undefined,
          status: status || undefined,
          trigger_source: triggerSource || undefined,
          instance_id: instanceId || undefined,
          workflow_id: workflowId || undefined,
        },
      },
    );
    return response.data;
  },
  getHistoryEntry: async (entryId: string): Promise<AllExecutionHistoryEntry> => {
    const response = await api.get<AllExecutionHistoryEntry>(
      `/workflows/history/all/${entryId}`,
    );
    return response.data;
  },
  /** Decrypts an encrypted run on the server. Every call is written to the audit log. */
  unlockHistoryEntry: async (entryId: string): Promise<AllExecutionHistoryEntry> => {
    const response = await api.post<AllExecutionHistoryEntry>(
      `/workflows/history/all/${entryId}/unlock`,
    );
    return response.data;
  },
  setRunHistoryEncryption: async (
    id: string,
    enabled: boolean,
  ): Promise<{ encrypt_run_history: boolean }> => {
    const response = await api.put<{ encrypt_run_history: boolean }>(
      `/workflows/${id}/run-history-encryption`,
      { enabled },
    );
    return response.data;
  },

  clearHistory: async (id: string): Promise<void> => {
    await api.delete(`/workflows/${id}/history`);
  },

  clearAllHistory: async (): Promise<void> => {
    await api.delete("/workflows/history/all");
  },

  deleteWorkflowHistoryEntry: async (workflowId: string, entryId: string): Promise<void> => {
    await api.delete(`/workflows/${workflowId}/history/${entryId}`);
  },

  /** One run of any workflow the caller owns, or one of their own chat runs. */
  deleteHistoryEntry: async (entryId: string): Promise<void> => {
    await api.delete(`/workflows/history/all/${entryId}`);
  },

  /** Who saved each version, when, and its comment; newest first and without the graphs. */
  getEditHistory: async (id: string, offset = 0): Promise<WorkflowEditHistory> => {
    const response = await api.get<WorkflowEditHistory>(`/workflows/${id}/edits`, {
      params: { offset },
    });
    return response.data;
  },

  /** An empty comment removes the one that is there. */
  saveEditComment: async (
    id: string,
    versionNumber: number,
    comment: string,
  ): Promise<WorkflowEdit> => {
    const response = await api.put<WorkflowEdit>(
      `/workflows/${id}/edits/${versionNumber}/comment`,
      { comment },
    );
    return response.data;
  },

  getVersions: async (id: string): Promise<WorkflowVersion[]> => {
    const response = await api.get<WorkflowVersion[]>(`/workflows/${id}/versions`);
    return response.data;
  },

  getVersion: async (id: string, versionId: string): Promise<WorkflowVersion> => {
    const response = await api.get<WorkflowVersion>(
      `/workflows/${id}/versions/${versionId}`,
    );
    return response.data;
  },

  getVersionDiff: async (
    id: string,
    versionId: string,
    compareTo?: string,
  ): Promise<WorkflowVersionDiff> => {
    const params = compareTo ? { compare_to: compareTo } : {};
    const response = await api.get<WorkflowVersionDiff>(
      `/workflows/${id}/versions/${versionId}/diff`,
      { params },
    );
    return response.data;
  },

  revertToVersion: async (id: string, versionId: string): Promise<Workflow> => {
    const response = await api.post<Workflow>(
      `/workflows/${id}/versions/${versionId}/revert`,
      { confirm: true },
    );
    return response.data;
  },

  clearVersions: async (id: string): Promise<void> => {
    await api.delete(`/workflows/${id}/versions`);
  },

  execute: async (
    id: string,
    body: unknown,
    options?: WorkflowExecuteOptions,
  ): Promise<ExecutionResult> => {
    const request = buildWorkflowExecuteRequest(body, options);
    const response = await api.post<ExecutionResult>(
      `/workflows/${id}/execute${request.query}`,
      request.payload,
      options?.simpleResponse === false
        ? { headers: { "x-simple-response": "false" } }
        : undefined,
    );
    return response.data;
  },

  executeStream: (
    id: string,
    body: unknown,
    onExecutionStarted: (data: { execution_id: string; server_now_ms?: number }) => void,
    onNodeStart: (data: { node_id: string; started_at_ms?: number }) => void,
    onNodeComplete: (data: {
      node_id: string;
      node_label?: string;
      node_type?: string;
      status: string;
      output: Record<string, unknown>;
      execution_time_ms: number;
      error?: string;
      metadata?: Record<string, unknown>;
    }) => void,
    onComplete: (result: ExecutionResult) => void,
    onError: (error: Error) => void,
    testRun?: boolean,
    signal?: AbortSignal,
    onFinalOutput?: (data: {
      node_id: string;
      node_label: string;
      node_type?: string;
      output: Record<string, unknown>;
      execution_time_ms: number;
    }) => void,
    onNodeRetry?: (data: {
      node_id: string;
      node_label: string;
      attempt: number;
      max_attempts: number;
      retry_result?: NodeResult;
    }) => void,
    onAgentProgress?: (data: AgentProgressEvent) => void,
    onLlmBatchProgress?: (data: LLMBatchProgressEvent) => void,
    options?: Omit<WorkflowExecuteOptions, "testRun"> & { runUntilNodeId?: string },
  ): void => {
    const API_URL = import.meta.env.VITE_API_URL || "";
    const request = buildWorkflowExecuteRequest(body, {
      bodyMode: options?.bodyMode,
      testRun: testRun ?? false,
      triggerSource: options?.triggerSource,
      runUntilNodeId: options?.runUntilNodeId,
      pinnedOutputs: options?.pinnedOutputs,
    });

    fetch(`${API_URL}/api/workflows/${id}/execute/stream${request.query}`, {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "x-simple-response": "false",
        ...heymClientHeaders,
        ...request.headers,
      },
      body: JSON.stringify(request.payload),
      signal,
    })
      .then(async (response) => {
        if (!response.ok) {
          throw new Error(`HTTP error! status: ${response.status}`);
        }

        const reader = response.body?.getReader();
        if (!reader) {
          throw new Error("No response body");
        }

        const decoder = new TextDecoder();
        let buffer = "";
        let completionReceived = false;

        for (; ;) {
          const { done, value } = await reader.read();
          if (done) break;

          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split("\n\n");
          buffer = lines.pop() || "";

          for (const line of lines) {
            if (line.startsWith("data: ")) {
              const data = JSON.parse(line.slice(6));

              if (data.type === "queued") {
                options?.onQueued?.({
                  execution_id: data.execution_id,
                  position: data.position,
                  size: data.size,
                  running: data.running,
                  limit: data.limit ?? null,
                });
              } else if (data.type === "execution_started") {
                onExecutionStarted({
                  execution_id: data.execution_id,
                  server_now_ms:
                    typeof data.server_now_ms === "number" ? data.server_now_ms : undefined,
                });
              } else if (data.type === "node_start") {
                onNodeStart({
                  node_id: data.node_id,
                  started_at_ms:
                    typeof data.started_at_ms === "number" ? data.started_at_ms : undefined,
                });
              } else if (data.type === "node_retry" && onNodeRetry) {
                onNodeRetry(data);
              } else if (data.type === "agent_progress" && onAgentProgress) {
                onAgentProgress(data);
              } else if (data.type === "llm_batch_progress" && onLlmBatchProgress) {
                onLlmBatchProgress(data);
              } else if (data.type === "node_complete") {
                onNodeComplete(data);
              } else if (data.type === "final_output" && onFinalOutput) {
                onFinalOutput(data);
              } else if (data.type === "file_upload_required") {
                completionReceived = true;
                onComplete({
                  workflow_id: data.workflow_id ?? "",
                  status: "awaiting_file_upload",
                  outputs: {
                    file_upload_required: true,
                    curl: data.curl,
                    upload_url: data.upload_url,
                    expires_at: data.expires_at,
                    max_size_mb: data.max_size_mb,
                    allowed_types: data.allowed_types,
                    slot_id: data.slot_id,
                    instructions: data.instructions,
                  },
                  execution_time_ms: 0,
                  node_results: [],
                  execution_history_id: null,
                });
              } else if (data.type === "execution_complete") {
                completionReceived = true;
                onComplete({
                  workflow_id: data.workflow_id,
                  status: data.status,
                  outputs: data.outputs,
                  execution_time_ms: data.execution_time_ms,
                  node_results: data.node_results,
                  execution_history_id: data.execution_history_id,
                  highlight: data.highlight ?? null,
                });
              }
            }
          }
        }

        // Stream closed from server side without execution_complete
        // (e.g. cancelled by an external request from another tab/session).
        if (!completionReceived) {
          onError(new Error("Execution cancelled"));
        }
      })
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === "AbortError") {
          onError(new Error("Execution cancelled"));
          return;
        }
        onError(error instanceof Error ? error : new Error("Workflow execution failed"));
      });
  },
  cancelExecution: async (workflowId: string, executionId: string): Promise<void> => {
    await api.post(`/workflows/${workflowId}/executions/${executionId}/cancel`);
  },
  getFileUploadSlot: async (slotId: string): Promise<FileUploadSlotStatus> => {
    const response = await api.get<FileUploadSlotStatus>(`/file-intake/slots/${slotId}`);
    return response.data;
  },
  getActiveExecutions: async (): Promise<ActiveExecutionItem[]> => {
    const response = await api.get<ActiveExecutionItem[]>(
      "/workflows/executions/active",
    );
    return response.data;
  },
  listShares: async (id: string): Promise<WorkflowShare[]> => {
    const response = await api.get<WorkflowShare[]>(`/workflows/${id}/shares`);
    return response.data;
  },
  addShare: async (
    id: string,
    email: string,
    permission: WorkflowSharePermission = "read",
  ): Promise<WorkflowShare> => {
    const response = await api.post<WorkflowShare>(`/workflows/${id}/shares`, {
      email,
      permission,
    });
    return response.data;
  },
  removeShare: async (id: string, userId: string, stopAlerts = true): Promise<void> => {
    await api.delete(`/workflows/${id}/shares/${userId}`, {
      params: { stop_alerts: stopAlerts },
    });
  },
  listTeamShares: async (id: string): Promise<WorkflowTeamShare[]> => {
    const response = await api.get<WorkflowTeamShare[]>(
      `/workflows/${id}/team-shares`,
    );
    return response.data;
  },
  addTeamShare: async (
    id: string,
    teamId: string,
    permission: WorkflowSharePermission = "read",
  ): Promise<WorkflowTeamShare> => {
    const response = await api.post<WorkflowTeamShare>(
      `/workflows/${id}/team-shares`,
      { team_id: teamId, permission },
    );
    return response.data;
  },
  removeTeamShare: async (id: string, teamId: string, stopAlerts = true): Promise<void> => {
    await api.delete(`/workflows/${id}/team-shares/${teamId}`, {
      params: { stop_alerts: stopAlerts },
    });
  },

  getInputFields: async (
    id: string,
  ): Promise<{ name: string; inputFields: InputField[] }> => {
    const workflow = await workflowApi.get(id);
    const inputFields: InputField[] = [];

    const targetNodeIds = new Set(workflow.edges.map((e) => e.target));
    const startNodes = workflow.nodes.filter(
      (node) =>
        !targetNodeIds.has(node.id) &&
        node.type === "textInput" &&
        node.data.active !== false,
    );

    for (const node of startNodes) {
      const nodeFields = node.data.inputFields || [];
      for (const field of nodeFields) {
        inputFields.push({
          key: field.key,
          defaultValue: field.defaultValue,
        });
      }
    }

    return { name: workflow.name, inputFields };
  },

  executionTokens: {
    list: async (workflowId: string): Promise<ExecutionTokenListItem[]> => {
      const response = await api.get<ExecutionTokenListItem[]>(
        `/workflows/${workflowId}/execution-tokens`,
      );
      return response.data;
    },
    create: async (workflowId: string, ttlSeconds: number): Promise<ExecutionToken> => {
      const response = await api.post<ExecutionToken>(
        `/workflows/${workflowId}/execution-tokens`,
        { ttl_seconds: ttlSeconds },
      );
      return response.data;
    },
    revoke: async (workflowId: string, tokenId: string): Promise<void> => {
      await api.delete(`/workflows/${workflowId}/execution-tokens/${tokenId}`);
    },
  },
};

export const folderApi = {
  list: async (): Promise<Folder[]> => {
    const response = await api.get<Folder[]>("/folders");
    return response.data;
  },

  getTree: async (): Promise<FolderTree[]> => {
    const response = await api.get<FolderTree[]>("/folders/tree");
    return response.data;
  },

  get: async (id: string): Promise<FolderWithContents> => {
    const response = await api.get<FolderWithContents>(`/folders/${id}`);
    return response.data;
  },

  create: async (data: {
    name: string;
    description?: string | null;
    parent_id?: string | null;
  }): Promise<Folder> => {
    const response = await api.post<Folder>("/folders", data);
    return response.data;
  },

  update: async (
    id: string,
    data: {
      name?: string;
      description?: string | null;
      parent_id?: string | null;
      icon?: string | null;
    },
  ): Promise<Folder> => {
    const response = await api.put<Folder>(`/folders/${id}`, data);
    return response.data;
  },

  delete: async (id: string): Promise<void> => {
    await api.delete(`/folders/${id}`);
  },

  moveWorkflowToFolder: async (
    folderId: string,
    workflowId: string,
  ): Promise<WorkflowListItem> => {
    const response = await api.put<WorkflowListItem>(
      `/folders/${folderId}/workflows/${workflowId}`,
    );
    return response.data;
  },

  removeWorkflowFromFolder: async (
    workflowId: string,
  ): Promise<WorkflowListItem> => {
    const response = await api.delete<WorkflowListItem>(
      `/folders/workflows/${workflowId}/folder`,
    );
    return response.data;
  },

  exportZip: async (id: string): Promise<Blob> => {
    const response = await api.get(`/folders/${id}/export`, { responseType: "blob" });
    return response.data as Blob;
  },
};

export const teamsApi = {
  list: async (): Promise<Team[]> => {
    const response = await api.get<Team[]>("/teams");
    return response.data;
  },

  get: async (id: string): Promise<TeamDetail> => {
    const response = await api.get<TeamDetail>(`/teams/${id}`);
    return response.data;
  },

  getSharedEntities: async (id: string): Promise<TeamSharedEntities> => {
    const response = await api.get<TeamSharedEntities>(
      `/teams/${id}/shared-entities`,
    );
    return response.data;
  },

  create: async (data: CreateTeamRequest): Promise<TeamDetail> => {
    const response = await api.post<TeamDetail>("/teams", data);
    return response.data;
  },

  update: async (
    id: string,
    data: UpdateTeamRequest,
  ): Promise<Team> => {
    const response = await api.patch<Team>(`/teams/${id}`, data);
    return response.data;
  },

  delete: async (id: string): Promise<void> => {
    await api.delete(`/teams/${id}`);
  },

  addMember: async (
    id: string,
    data: AddTeamMemberRequest,
  ): Promise<TeamDetail> => {
    const response = await api.post<TeamDetail>(`/teams/${id}/members`, data);
    return response.data;
  },

  removeMember: async (id: string, userId: string): Promise<void> => {
    await api.delete(`/teams/${id}/members/${userId}`);
  },
};

export interface OpenCodeModelOption {
  id: string;
  name: string;
}

export const opencodeApi = {
  listModels: async (
    baseUrl?: string,
  ): Promise<{ models: OpenCodeModelOption[]; source: string }> => {
    const params = baseUrl ? { base_url: baseUrl } : undefined;
    const response = await api.get<{ models: OpenCodeModelOption[]; source: string }>(
      "/opencode-go/models",
      { params },
    );
    return response.data;
  },
};

export const credentialsApi = {
  vault: {
    list: async (credentialId: string): Promise<BrowserVaultEntry[]> => {
      const response = await api.get<BrowserVaultEntry[]>(`/credentials/${credentialId}/vault`);
      return response.data;
    },

    create: async (credentialId: string, data: BrowserVaultEntryInput): Promise<BrowserVaultEntry> => {
      const response = await api.post<BrowserVaultEntry>(`/credentials/${credentialId}/vault`, data);
      return response.data;
    },

    update: async (credentialId: string, entryId: string, data: BrowserVaultEntryInput): Promise<BrowserVaultEntry> => {
      const response = await api.put<BrowserVaultEntry>(`/credentials/${credentialId}/vault/${entryId}`, data);
      return response.data;
    },

    delete: async (credentialId: string, entryId: string): Promise<void> => {
      await api.delete(`/credentials/${credentialId}/vault/${entryId}`);
    },
  },

  list: async (): Promise<CredentialListItem[]> => {
    const response = await api.get<CredentialListItem[]>("/credentials");
    return response.data;
  },

  listByType: async (type: CredentialType): Promise<CredentialListItem[]> => {
    const response = await api.get<CredentialListItem[]>(
      `/credentials/by-type/${type}`,
    );
    return response.data;
  },

  listLLM: async (): Promise<CredentialListItem[]> => {
    const response = await api.get<CredentialListItem[]>("/credentials/llm");
    return response.data;
  },

  listDecision: async (): Promise<CredentialListItem[]> => {
    const response = await api.get<CredentialListItem[]>("/credentials/decision");
    return response.data;
  },

  /** A router's stored config, which is not carried by the credential detail response. */
  getModelRouterConfig: async (id: string): Promise<ModelRouterConfigResponse> => {
    const response = await api.get<ModelRouterConfigResponse>(
      `/credentials/${id}/model-router`,
    );
    return response.data;
  },

  getAvailable: async (): Promise<CredentialForIntellisense[]> => {
    const response = await api.get<CredentialForIntellisense[]>(
      "/credentials/available",
    );
    return response.data;
  },

  get: async (id: string): Promise<Credential> => {
    const response = await api.get<Credential>(`/credentials/${id}`);
    return response.data;
  },

  create: async (data: CreateCredentialRequest): Promise<Credential> => {
    const response = await api.post<Credential>("/credentials", data);
    return response.data;
  },

  testConnection: async (
    data: CredentialTestRequest,
  ): Promise<CredentialTestResponse> => {
    const response = await api.post<CredentialTestResponse>(
      "/credentials/test",
      data,
    );
    return response.data;
  },

  update: async (
    id: string,
    data: UpdateCredentialRequest,
  ): Promise<Credential> => {
    const response = await api.put<Credential>(`/credentials/${id}`, data);
    return response.data;
  },

  delete: async (id: string): Promise<void> => {
    await api.delete(`/credentials/${id}`);
  },

  getModels: async (id: string): Promise<LLMModel[]> => {
    const response = await api.get<LLMModel[]>(`/credentials/${id}/models`);
    return response.data;
  },

  getCodexUsage: async (id: string): Promise<CodexUsage> => {
    const response = await api.get<CodexUsage>(`/credentials/${id}/codex-usage`);
    return response.data;
  },

  getOpenCodeUsage: async (id: string): Promise<OpenCodeUsage> => {
    const response = await api.get<OpenCodeUsage>(`/credentials/${id}/opencode-usage`);
    return response.data;
  },

  listSupabaseTables: async (
    id: string,
    schema?: string,
  ): Promise<SupabaseTablesResponse> => {
    const response = await api.get<SupabaseTablesResponse>(
      `/credentials/${id}/supabase/tables`,
      { params: schema ? { schema } : undefined },
    );
    return response.data;
  },

  listSupabaseColumns: async (
    id: string,
    table: string,
    schema?: string,
  ): Promise<SupabaseColumnsResponse> => {
    const response = await api.get<SupabaseColumnsResponse>(
      `/credentials/${id}/supabase/columns`,
      { params: { table, ...(schema ? { schema } : {}) } },
    );
    return response.data;
  },

  listClickhouseColumns: async (
    id: string,
    table: string,
  ): Promise<ClickHouseColumnsResponse> => {
    const response = await api.get<ClickHouseColumnsResponse>(
      `/credentials/${id}/clickhouse/columns`,
      { params: { table } },
    );
    return response.data;
  },

  listNotionDataSources: async (
    id: string,
    query?: string,
    startCursor?: string,
    pageSize = 50,
  ): Promise<NotionDataSourcesResponse> => {
    const response = await api.get<NotionDataSourcesResponse>(
      `/credentials/${id}/notion/data-sources`,
      {
        params: {
          ...(query ? { query } : {}),
          ...(startCursor ? { start_cursor: startCursor } : {}),
          page_size: pageSize,
        },
      },
    );
    return response.data;
  },

  listNotionPages: async (
    id: string,
    query?: string,
    startCursor?: string,
    pageSize = 50,
  ): Promise<NotionPagesResponse> => {
    const response = await api.get<NotionPagesResponse>(
      `/credentials/${id}/notion/pages`,
      {
        params: {
          ...(query ? { query } : {}),
          ...(startCursor ? { start_cursor: startCursor } : {}),
          page_size: pageSize,
        },
      },
    );
    return response.data;
  },

  listShares: async (id: string): Promise<CredentialShare[]> => {
    const response = await api.get<CredentialShare[]>(
      `/credentials/${id}/shares`,
    );
    return response.data;
  },

  addShare: async (id: string, email: string): Promise<CredentialShare> => {
    const response = await api.post<CredentialShare>(
      `/credentials/${id}/shares`,
      { email },
    );
    return response.data;
  },

  removeShare: async (id: string, userId: string): Promise<void> => {
    await api.delete(`/credentials/${id}/shares/${userId}`);
  },
  listTeamShares: async (id: string): Promise<TeamShare[]> => {
    const response = await api.get<TeamShare[]>(
      `/credentials/${id}/team-shares`,
    );
    return response.data;
  },
  addTeamShare: async (id: string, teamId: string): Promise<TeamShare> => {
    const response = await api.post<TeamShare>(
      `/credentials/${id}/team-shares`,
      { team_id: teamId },
    );
    return response.data;
  },
  removeTeamShare: async (id: string, teamId: string): Promise<void> => {
    await api.delete(`/credentials/${id}/team-shares/${teamId}`);
  },

  googleSheetsOAuthAuthorize: async (credentialId: string): Promise<{ auth_url: string }> => {
    const response = await api.post<{ auth_url: string }>(
      "/credentials/google-sheets/oauth/authorize",
      { credential_id: credentialId },
    );
    return response.data;
  },

  googleMeetOAuthAuthorize: async (credentialId: string): Promise<{ auth_url: string }> => {
    const response = await api.post<{ auth_url: string }>(
      "/credentials/google-meet/oauth/authorize", { credential_id: credentialId },
    );
    return response.data;
  },

  gmailOAuthAuthorize: async (credentialId: string): Promise<{ auth_url: string }> => {
    const response = await api.post<{ auth_url: string }>(
      "/credentials/gmail/oauth/authorize", { credential_id: credentialId },
    );
    return response.data;
  },

  outlookOAuthAuthorize: async (credentialId: string): Promise<{ auth_url: string }> => {
    const response = await api.post<{ auth_url: string }>(
      "/credentials/outlook/oauth/authorize", { credential_id: credentialId },
    );
    return response.data;
  },

  outlookCalendarOAuthAuthorize: async (credentialId: string): Promise<{ auth_url: string }> => {
    const response = await api.post<{ auth_url: string }>(
      "/credentials/outlook-calendar/oauth/authorize", { credential_id: credentialId },
    );
    return response.data;
  },

  googleDriveOAuthAuthorize: async (credentialId: string): Promise<{ auth_url: string }> => {
    const response = await api.post<{ auth_url: string }>(
      "/credentials/google-drive/oauth/authorize",
      { credential_id: credentialId },
    );
    return response.data;
  },

  bigQueryOAuthAuthorize: async (credentialId: string): Promise<{ auth_url: string }> => {
    const response = await api.post<{ auth_url: string }>(
      "/credentials/bigquery/oauth/authorize",
      { credential_id: credentialId },
    );
    return response.data;
  },

  notionOAuthAuthorize: async (credentialId: string): Promise<{ auth_url: string }> => {
    const response = await api.post<{ auth_url: string }>(
      "/credentials/notion/oauth/authorize",
      { credential_id: credentialId },
    );
    return response.data;
  },

  linearOAuthAuthorize: async (credentialId: string): Promise<{ auth_url: string }> => {
    const response = await api.post<{ auth_url: string }>(
      "/credentials/linear/oauth/authorize",
      { credential_id: credentialId },
    );
    return response.data;
  },

  codexOAuthStart: async (): Promise<{ authorize_url: string; state: string }> => {
    const response = await api.post<{ authorize_url: string; state: string }>(
      "/credentials/codex/oauth/start",
      {},
    );
    return response.data;
  },

  codexOAuthComplete: async (
    state: string,
    redirectUrl: string,
  ): Promise<{ config: Record<string, unknown>; account_id: string }> => {
    const response = await api.post<{ config: Record<string, unknown>; account_id: string }>(
      "/credentials/codex/oauth/complete",
      { state, redirect_url: redirectUrl },
    );
    return response.data;
  },

  codexDeviceStart: async (): Promise<CodexDeviceSignInStart> => {
    const response = await api.post<CodexDeviceSignInStart>(
      "/credentials/codex/oauth/device/start",
      {},
    );
    return response.data;
  },

  codexDevicePoll: async (state: string): Promise<CodexDeviceSignInPoll> => {
    const response = await api.post<CodexDeviceSignInPoll>(
      "/credentials/codex/oauth/device/poll",
      { state },
    );
    return response.data;
  },
};

export interface VoiceInfo {
  voice_id: string;
  name: string;
}

export interface SttResult {
  text: string;
  language_code: string;
}

export const voiceApi = {
  // Same-origin GET URL for an <audio> element to stream TTS progressively.
  // Auth is carried by the access-token cookie sent with the media request.
  streamUrl: (text: string, opts?: { voiceId?: string; credentialId?: string }): string => {
    const params = new URLSearchParams({ text });
    if (opts?.voiceId) params.set("voice_id", opts.voiceId);
    if (opts?.credentialId) params.set("credential_id", opts.credentialId);
    return `${API_URL}/api/voice/tts/stream?${params.toString()}`;
  },
  listVoices: async (credentialId?: string): Promise<VoiceInfo[]> => {
    const response = await api.get<VoiceInfo[]>("/voice/voices", {
      params: credentialId ? { credential_id: credentialId } : undefined,
    });
    return response.data;
  },
  tts: async (
    text: string,
    opts?: { voiceId?: string; credentialId?: string },
  ): Promise<Blob> => {
    const response = await api.post(
      "/voice/tts",
      { text, voice_id: opts?.voiceId, credential_id: opts?.credentialId },
      { responseType: "blob" },
    );
    return response.data as Blob;
  },
  stt: async (blob: Blob): Promise<SttResult> => {
    const formData = new FormData();
    formData.append("file", blob, blob.type === "audio/wav" ? "audio.wav" : "audio.webm");
    const response = await api.post<SttResult>("/voice/stt", formData, {
      headers: { "Content-Type": "multipart/form-data" },
    });
    return response.data;
  },
};

export interface ObservabilityStatus {
  enabled: boolean;
  endpoint: string;
  service_name: string;
  sampler_ratio: number;
  capture_node_io: boolean;
  instrumented: string[];
  spans: string[];
}

export const observabilityApi = {
  getStatus: async (): Promise<ObservabilityStatus> => {
    const response = await api.get<ObservabilityStatus>("/config/observability");
    return response.data;
  },
};

export const gristApi = {
  getColumns: async (
    docId: string,
    tableId: string,
    credentialId: string,
  ): Promise<{ id: string; name: string; type: string }[]> => {
    const response = await api.get<{ columns: { id: string; name: string; type: string }[] }>(
      "/workflows/grist/columns",
      {
        params: {
          doc_id: docId,
          table_id: tableId,
          credential_id: credentialId,
        },
      },
    );
    return response.data.columns;
  },
};

export const dashboardApi = {
  list: async (): Promise<DashboardSummary[]> => {
    const response = await api.get<DashboardSummary[]>("/dashboards");
    return response.data;
  },

  create: async (name: string): Promise<DashboardSummary> => {
    const response = await api.post<DashboardSummary>("/dashboards", { name });
    return response.data;
  },

  get: async (dashboardId: string): Promise<DashboardData> => {
    const response = await api.get<DashboardData>(`/dashboards/${dashboardId}`);
    return response.data;
  },

  rename: async (dashboardId: string, name: string): Promise<DashboardSummary> => {
    const response = await api.patch<DashboardSummary>(`/dashboards/${dashboardId}`, { name });
    return response.data;
  },

  setRecordFormat: async (
    dashboardId: string,
    recordFormat: RecordFormat,
  ): Promise<DashboardSummary> => {
    const response = await api.patch<DashboardSummary>(`/dashboards/${dashboardId}`, {
      record_format: recordFormat,
    });
    return response.data;
  },

  remove: async (dashboardId: string): Promise<void> => {
    await api.delete(`/dashboards/${dashboardId}`);
  },

  createWidget: async (
    dashboardId: string,
    body: WidgetCreateRequest,
  ): Promise<DashboardWidget> => {
    const response = await api.post<DashboardWidget>(`/dashboards/${dashboardId}/widgets`, body);
    return response.data;
  },

  cloneWidget: async (id: string): Promise<DashboardWidget> => {
    const response = await api.post<DashboardWidget>(`/dashboards/widgets/${id}/clone`);
    return response.data;
  },

  updateWidget: async (id: string, body: WidgetUpdateRequest): Promise<DashboardWidget> => {
    const response = await api.patch<DashboardWidget>(`/dashboards/widgets/${id}`, body);
    return response.data;
  },

  deleteWidget: async (id: string): Promise<void> => {
    await api.delete(`/dashboards/widgets/${id}`);
  },

  /** `record` is the detail page's ?record= value; the server checks it. */
  getWidgetData: async (
    id: string,
    force = false,
    record: string | null = null,
  ): Promise<WidgetDataResponse> => {
    const response = await api.get<WidgetDataResponse>(`/dashboards/widgets/${id}/data`, {
      params: record === null ? { force } : { force, record },
    });
    return response.data;
  },

  runHtmlWidgetAction: async (
    id: string,
    nodeId: string,
    event: WidgetActionEvent,
    record: string | null,
  ): Promise<WidgetDataResponse> => {
    const response = await api.post<WidgetDataResponse>(`/dashboards/widgets/${id}/action`, {
      node_id: nodeId, record, ...event,
    });
    return response.data;
  },

  /**
   * A single-use upload link for one drop on a file-run widget. `inputs` are the values of
   * the workflow's text input fields; the link carries them to the run.
   */
  createFileRunSlot: async (
    id: string,
    inputs: Record<string, string> = {},
  ): Promise<FileRunSlot> => {
    const response = await api.post<FileRunSlot>(`/dashboards/widgets/${id}/file-slot`, {
      inputs,
    });
    return response.data;
  },

  /** Runs a run widget's workflow with its start fields, as the dashboard owner. */
  runWidget: async (id: string, inputs: Record<string, string>): Promise<WidgetRunResult> => {
    const response = await api.post<WidgetRunResult>(`/dashboards/widgets/${id}/run`, { inputs });
    return response.data;
  },

  /** Ticks a text widget's checkbox; on a detail page, `record` saves it for that record only. */
  toggleMarkdownTask: async (
    id: string,
    lineIndex: number,
    record: string | null = null,
  ): Promise<WidgetDataResponse> => {
    const response = await api.patch<WidgetDataResponse>(
      `/dashboards/widgets/${id}/markdown-task-toggle`,
      { line_index: lineIndex, ...(record !== null ? { record } : {}) },
    );
    return response.data;
  },

  /** Renames or removes a checklist item; on a detail page, `record` saves it for that record. */
  updateMarkdownTask: async (
    id: string,
    lineIndex: number,
    text: string,
    record: string | null = null,
  ): Promise<WidgetDataResponse> => {
    const response = await api.patch<WidgetDataResponse>(
      `/dashboards/widgets/${id}/markdown-task-update`,
      { line_index: lineIndex, text, ...(record !== null ? { record } : {}) },
    );
    return response.data;
  },

  aiGenerateWidget: async (
    dashboardId: string,
    prompt: string,
    credentialId: string,
    model: string,
  ): Promise<DashboardWidget> => {
    return await postResultStream<DashboardWidget>(
      api,
      `/dashboards/${dashboardId}/widgets/ai-generate`,
      { prompt, credential_id: credentialId, model },
    );
  },

  aiRefineWidget: async (
    id: string,
    prompt: string,
    credentialId: string,
    model: string,
  ): Promise<DashboardWidget> => {
    return await postResultStream<DashboardWidget>(
      api,
      `/dashboards/widgets/${id}/ai-refine`,
      { prompt, credential_id: credentialId, model },
    );
  },

  /** Undo an AI change: Heym restores the snapshot it stored before it, if nothing changed since. */
  revertWidget: async (id: string, versionNumber: number): Promise<DashboardWidget> => {
    const response = await api.post<DashboardWidget>(`/dashboards/widgets/${id}/revert`, {
      version_number: versionNumber,
    });
    return response.data;
  },

  listShares: async (dashboardId: string): Promise<DashboardShare[]> => {
    const response = await api.get<DashboardShare[]>(`/dashboards/${dashboardId}/shares`);
    return response.data;
  },

  addShare: async (
    dashboardId: string,
    email: string,
    permission: DashboardSharePermission,
  ): Promise<DashboardShare> => {
    const response = await api.post<DashboardShare>(`/dashboards/${dashboardId}/shares`, {
      email,
      permission,
    });
    return response.data;
  },

  removeShare: async (dashboardId: string, userId: string): Promise<void> => {
    await api.delete(`/dashboards/${dashboardId}/shares/${userId}`);
  },

  listTeamShares: async (dashboardId: string): Promise<DashboardTeamShare[]> => {
    const response = await api.get<DashboardTeamShare[]>(
      `/dashboards/${dashboardId}/team-shares`,
    );
    return response.data;
  },

  addTeamShare: async (
    dashboardId: string,
    teamId: string,
    permission: DashboardSharePermission,
  ): Promise<DashboardTeamShare> => {
    const response = await api.post<DashboardTeamShare>(
      `/dashboards/${dashboardId}/team-shares`,
      { team_id: teamId, permission },
    );
    return response.data;
  },

  removeTeamShare: async (dashboardId: string, teamId: string): Promise<void> => {
    await api.delete(`/dashboards/${dashboardId}/team-shares/${teamId}`);
  },
};

export const boardApi = {
  list: async (target?: { column_id?: string; card_id?: string }): Promise<BoardSummary[]> => {
    const response = await api.get<BoardSummary[]>("/boards", { params: target });
    return response.data;
  },
  create: async (payload: BoardCreatePayload): Promise<BoardSummary> => {
    const response = await api.post<BoardSummary>("/boards", payload);
    return response.data;
  },
  getState: async (boardId: string): Promise<BoardState> => {
    const response = await api.get<BoardState>(`/boards/${boardId}`);
    return response.data;
  },
  update: async (boardId: string, payload: BoardUpdatePayload): Promise<BoardSummary> => {
    const response = await api.patch<BoardSummary>(`/boards/${boardId}`, payload);
    return response.data;
  },
  remove: async (boardId: string): Promise<void> => {
    await api.delete(`/boards/${boardId}`);
  },
  createColumn: async (
    boardId: string,
    payload: { name: string; position?: number; color?: string | null },
  ): Promise<BoardColumn> => {
    const response = await api.post<BoardColumn>(`/boards/${boardId}/columns`, payload);
    return response.data;
  },
  updateColumn: async (
    boardId: string,
    columnId: string,
    payload: ColumnUpdatePayload,
  ): Promise<BoardColumn> => {
    const response = await api.patch<BoardColumn>(
      `/boards/${boardId}/columns/${columnId}`,
      payload,
    );
    return response.data;
  },
  /** Delete a column; a column with cards needs `moveCardsTo`, another column of the board. */
  deleteColumn: async (boardId: string, columnId: string, moveCardsTo?: string): Promise<void> => {
    await api.delete(`/boards/${boardId}/columns/${columnId}`, {
      params: moveCardsTo ? { move_cards_to_column_id: moveCardsTo } : undefined,
    });
  },
  /** Everyone who can open the board, for assigning cards. */
  members: async (boardId: string): Promise<BoardMember[]> => {
    const response = await api.get<BoardMember[]>(`/boards/${boardId}/members`);
    return response.data;
  },
  /** A fingerprint of the board's state; reload the board only when it changes. */
  revision: async (boardId: string): Promise<string> => {
    const response = await api.get<{ revision: string }>(`/boards/${boardId}/revision`);
    return response.data.revision;
  },
  emptyColumn: async (boardId: string, columnId: string): Promise<void> => {
    await api.delete(`/boards/${boardId}/columns/${columnId}/cards`);
  },
  createCard: async (boardId: string, payload: CardCreatePayload): Promise<BoardCard> => {
    const response = await api.post<BoardCard>(`/boards/${boardId}/cards`, payload);
    return response.data;
  },
  getCard: async (boardId: string, cardId: string): Promise<CardDetail> => {
    const response = await api.get<CardDetail>(`/boards/${boardId}/cards/${cardId}`);
    return response.data;
  },
  updateCard: async (
    boardId: string,
    cardId: string,
    payload: CardUpdatePayload,
  ): Promise<BoardCard> => {
    const response = await api.patch<BoardCard>(`/boards/${boardId}/cards/${cardId}`, payload);
    return response.data;
  },
  deleteCard: async (boardId: string, cardId: string): Promise<void> => {
    await api.delete(`/boards/${boardId}/cards/${cardId}`);
  },
  moveCard: async (
    boardId: string,
    cardId: string,
    payload: { to_column_id: string; position?: number },
  ): Promise<BoardCard> => {
    const response = await api.post<BoardCard>(
      `/boards/${boardId}/cards/${cardId}/move`,
      payload,
    );
    return response.data;
  },
  runCard: async (
    boardId: string,
    cardId: string,
    skipAutoAdvance: boolean = false,
  ): Promise<BoardCard> => {
    const query = skipAutoAdvance ? "?skip_auto_advance=true" : "";
    const response = await api.post<BoardCard>(
      `/boards/${boardId}/cards/${cardId}/run${query}`,
      {},
    );
    return response.data;
  },
  addComment: async (
    boardId: string,
    cardId: string,
    content: string,
  ): Promise<CardActivity> => {
    const response = await api.post<CardActivity>(
      `/boards/${boardId}/cards/${cardId}/comments`,
      { content },
    );
    return response.data;
  },
  removeActivity: async (
    boardId: string,
    cardId: string,
    activityId: string,
  ): Promise<void> => {
    await api.delete(`/boards/${boardId}/cards/${cardId}/activities/${activityId}`);
  },
  addAttachment: async (
    boardId: string,
    cardId: string,
    file: File,
  ): Promise<CardAttachment> => {
    const form = new FormData();
    form.append("file", file);
    const response = await api.post<CardAttachment>(
      `/boards/${boardId}/cards/${cardId}/attachments`,
      form,
      { headers: { "Content-Type": "multipart/form-data" } },
    );
    return response.data;
  },
  removeAttachment: async (
    boardId: string,
    cardId: string,
    fileId: string,
  ): Promise<void> => {
    await api.delete(`/boards/${boardId}/cards/${cardId}/attachments/${fileId}`);
  },
  listShares: async (boardId: string): Promise<BoardShare[]> => {
    const response = await api.get<BoardShare[]>(`/boards/${boardId}/shares`);
    return response.data;
  },
  addShare: async (
    boardId: string,
    email: string,
    permission: "read" | "write",
  ): Promise<BoardShare> => {
    const response = await api.post<BoardShare>(`/boards/${boardId}/shares`, {
      email,
      permission,
    });
    return response.data;
  },
  removeShare: async (boardId: string, userId: string): Promise<void> => {
    await api.delete(`/boards/${boardId}/shares/${userId}`);
  },
  listTeamShares: async (boardId: string): Promise<BoardTeamShare[]> => {
    const response = await api.get<BoardTeamShare[]>(`/boards/${boardId}/team-shares`);
    return response.data;
  },
  addTeamShare: async (
    boardId: string,
    teamId: string,
    permission: "read" | "write",
  ): Promise<BoardTeamShare> => {
    const response = await api.post<BoardTeamShare>(`/boards/${boardId}/team-shares`, {
      team_id: teamId,
      permission,
    });
    return response.data;
  },
  removeTeamShare: async (boardId: string, teamId: string): Promise<void> => {
    await api.delete(`/boards/${boardId}/team-shares/${teamId}`);
  },
};

export const globalVariablesApi = {
  list: async (): Promise<GlobalVariableListItem[]> => {
    const response = await api.get<GlobalVariableListItem[]>(
      "/global-variables",
    );
    return response.data;
  },

  get: async (id: string): Promise<GlobalVariable> => {
    const response = await api.get<GlobalVariable>(
      `/global-variables/${id}`,
    );
    return response.data;
  },

  create: async (
    data: CreateGlobalVariableRequest,
  ): Promise<GlobalVariable> => {
    const response = await api.post<GlobalVariable>(
      "/global-variables",
      data,
    );
    return response.data;
  },

  update: async (
    id: string,
    data: UpdateGlobalVariableRequest,
  ): Promise<GlobalVariable> => {
    const response = await api.patch<GlobalVariable>(
      `/global-variables/${id}`,
      data,
    );
    return response.data;
  },

  delete: async (id: string): Promise<void> => {
    await api.delete(`/global-variables/${id}`);
  },

  bulkDelete: async (ids: string[]): Promise<void> => {
    await api.post("/global-variables/bulk-delete", { ids });
  },

  listShares: async (id: string): Promise<GlobalVariableShare[]> => {
    const response = await api.get<GlobalVariableShare[]>(
      `/global-variables/${id}/shares`,
    );
    return response.data;
  },

  addShare: async (id: string, email: string): Promise<GlobalVariableShare> => {
    const response = await api.post<GlobalVariableShare>(
      `/global-variables/${id}/shares`,
      { email },
    );
    return response.data;
  },

  removeShare: async (id: string, userId: string): Promise<void> => {
    await api.delete(`/global-variables/${id}/shares/${userId}`);
  },
  listTeamShares: async (id: string): Promise<TeamShare[]> => {
    const response = await api.get<TeamShare[]>(
      `/global-variables/${id}/team-shares`,
    );
    return response.data;
  },
  addTeamShare: async (id: string, teamId: string): Promise<TeamShare> => {
    const response = await api.post<TeamShare>(
      `/global-variables/${id}/team-shares`,
      { team_id: teamId },
    );
    return response.data;
  },
  removeTeamShare: async (id: string, teamId: string): Promise<void> => {
    await api.delete(`/global-variables/${id}/team-shares/${teamId}`);
  },
};

export interface WorkflowInputField {
  key: string;
  defaultValue?: string;
}

export interface OutputNodeInfo {
  label: string;
  node_type: string;
  output_expression: string | null;
}

/** The file a workflow's File Upload trigger takes. */
export interface WorkflowFileInput {
  label: string;
  max_size_mb: number;
  allowed_types: string[];
}

export interface WorkflowWithInputs {
  id: string;
  name: string;
  description: string | null;
  input_fields: WorkflowInputField[];
  file_input?: WorkflowFileInput | null;
  output_node: OutputNodeInfo | null;
  created_at: string;
  updated_at: string;
}

export const fileIntakeApi = {
  /**
   * Upload a file to a single-use slot from a mint (`upload_url`). The run happens
   * during the request and the response carries its result. Only the path of the
   * link is used, so the request stays on this origin behind any proxy.
   */
  upload: async (uploadUrl: string, file: File): Promise<FileRunResult> => {
    const path = new URL(uploadUrl, window.location.origin).pathname.replace(/^\/api/, "");
    const form = new FormData();
    form.append("file", file, file.name);
    const response = await api.post<FileRunResult>(path, form, {
      headers: { "Content-Type": "multipart/form-data" },
    });
    return response.data;
  },
};

export interface AnalysisNoteEditor {
  id: string;
  name: string;
}

export interface AnalysisNoteResponse {
  content: string;
  revision: number;
  updated_by: AnalysisNoteEditor | null;
  updated_at: string | null;
}

export interface AnalyzeWorkflowRequest {
  credentialId: string;
  model: string;
  currentWorkflow?: {
    id?: string;
    name?: string;
    description?: string | null;
    nodes: unknown[];
    edges: unknown[];
  };
  executionLog?: Record<string, unknown> | null;
}

export interface AIAssistantRequest {
  credentialId: string;
  conversationId?: string;
  model: string;
  message: string;
  currentWorkflow?: {
    id?: string;
    name?: string;
    description?: string | null;
    nodes: unknown[];
    edges: unknown[];
  };
  conversationHistory?: Array<{
    role: string;
    content: string;
    attachments?: FileAttachmentPayload[];
  }>;
  /** Files of this message; the assistant reads them in the file sandbox. */
  attachments?: FileAttachmentPayload[];
  availableWorkflows?: Array<{
    id: string;
    name: string;
    description?: string | null;
    input_fields?: WorkflowInputField[];
    output_node?: OutputNodeInfo | null;
  }>;
  askMode?: boolean;
  yoloMode?: boolean;
  /** Canvas node the turn is focused on; in Agent mode only this node changes. */
  targetNodeId?: string;
  /** Docs page slug of the focused node; the backend adds that page to the prompt. */
  targetNodeDoc?: string;
  executionLog?: {
    execution_status: string;
    execution_time_ms: number | null;
    final_outputs: Record<string, unknown> | null;
    node_results: Array<{
      node_id: string;
      node_label: string;
      node_type: string;
      status: string;
      execution_time_ms: number;
      output: Record<string, unknown>;
      error: string | null;
      metadata?: Record<string, unknown>;
    }>;
  } | null;
}

// Defined with the chat types, so components can use them without this module.
export type { AssistantToolEndEvent, AssistantToolStartEvent } from "@/types/chat";

/** Handlers for the tool steps a YOLO-mode assistant turn streams. */
export interface AssistantStreamHandlers {
  onToolStart?: (event: AssistantToolStartEvent) => void;
  onToolEnd?: (event: AssistantToolEndEvent) => void;
}

export interface FixTranscriptionRequest {
  credentialId: string;
  model: string;
  text: string;
}

export interface FixTranscriptionResponse {
  fixed_text: string;
}

export type { FileAttachmentPayload } from "@/types/chat";

export interface DashboardChatRequest {
  credentialId: string;
  conversationId?: string;
  model: string;
  message: string;
  conversationHistory?: Array<{ role: string; content: string }>;
  chatSurface?: "dashboard" | "documentation";
  /** User rules / custom instructions from settings; included in dashboard chat if set. */
  userRules?: string | null;
  /** Client local date and time (one line), sent at request time. */
  clientLocalDatetime?: string | null;
  attachment?: FileAttachmentPayload;
}

export interface DashboardChatPendingReview {
  summary: string;
  reviewUrl: string;
  draftText: string;
}

export const configApi = {
  getReservedVariableNames: async (): Promise<string[]> => {
    const response = await api.get<string[]>("/config/reserved-variable-names");
    return response.data;
  },
};

export interface VectorStoreStats {
  vector_count: number;
  points_count: number;
  status: string;
}

export interface VectorStoreListItem {
  id: string;
  name: string;
  description: string | null;
  collection_name: string;
  created_at: string;
  updated_at: string;
  is_shared: boolean;
  shared_by: string | null;
  shared_by_team?: string | null;
  stats: VectorStoreStats | null;
  backend?: string;
  /** The caller's strongest grant: owner, or a write or read share. */
  permission: VectorStorePermission;
}

export type VectorStoreSharePermission = "read" | "write";
export type VectorStorePermission = "owner" | VectorStoreSharePermission;

export interface VectorStore {
  id: string;
  name: string;
  description: string | null;
  collection_name: string;
  owner_id: string;
  credential_id: string;
  created_at: string;
  updated_at: string;
  stats: VectorStoreStats | null;
  backend?: string;
  permission: VectorStorePermission;
}

export interface VectorStoreDeleteResult {
  collection_dropped: boolean;
  reason: "dropped" | "missing" | "failed" | "skipped";
  warning: string | null;
}

export interface VectorStoreShare {
  id: string;
  user_id: string;
  email: string;
  name: string;
  permission: VectorStoreSharePermission;
  shared_at: string;
}

export interface VectorStoreTeamShare {
  id: string;
  team_id: string;
  team_name: string;
  permission: VectorStoreSharePermission;
  shared_at: string;
}

export interface VectorStoreUploadResponse {
  chunks_processed: number;
  points_inserted: number;
  /** "queued": Heym reads the file in the background; see `listIngestJobs`. */
  status?: "done" | "queued";
  job_id?: string | null;
}

export interface FileCheckItem {
  filename: string;
  file_size: number;
}

export interface DuplicateFile {
  filename: string;
  file_size: number;
  chunk_count: number;
}

export interface CheckDuplicatesResponse {
  duplicates: DuplicateFile[];
}

export interface VectorStoreItem {
  id: string;
  text: string;
  source: string | null;
  metadata: Record<string, unknown>;
}

export interface VectorStoreSourceGroup {
  source: string;
  file_size: number | null;
  chunk_count: number;
  items: VectorStoreItem[];
}

export interface VectorStoreItemsResponse {
  sources: VectorStoreSourceGroup[];
  total_items: number;
}

export const vectorStoresApi = {
  list: async (): Promise<VectorStoreListItem[]> => {
    const response = await api.get<VectorStoreListItem[]>("/vector-stores");
    return response.data;
  },

  get: async (id: string): Promise<VectorStore> => {
    const response = await api.get<VectorStore>(`/vector-stores/${id}`);
    return response.data;
  },

  create: async (data: {
    name: string;
    description?: string;
    credential_id: string;
    collection_name?: string;
  }): Promise<VectorStore> => {
    const response = await api.post<VectorStore>("/vector-stores", data);
    return response.data;
  },

  update: async (
    id: string,
    data: { name?: string; description?: string | null },
  ): Promise<VectorStore> => {
    const response = await api.put<VectorStore>(`/vector-stores/${id}`, data);
    return response.data;
  },

  delete: async (
    id: string,
    deleteCollection: boolean = true,
  ): Promise<VectorStoreDeleteResult> => {
    const response = await api.delete<VectorStoreDeleteResult>(
      `/vector-stores/${id}?delete_collection=${deleteCollection}`,
    );
    return response.data;
  },

  clone: async (id: string): Promise<VectorStore> => {
    const response = await api.post<VectorStore>(`/vector-stores/${id}/clone`);
    return response.data;
  },

  checkDuplicates: async (
    id: string,
    files: FileCheckItem[],
  ): Promise<CheckDuplicatesResponse> => {
    const response = await api.post<CheckDuplicatesResponse>(
      `/vector-stores/${id}/check-duplicates`,
      { files },
    );
    return response.data;
  },

  uploadFile: async (
    id: string,
    file: File,
    overrideDuplicates: boolean = false,
  ): Promise<VectorStoreUploadResponse> => {
    const formData = new FormData();
    formData.append("file", file);
    const response = await api.post<VectorStoreUploadResponse>(
      `/vector-stores/${id}/upload?override_duplicates=${overrideDuplicates}`,
      formData,
      {
        headers: {
          "Content-Type": "multipart/form-data",
        },
      },
    );
    return response.data;
  },

  listShares: async (id: string): Promise<VectorStoreShare[]> => {
    const response = await api.get<VectorStoreShare[]>(
      `/vector-stores/${id}/shares`,
    );
    return response.data;
  },

  addShare: async (
    id: string,
    email: string,
    permission: VectorStoreSharePermission = "read",
  ): Promise<VectorStoreShare> => {
    const response = await api.post<VectorStoreShare>(
      `/vector-stores/${id}/shares`,
      { email, permission },
    );
    return response.data;
  },

  removeShare: async (id: string, userId: string): Promise<void> => {
    await api.delete(`/vector-stores/${id}/shares/${userId}`);
  },
  listTeamShares: async (id: string): Promise<VectorStoreTeamShare[]> => {
    const response = await api.get<VectorStoreTeamShare[]>(
      `/vector-stores/${id}/team-shares`,
    );
    return response.data;
  },
  addTeamShare: async (
    id: string,
    teamId: string,
    permission: VectorStoreSharePermission = "read",
  ): Promise<VectorStoreTeamShare> => {
    const response = await api.post<VectorStoreTeamShare>(
      `/vector-stores/${id}/team-shares`,
      { team_id: teamId, permission },
    );
    return response.data;
  },
  removeTeamShare: async (id: string, teamId: string): Promise<void> => {
    await api.delete(`/vector-stores/${id}/team-shares/${teamId}`);
  },

  listItems: async (id: string, limit: number = 1000, textTruncateLength: number = 5000): Promise<VectorStoreItemsResponse> => {
    const response = await api.get<VectorStoreItemsResponse>(
      `/vector-stores/${id}/items?limit=${limit}&text_truncate_length=${textTruncateLength}`,
    );
    return response.data;
  },

  deleteItemsBySource: async (id: string, source: string): Promise<void> => {
    await api.delete(`/vector-stores/${id}/items/by-source?source=${encodeURIComponent(source)}`);
  },

  deleteItem: async (id: string, pointId: string): Promise<void> => {
    await api.delete(`/vector-stores/${id}/items/${pointId}`);
  },

  listIngestJobs: async (id: string): Promise<RagIngestJobList> => {
    const response = await api.get<RagIngestJobList>(`/vector-stores/${id}/ingest-jobs`);
    return response.data;
  },

  dismissIngestJob: async (id: string, jobId: string): Promise<void> => {
    await api.delete(`/vector-stores/${id}/ingest-jobs/${jobId}`);
  },
};

export interface MCPInputField {
  key: string;
  defaultValue?: string;
}

export interface MCPWorkflowItem {
  id: string;
  name: string;
  description: string | null;
  mcp_enabled: boolean;
  input_fields: MCPInputField[];
  updated_at?: string | null;
}

export interface MCPChatToolConfig {
  enabled: boolean;
  credential_id: string | null;
  model: string | null;
  /** The Heym Agent is also reachable over A2A. Never true while `enabled` is false. */
  a2a_enabled: boolean;
}

export interface MCPChatToolUpdate {
  enabled?: boolean;
  credential_id?: string | null;
  model?: string | null;
  a2a_enabled?: boolean;
}

export interface MCPConfigResponse {
  /** Only returned by the regenerate call; hashed at rest, so reads omit it. */
  mcp_api_key: string | null;
  mcp_api_key_set: boolean;
  mcp_endpoint_url: string;
  workflows: MCPWorkflowItem[];
  chat_tool: MCPChatToolConfig;
}

export interface MCPRegenerateKeyResponse {
  mcp_api_key: string;
}

export interface MCPFetchToolItem {
  name: string;
  description: string;
  inputSchema?: {
    type?: string;
    properties?: Record<string, { type?: string; description?: string }>;
    required?: string[];
  };
}

export interface MCPFetchToolsResponse {
  tools: MCPFetchToolItem[];
}

export interface MCPServerItem {
  id: string;
  name: string;
  /** Only returned when generated or regenerated; hashed at rest otherwise. */
  api_key: string | null;
  api_key_set: boolean;
  created_at: string;
  workflow_ids: string[];
  endpoint_path?: string;
  chat_tool: MCPChatToolConfig;
}

export interface MCPServerListResponse {
  servers: MCPServerItem[];
}

export const mcpApi = {
  getConfig: async (): Promise<MCPConfigResponse> => {
    const response = await api.get<MCPConfigResponse>("/mcp/config");
    return response.data;
  },

  toggleWorkflow: async (
    workflowId: string,
    enabled: boolean,
  ): Promise<MCPWorkflowItem> => {
    const response = await api.patch<MCPWorkflowItem>(
      `/mcp/workflows/${workflowId}`,
      { mcp_enabled: enabled },
    );
    return response.data;
  },

  regenerateKey: async (): Promise<MCPRegenerateKeyResponse> => {
    const response = await api.post<MCPRegenerateKeyResponse>(
      "/mcp/regenerate-key",
    );
    return response.data;
  },

  updateChatTool: async (
    update: MCPChatToolUpdate,
  ): Promise<MCPChatToolConfig> => {
    const response = await api.patch<MCPChatToolConfig>("/mcp/chat-tool", update);
    return response.data;
  },

  fetchTools: async (
    connection: Record<string, unknown>,
  ): Promise<MCPFetchToolsResponse> => {
    const response = await api.post<MCPFetchToolsResponse>("/mcp/fetch-tools", {
      connection,
    });
    return response.data;
  },

  oauthStart: async (body: {
    url: string;
    is_agent: boolean;
    agent_label: string;
    mcp_name: string;
    credential_id?: string;
  }): Promise<{ authorization_url: string; credential_id: string; server_url: string }> => {
    const response = await api.post<{
      authorization_url: string;
      credential_id: string;
      server_url: string;
    }>("/mcp/oauth/start", body);
    return response.data;
  },

  oauthStatus: async (
    credentialId: string,
    url: string,
  ): Promise<{ connected: boolean; credential_id: string }> => {
    const response = await api.post<{ connected: boolean; credential_id: string }>(
      "/mcp/oauth/status",
      { credential_id: credentialId, url },
    );
    return response.data;
  },
};

export const mcpServersApi = {
  list: async (): Promise<MCPServerListResponse> => {
    const response = await api.get<MCPServerListResponse>("/mcp/servers");
    return response.data;
  },

  create: async (name: string): Promise<MCPServerItem> => {
    const response = await api.post<MCPServerItem>("/mcp/servers", { name });
    return response.data;
  },

  delete: async (serverId: string): Promise<void> => {
    await api.delete(`/mcp/servers/${serverId}`);
  },

  regenerateKey: async (serverId: string): Promise<MCPServerItem> => {
    const response = await api.post<MCPServerItem>(
      `/mcp/servers/${serverId}/regenerate-key`,
    );
    return response.data;
  },

  toggleWorkflow: async (
    serverId: string,
    workflowId: string,
    enabled: boolean,
  ): Promise<void> => {
    await api.patch(`/mcp/servers/${serverId}/workflows/${workflowId}`, {
      enabled,
    });
  },

  updateChatTool: async (
    serverId: string,
    update: MCPChatToolUpdate,
  ): Promise<MCPChatToolConfig> => {
    const response = await api.patch<MCPChatToolConfig>(
      `/mcp/servers/${serverId}/chat-tool`,
      update,
    );
    return response.data;
  },
};

export const traceApi = {
  list: async (params: {
    limit?: number;
    offset?: number;
    credentialId?: string;
    workflowId?: string;
    source?: string;
    status?: string;
    search?: string;
    model?: string;
    order?: "asc" | "desc";
    range?: TraceTimeRange;
  }): Promise<LLMTraceListResponse> => {
    const response = await api.get<LLMTraceListResponse>("/traces", {
      params: {
        limit: params.limit,
        offset: params.offset,
        credential_id: params.credentialId,
        workflow_id: params.workflowId,
        source: params.source,
        status: params.status,
        search: params.search,
        model: params.model,
        order: params.order,
        range: params.range,
      },
    });
    return response.data;
  },

  get: async (id: string): Promise<LLMTraceDetail> => {
    const response = await api.get<LLMTraceDetail>(`/traces/${id}`);
    return response.data;
  },

  clear: async (): Promise<void> => {
    await api.delete("/traces");
  },

  stats: async (params: {
    range?: TraceTimeRange;
    source?: string;
    credentialId?: string;
    workflowId?: string;
    status?: string;
    search?: string;
    model?: string;
  }): Promise<TraceStatsResponse> => {
    const response = await api.get<TraceStatsResponse>("/traces/stats", {
      params: {
        range: params.range,
        source: params.source,
        credential_id: params.credentialId,
        workflow_id: params.workflowId,
        status: params.status,
        search: params.search,
        model: params.model,
      },
    });
    return response.data;
  },
};

export const llmPricingApi = {
  list: async (): Promise<LLMPricingRow[]> => {
    const response = await api.get<LLMPricingRow[]>("/llm-pricing");
    return response.data;
  },
  syncStatus: async (): Promise<LLMPricingSyncStatus> => {
    const response = await api.get<LLMPricingSyncStatus>("/llm-pricing/sync-status");
    return response.data;
  },
  sync: async (): Promise<void> => {
    await api.post("/llm-pricing/sync");
  },
  updateOverride: async (
    model: string,
    payload: LLMPricingPatchPayload,
  ): Promise<LLMPricingRow> => {
    const response = await api.patch<LLMPricingRow>(
      `/llm-pricing/${encodeURIComponent(model)}`,
      payload,
    );
    return response.data;
  },
  deleteOverride: async (model: string): Promise<void> => {
    await api.delete(`/llm-pricing/${encodeURIComponent(model)}`);
  },
  createCustom: async (payload: LLMPricingCustomPayload): Promise<LLMPricingRow> => {
    const response = await api.post<LLMPricingRow>("/llm-pricing/custom", payload);
    return response.data;
  },
  clearAll: async (): Promise<void> => {
    await api.delete("/llm-pricing");
  },
};

export const aiApi = {
  fixTranscription: async (
    request: FixTranscriptionRequest,
  ): Promise<FixTranscriptionResponse> => {
    const response = await api.post<FixTranscriptionResponse>(
      "/ai/fix-transcription",
      {
        credential_id: request.credentialId,
        model: request.model,
        text: request.text,
      },
    );
    return response.data;
  },

  analyzeWorkflowStream: (
    request: AnalyzeWorkflowRequest,
    onContent: (text: string) => void,
    onDone: () => void,
    onError: (error: Error) => void,
    signal?: AbortSignal,
  ): void => {
    const API_URL = import.meta.env.VITE_API_URL || "";

    fetch(`${API_URL}/api/ai/analyze-workflow`, {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        ...heymClientHeaders,
      },
      body: JSON.stringify({
        credential_id: request.credentialId,
        model: request.model,
        current_workflow: request.currentWorkflow,
        execution_log: request.executionLog ?? null,
      }),
      signal,
    })
      .then(async (response) => {
        if (!response.ok) {
          const errorData = await response.json().catch(() => ({}));
          throw new Error(
            errorData.detail || `HTTP error! status: ${response.status}`,
          );
        }

        const reader = response.body?.getReader();
        if (!reader) {
          throw new Error("No response body");
        }

        const decoder = new TextDecoder();
        let buffer = "";

        for (; ;) {
          const { done, value } = await reader.read();
          if (done) break;

          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split("\n\n");
          buffer = lines.pop() || "";

          for (const line of lines) {
            if (line.startsWith("data: ")) {
              const data = JSON.parse(line.slice(6));

              if (data.type === "content") {
                onContent(data.text);
              } else if (data.type === "done") {
                onDone();
              } else if (data.type === "error") {
                throw new Error(data.message);
              }
            }
          }
        }
      })
      .catch(onError);
  },

  assistantStream: (
    request: AIAssistantRequest,
    onContent: (text: string) => void,
    onDone: () => void,
    onError: (error: Error) => void,
    signal?: AbortSignal,
    handlers?: AssistantStreamHandlers,
  ): void => {
    const API_URL = import.meta.env.VITE_API_URL || "";

    fetch(`${API_URL}/api/ai/workflow-assistant`, {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        ...heymClientHeaders,
      },
      body: JSON.stringify({
        credential_id: request.credentialId,
        model: request.model,
        message: request.message,
        current_workflow: request.currentWorkflow,
        conversation_history: request.conversationHistory,
        conversation_id: request.conversationId,
        available_workflows: request.availableWorkflows,
        ask_mode: request.askMode ?? false,
        execution_log: request.executionLog ?? null,
        ...(request.attachments?.length ? { attachments: request.attachments } : {}),
        ...(request.yoloMode ? { yolo_mode: true } : {}),
        ...(request.targetNodeId ? { target_node_id: request.targetNodeId } : {}),
        ...(request.targetNodeId && request.targetNodeDoc
          ? { target_node_doc: request.targetNodeDoc }
          : {}),
      }),
      signal,
    })
      .then(async (response) => {
        if (!response.ok) {
          const errorData = await response.json().catch(() => ({}));
          throw new Error(
            errorData.detail || `HTTP error! status: ${response.status}`,
          );
        }

        const reader = response.body?.getReader();
        if (!reader) {
          throw new Error("No response body");
        }

        const decoder = new TextDecoder();
        let buffer = "";

        for (; ;) {
          const { done, value } = await reader.read();
          if (done) break;

          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split("\n\n");
          buffer = lines.pop() || "";

          for (const line of lines) {
            if (line.startsWith("data: ")) {
              const data = JSON.parse(line.slice(6));

              if (data.type === "content") {
                onContent(data.text);
              } else if (data.type === "done") {
                onDone();
              } else if (data.type === "error") {
                throw new Error(data.message);
              } else if (data.type === "tool_start" && typeof data.id === "string") {
                handlers?.onToolStart?.({
                  id: data.id,
                  name: typeof data.name === "string" ? data.name : "",
                  label: typeof data.label === "string" ? data.label : "",
                  args: data.args && typeof data.args === "object" ? data.args : {},
                });
              } else if (data.type === "tool_end" && typeof data.id === "string") {
                handlers?.onToolEnd?.({
                  id: data.id,
                  response_summary:
                    typeof data.response_summary === "string" ? data.response_summary : "",
                  elapsed_ms: typeof data.elapsed_ms === "number" ? data.elapsed_ms : 0,
                  status: parseToolCallTerminalStatus(data.status),
                });
              }
            }
          }
        }
      })
      .catch(onError);
  },

  dashboardChatStream: (
    request: DashboardChatRequest,
    onContent: (text: string) => void,
    onDone: () => void,
    onError: (error: Error) => void,
    signal?: AbortSignal,
    onStep?: (label: string) => void,
    onToolOutput?: (images: string[]) => void,
    onWorkflowPending?: (payload: DashboardChatPendingReview) => void,
  ): void => {
    const API_URL = import.meta.env.VITE_API_URL || "";

    fetch(`${API_URL}/api/ai/dashboard-chat`, {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        ...heymClientHeaders,
      },
      body: JSON.stringify({
        credential_id: request.credentialId,
        model: request.model,
        message: request.message,
        conversation_history: request.conversationHistory,
        conversation_id: request.conversationId,
        ...(request.chatSurface ? { chat_surface: request.chatSurface } : {}),
        ...(request.userRules?.trim()
          ? { user_rules: request.userRules.trim() }
          : {}),
        ...(request.clientLocalDatetime?.trim()
          ? { client_local_datetime: request.clientLocalDatetime.trim() }
          : {}),
        ...(request.attachment
          ? {
            attachment: {
              name: request.attachment.name,
              kind: request.attachment.kind,
              content: request.attachment.content,
            },
          }
          : {}),
      }),
      signal,
    })
      .then(async (response) => {
        if (!response.ok) {
          const errorData = await response.json().catch(() => ({}));
          throw new Error(
            errorData.detail || `HTTP error! status: ${response.status}`,
          );
        }

        const reader = response.body?.getReader();
        if (!reader) {
          throw new Error("No response body");
        }

        const decoder = new TextDecoder();
        let buffer = "";

        for (; ;) {
          const { done, value } = await reader.read();
          if (done) break;

          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split("\n\n");
          buffer = lines.pop() || "";

          for (const line of lines) {
            if (line.startsWith("data: ")) {
              const data = JSON.parse(line.slice(6));

              if (data.type === "content") {
                onContent(data.text);
              } else if (data.type === "done") {
                onDone();
              } else if (data.type === "tool_start" && onStep && data.label) {
                onStep(data.label);
              } else if (
                data.type === "tool_output" &&
                onToolOutput &&
                Array.isArray(data.images) &&
                data.images.length > 0
              ) {
                onToolOutput(data.images);
              } else if (
                data.type === "workflow_pending" &&
                onWorkflowPending &&
                typeof data.review_url === "string"
              ) {
                onWorkflowPending({
                  summary: typeof data.summary === "string" ? data.summary : "",
                  reviewUrl: data.review_url,
                  draftText: typeof data.draft_text === "string" ? data.draft_text : "",
                });
              } else if (data.type === "error") {
                throw new Error(data.message);
              }
            }
          }
        }
      })
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === "AbortError") {
          return;
        }
        onError(error instanceof Error ? error : new Error("Dashboard chat failed"));
      });
  },
};

export interface PortalSettings {
  portal_enabled: boolean;
  portal_slug: string | null;
  portal_stream_enabled: boolean;
  portal_file_upload_enabled: boolean;
  portal_file_config: Record<
    string,
    { file_upload_enabled: boolean; allowed_types: string[]; max_size_mb: number }
  >;
  input_fields: Array<{ key: string; defaultValue?: string }>;
}

export interface PortalSettingsUpdate {
  portal_enabled?: boolean;
  portal_slug?: string;
  portal_stream_enabled?: boolean;
  portal_file_upload_enabled?: boolean;
  portal_file_config?: Record<
    string,
    { file_upload_enabled: boolean; allowed_types: string[]; max_size_mb: number }
  >;
}

export interface PortalUser {
  id: string;
  username: string;
  created_at: string;
}

export interface PortalUserCreate {
  username: string;
  password: string;
}

export const portalApi = {
  getSettings: async (workflowId: string): Promise<PortalSettings> => {
    const response = await api.get<PortalSettings>(`/workflows/${workflowId}/portal`);
    return response.data;
  },

  updateSettings: async (
    workflowId: string,
    data: PortalSettingsUpdate,
  ): Promise<PortalSettings> => {
    const response = await api.put<PortalSettings>(`/workflows/${workflowId}/portal`, data);
    return response.data;
  },

  listUsers: async (workflowId: string): Promise<PortalUser[]> => {
    const response = await api.get<PortalUser[]>(`/workflows/${workflowId}/portal/users`);
    return response.data;
  },

  createUser: async (workflowId: string, data: PortalUserCreate): Promise<PortalUser> => {
    const response = await api.post<PortalUser>(`/workflows/${workflowId}/portal/users`, data);
    return response.data;
  },

  deleteUser: async (workflowId: string, userId: string): Promise<void> => {
    await api.delete(`/workflows/${workflowId}/portal/users/${userId}`);
  },
};

export const hitlApi = {
  /** The browsers of Chat that wait for the user. */
  waitingBrowsers: async (): Promise<WaitingBrowser[]> => {
    const response = await api.get<WaitingBrowser[]>("/hitl/approvals/browsers");
    return response.data;
  },

  get: async (token: string): Promise<HITLReview> => {
    const response = await api.get<HITLReview>(`/hitl/${token}`);
    return response.data;
  },

  decide: async (
    token: string,
    payload: HITLDecisionPayload,
  ): Promise<{ request_id: string; status: string }> => {
    const response = await api.post<{ request_id: string; status: string }>(
      `/hitl/${token}/decision`,
      payload,
    );
    return response.data;
  },

  /** What waits: the user's own queue without `sources`, else the reviews of those. */
  inbox: async (sources: readonly HitlFilter[]): Promise<HitlQueue> => {
    if (sources.length > 1) {
      const params = new URLSearchParams({ include_others: "true" });
      for (const { workflow_id, node_id } of sources) {
        params.append("source", node_id ? `${workflow_id}:${node_id}` : workflow_id);
      }
      const response = await api.get<{ total: number; items: ApprovalItem[] }>("/hitl/approvals", {
        params,
      });
      return { pending_total: response.data.total, items: response.data.items.map(widgetItem) };
    }
    const [only] = sources;
    // axios leaves out undefined params, so an unfiltered inbox sends none.
    const params = { workflow_id: only?.workflow_id, node_id: only?.node_id ?? undefined };
    const response = await api.get<HitlQueue>("/hitl/inbox", { params });
    return response.data;
  },

  sources: async (): Promise<HitlSource[]> => {
    const response = await api.get<{ sources: HitlSource[] }>("/hitl/sources");
    return response.data.sources;
  },

  inboxLink: async (requestId: string): Promise<{ url: string }> => {
    const response = await api.get<{ url: string }>(`/hitl/inbox/${requestId}/link`);
    return response.data;
  },

  inboxDecide: async (
    requestId: string,
    payload: HITLDecisionPayload,
  ): Promise<{ request_id: string; status: string }> => {
    const response = await api.post<{ request_id: string; status: string }>(
      `/hitl/inbox/${requestId}/decision`,
      payload,
    );
    return response.data;
  },
};

export const codexFollowupApi = {
  get: async (token: string): Promise<CodexFollowup> => {
    const response = await api.get<CodexFollowup>(`/codex/followups/${token}`);
    return response.data;
  },

  answer: async (
    token: string,
    payload: CodexFollowupAnswerPayload,
  ): Promise<{ request_id: string; status: string }> => {
    const response = await api.post<{ request_id: string; status: string }>(
      `/codex/followups/${token}/answer`,
      payload,
    );
    return response.data;
  },
};

export const analyticsApi = {
  getStats: async (
    workflowId?: string,
    options: AnalyticsQueryOptions = {},
  ): Promise<AnalyticsStats> => {
    const params = buildAnalyticsQueryParams(options);
    if (workflowId) {
      const response = await api.get<AnalyticsStats>(
        `/analytics/stats/${workflowId}`,
        { params },
      );
      return response.data;
    }
    const response = await api.get<AnalyticsStats>("/analytics/stats", { params });
    return response.data;
  },

  getMetrics: async (
    workflowId?: string,
    options: AnalyticsQueryOptions = {},
  ): Promise<TimeSeriesMetrics> => {
    const params = buildAnalyticsQueryParams(options);
    if (workflowId) {
      const response = await api.get<TimeSeriesMetrics>(
        `/analytics/metrics/${workflowId}`,
        { params },
      );
      return response.data;
    }
    const response = await api.get<TimeSeriesMetrics>("/analytics/metrics", {
      params,
    });
    return response.data;
  },

  getWorkflowBreakdown: async (
    options: AnalyticsQueryOptions = {},
    limit: number = 10,
    orderBy: "executions" | "errors" = "executions",
  ): Promise<WorkflowBreakdownItem[]> => {
    const params: Record<string, string | number> = {
      ...buildAnalyticsQueryParams(options),
      limit,
      order_by: orderBy,
    };
    const response = await api.get<WorkflowBreakdownResponse>("/analytics/workflows", {
      params,
    });
    return response.data.items;
  },

  getNodeTypeAnalytics: async (
    workflowId?: string,
    options: AnalyticsQueryOptions = {},
  ): Promise<NodeTypeAnalytics> => {
    const params: Record<string, string> = buildAnalyticsQueryParams(options);
    if (workflowId) {
      params.workflow_id = workflowId;
    }
    const response = await api.get<NodeTypeAnalytics>("/analytics/nodes", { params });
    return response.data;
  },
};

function buildAnalyticsQueryParams(options: AnalyticsQueryOptions): Record<string, string> {
  const params: Record<string, string> = {
    time_range: options.timeRange ?? "7d",
  };

  if (options.bucketSize) {
    params.bucket_size = options.bucketSize;
  }
  if (options.dateRange) {
    params.start_at = options.dateRange.startAt;
    params.end_at = options.dateRange.endAt;
  }

  return params;
}

export const evalsApi = {
  listSuites: async (): Promise<EvalSuiteListItem[]> => {
    const response = await api.get<EvalSuiteListItem[]>("/evals/suites");
    return response.data;
  },

  createSuite: async (data: CreateSuiteRequest): Promise<EvalSuite> => {
    const response = await api.post<EvalSuite>("/evals/suites", data);
    return response.data;
  },

  getSuite: async (id: string): Promise<EvalSuite> => {
    const response = await api.get<EvalSuite>(`/evals/suites/${id}`);
    return response.data;
  },

  updateSuite: async (
    id: string,
    data: UpdateSuiteRequest,
  ): Promise<EvalSuite> => {
    const response = await api.patch<EvalSuite>(`/evals/suites/${id}`, data);
    return response.data;
  },

  deleteSuite: async (id: string): Promise<void> => {
    await api.delete(`/evals/suites/${id}`);
  },

  addTestCase: async (
    suiteId: string,
    data: CreateTestCaseRequest,
  ): Promise<import("@/types/evals").EvalTestCase> => {
    const response = await api.post(
      `/evals/suites/${suiteId}/test-cases`,
      data,
    );
    return response.data;
  },

  updateTestCase: async (
    suiteId: string,
    tcId: string,
    data: UpdateTestCaseRequest,
  ): Promise<import("@/types/evals").EvalTestCase> => {
    const response = await api.patch(
      `/evals/suites/${suiteId}/test-cases/${tcId}`,
      data,
    );
    return response.data;
  },

  deleteTestCase: async (
    suiteId: string,
    tcId: string,
  ): Promise<void> => {
    await api.delete(`/evals/suites/${suiteId}/test-cases/${tcId}`);
  },

  optimizePrompt: async (
    suiteId: string,
    data: OptimizePromptRequest,
  ): Promise<OptimizePromptResponse> => {
    return await postResultStream<OptimizePromptResponse>(
      api,
      `/evals/suites/${suiteId}/optimize-prompt`,
      data,
    );
  },

  generateTestData: async (
    suiteId: string,
    data: GenerateTestDataRequest,
  ): Promise<GenerateTestDataResponse> => {
    return await postResultStream<GenerateTestDataResponse>(
      api,
      `/evals/suites/${suiteId}/generate-test-data`,
      data,
    );
  },

  listHistorySources: async (): Promise<HistorySourceNode[]> => {
    const response = await api.get<HistorySourceNode[]>("/evals/history-sources");
    return response.data;
  },

  previewHistoryCases: async (
    workflowId: string,
    nodeId: string,
    limit = 20,
    offset = 0,
  ): Promise<HistoryCasePreviewPage> => {
    const response = await api.get<HistoryCasePreviewPage>("/evals/history-preview", {
      params: { workflow_id: workflowId, node_id: nodeId, limit, offset },
    });
    return response.data;
  },

  runEvals: async (suiteId: string, data: RunEvalsRequest): Promise<EvalRun> => {
    const response = await api.post<EvalRun>(
      `/evals/suites/${suiteId}/run`,
      data,
    );
    return response.data;
  },

  getRun: async (runId: string): Promise<EvalRun> => {
    const response = await api.get<EvalRun>(`/evals/runs/${runId}`);
    return response.data;
  },

  listRuns: async (suiteId: string): Promise<EvalRunListItem[]> => {
    const response = await api.get<EvalRunListItem[]>(
      `/evals/suites/${suiteId}/runs`,
    );
    return response.data;
  },

  renameRun: async (
    runId: string,
    name: string,
  ): Promise<{ name: string }> => {
    const response = await api.patch<{ name: string }>(
      `/evals/runs/${runId}`,
      { name },
    );
    return response.data;
  },

  deleteRun: async (runId: string): Promise<void> => {
    await api.delete(`/evals/runs/${runId}`);
  },

  clearAllRuns: async (suiteId: string): Promise<void> => {
    await api.delete(`/evals/suites/${suiteId}/runs`);
  },

  listAgents: async (): Promise<AgentCandidate[]> => {
    const response = await api.get<AgentCandidate[]>("/evals/agents");
    return response.data;
  },

  getAgentMetrics: async (
    workflowId: string,
    nodeId: string,
    limit?: number,
  ): Promise<AgentMetrics> => {
    const response = await api.get<AgentMetrics>("/evals/agent-metrics", {
      params: { workflow_id: workflowId, node_id: nodeId, limit },
    });
    return response.data;
  },

  createAgentSuite: async (data: CreateAgentSuiteRequest): Promise<AgentSuite> => {
    const response = await api.post<AgentSuite>("/evals/agent-suites", data);
    return response.data;
  },

  getAgentSuite: async (id: string): Promise<AgentSuite> => {
    const response = await api.get<AgentSuite>(`/evals/agent-suites/${id}`);
    return response.data;
  },

  updateAgentSuite: async (
    id: string,
    data: UpdateAgentSuiteRequest,
  ): Promise<AgentSuite> => {
    const response = await api.patch<AgentSuite>(`/evals/agent-suites/${id}`, data);
    return response.data;
  },

  deleteAgentSuite: async (id: string): Promise<void> => {
    await api.delete(`/evals/agent-suites/${id}`);
  },

  getAgentSuiteReport: async (
    id: string,
    limit?: number,
    runId?: string | null,
  ): Promise<AgentSuiteReport> => {
    const response = await api.get<AgentSuiteReport>(`/evals/agent-suites/${id}/report`, {
      params: { limit, run_id: runId ?? undefined },
    });
    return response.data;
  },

  getAgentSuiteRunInputs: async (id: string): Promise<AgentSuiteRunInputs> => {
    const response = await api.get<AgentSuiteRunInputs>(`/evals/agent-suites/${id}/run-inputs`);
    return response.data;
  },

  startAgentSuiteRun: async (
    id: string,
    data: CreateAgentSuiteRunRequest,
  ): Promise<AgentSuiteRun> => {
    const response = await api.post<AgentSuiteRun>(`/evals/agent-suites/${id}/runs`, data);
    return response.data;
  },

  getLatestAgentSuiteRun: async (id: string): Promise<AgentSuiteRun | null> => {
    const response = await api.get<AgentSuiteRun | null>(`/evals/agent-suites/${id}/runs/latest`);
    return response.data;
  },

  getAgentSuiteRun: async (runId: string): Promise<AgentSuiteRun> => {
    const response = await api.get<AgentSuiteRun>(`/evals/agent-suite-runs/${runId}`);
    return response.data;
  },

  listAgentSuiteRuns: async (suiteId: string): Promise<AgentSuiteRunSummary[]> => {
    const response = await api.get<AgentSuiteRunSummary[]>(`/evals/agent-suites/${suiteId}/runs`);
    return response.data;
  },

  cancelAgentSuiteRun: async (runId: string): Promise<AgentSuiteRun> => {
    const response = await api.post<AgentSuiteRun>(`/evals/agent-suite-runs/${runId}/cancel`);
    return response.data;
  },

  deleteAgentSuiteRun: async (runId: string): Promise<void> => {
    await api.delete(`/evals/agent-suite-runs/${runId}`);
  },
};

export const auditApi = {
  /** Best effort: a page view that cannot be recorded must never disturb navigation. */
  recordPageView: async (path: string): Promise<void> => {
    try {
      await api.post("/audit/page-view", { path });
    } catch {
      // Dropped on purpose: the audit trail is not worth a toast or a retry.
    }
  },
};

export const logsApi = {
  getDockerLogs: async (
    containerName: string,
    lines: number = 100,
    since?: string,
  ): Promise<string> => {
    const params: Record<string, string | number> = { lines };
    if (since) {
      params.since = since;
    }
    try {
      const response = await api.get<{ logs: string; container: string }>(
        `/logs/docker/${containerName}`,
        { params },
      );
      return response.data.logs;
    } catch (error) {
      throw new Error(getErrorDetail(error, "Failed to load Docker logs"));
    }
  },

  streamDockerLogs: (
    containerName: string,
    onLog: (log: string) => void,
    onError: (error: Error) => void,
  ): (() => void) => {
    const API_URL = import.meta.env.VITE_API_URL || "";
    let aborted = false;

    fetch(`${API_URL}/api/logs/docker/${containerName}/stream`, {
      credentials: "include",
      headers: { ...heymClientHeaders },
    })
      .then(async (response) => {
        if (!response.ok) {
          throw new Error(await getFetchErrorDetail(response));
        }

        const reader = response.body?.getReader();
        if (!reader) {
          throw new Error("No response body");
        }

        const decoder = new TextDecoder();
        let buffer = "";

        while (!aborted) {
          const { done, value } = await reader.read();
          if (done) break;

          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split("\n\n");
          buffer = lines.pop() || "";

          for (const line of lines) {
            if (line.startsWith("data: ")) {
              onLog(line.slice(6));
            } else if (line.trim()) {
              onLog(line);
            }
          }
        }
      })
      .catch((error) => {
        if (!aborted) {
          onError(error);
        }
      });

    return () => {
      aborted = true;
    };
  },
};

export const templatesApi = {
  list(params?: { type?: "workflow" | "node"; search?: string }): Promise<TemplateListResponse> {
    return api.get("/templates", { params }).then((r) => r.data);
  },

  getWorkflow(id: string): Promise<WorkflowTemplate> {
    return api.get(`/templates/workflow/${id}`).then((r) => r.data);
  },

  getNode(id: string): Promise<NodeTemplate> {
    return api.get(`/templates/node/${id}`).then((r) => r.data);
  },

  create(payload: CreateTemplateRequest): Promise<WorkflowTemplate | NodeTemplate> {
    return api.post("/templates", payload).then((r) => r.data);
  },

  useWorkflow(id: string): Promise<WorkflowTemplate> {
    return api.post(`/templates/workflow/${id}/use`).then((r) => r.data);
  },

  useNode(id: string): Promise<NodeTemplate> {
    return api.post(`/templates/node/${id}/use`).then((r) => r.data);
  },

  updateWorkflow(
    id: string,
    payload: {
      name?: string;
      description?: string | null;
      tags?: string[];
      visibility?: string;
      shared_with?: string[];
      shared_with_teams?: string[];
    },
  ): Promise<WorkflowTemplate> {
    return api.patch(`/templates/workflow/${id}`, payload).then((r) => r.data);
  },

  updateNode(
    id: string,
    payload: {
      name?: string;
      description?: string | null;
      tags?: string[];
      visibility?: string;
      shared_with?: string[];
      shared_with_teams?: string[];
    },
  ): Promise<NodeTemplate> {
    return api.patch(`/templates/node/${id}`, payload).then((r) => r.data);
  },

  deleteWorkflow(id: string): Promise<void> {
    return api.delete(`/templates/workflow/${id}`).then(() => undefined);
  },

  deleteNode(id: string): Promise<void> {
    return api.delete(`/templates/node/${id}`).then(() => undefined);
  },
};

// ---------- Files / Drive ----------

import type {
  BulkFileOperationResult,
  CreateShareRequest,
  FileAccessToken,
  FileListParams,
  FileListResponse,
  FileTeamSharingResponse,
  GeneratedFile,
} from "@/types/file";

export const filesApi = {
  list: async (params?: FileListParams): Promise<FileListResponse> => {
    const response = await api.get<FileListResponse>("/files", { params });
    return response.data;
  },

  get: async (fileId: string): Promise<GeneratedFile> => {
    const response = await api.get<GeneratedFile>(`/files/${fileId}`);
    return response.data;
  },

  delete: async (fileId: string): Promise<void> => {
    await api.delete(`/files/${fileId}`);
  },

  clearAll: async (): Promise<void> => {
    await api.delete("/files");
  },

  upload: async (
    file: File,
    shareWithMyTeams = false,
    source: "manual" | "chat" = "manual",
  ): Promise<GeneratedFile> => {
    const formData = new FormData();
    formData.append("file", file);
    formData.append("share_with_my_teams", String(shareWithMyTeams));
    const response = await api.post<GeneratedFile>("/files/upload", formData, {
      headers: { "Content-Type": "multipart/form-data" },
      params: { source },
    });
    return response.data;
  },

  setTeamSharing: async (
    fileId: string,
    enabled: boolean,
  ): Promise<FileTeamSharingResponse> => {
    const response = await api.patch<FileTeamSharingResponse>(
      `/files/${fileId}/team-sharing`,
      { enabled },
    );
    return response.data;
  },

  createShare: async (
    fileId: string,
    data: CreateShareRequest,
  ): Promise<FileAccessToken> => {
    const response = await api.post<FileAccessToken>(`/files/${fileId}/share`, data);
    return response.data;
  },

  listShares: async (fileId: string): Promise<FileAccessToken[]> => {
    const response = await api.get<FileAccessToken[]>(`/files/${fileId}/share`);
    return response.data;
  },

  revokeShare: async (fileId: string, tokenId: string): Promise<void> => {
    await api.delete(`/files/${fileId}/share/${tokenId}`);
  },

  bulkSetTeamSharing: async (
    fileIds: string[],
    enabled: boolean,
  ): Promise<BulkFileOperationResult> => {
    const response = await api.patch<BulkFileOperationResult>("/files/team-sharing/bulk", {
      file_ids: fileIds,
      enabled,
    });
    return response.data;
  },

  bulkCreateShare: async (
    fileIds: string[],
    data: CreateShareRequest,
  ): Promise<BulkFileOperationResult> => {
    const response = await api.post<BulkFileOperationResult>("/files/share/bulk", {
      file_ids: fileIds,
      ...data,
    });
    return response.data;
  },

  bulkDownload: async (fileIds: string[]): Promise<Blob> => {
    const response = await api.post("/files/download/bulk", { file_ids: fileIds }, {
      responseType: "blob",
    });
    return response.data as Blob;
  },

  bulkDelete: async (fileIds: string[]): Promise<BulkFileOperationResult> => {
    const response = await api.post<BulkFileOperationResult>("/files/delete/bulk", {
      file_ids: fileIds,
    });
    return response.data;
  },
};

// ---------- Data Tables ----------

import type {
  DataTable,
  DataTableColumn,
  DataTableImportResult,
  DataTableListItem,
  DataTableRow,
  DataTableSchemaSuggestion,
  DataTableShare,
  DataTableTeamShare,
} from "@/types/dataTable";

export const dataTablesApi = {
  list: async (): Promise<DataTableListItem[]> => {
    const response = await api.get<DataTableListItem[]>("/data-tables");
    return response.data;
  },

  get: async (id: string): Promise<DataTable> => {
    const response = await api.get<DataTable>(`/data-tables/${id}`);
    return response.data;
  },

  create: async (data: { name: string; description?: string; columns?: unknown[] }): Promise<DataTable> => {
    const response = await api.post<DataTable>("/data-tables", data);
    return response.data;
  },

  update: async (id: string, data: { name?: string; description?: string; columns?: unknown[] }): Promise<DataTable> => {
    const response = await api.put<DataTable>(`/data-tables/${id}`, data);
    return response.data;
  },

  clone: async (id: string): Promise<DataTable> => {
    const response = await api.post<DataTable>(`/data-tables/${id}/clone`);
    return response.data;
  },

  generateSchema: async (payload: {
    credential_id: string;
    model: string;
    prompt: string;
    existing_columns?: DataTableColumn[];
  }): Promise<DataTableSchemaSuggestion> => {
    return await postResultStream<DataTableSchemaSuggestion>(
      api,
      "/data-tables/generate-schema",
      payload,
    );
  },

  delete: async (id: string): Promise<void> => {
    await api.delete(`/data-tables/${id}`);
  },

  listRows: async (
    id: string,
    limit = 50,
    offset = 0,
    sortBy: "created_at" | "updated_at" = "created_at",
    sortDirection: "asc" | "desc" = "desc",
  ): Promise<DataTableRow[]> => {
    const response = await api.get<DataTableRow[]>(`/data-tables/${id}/rows`, {
      params: {
        limit,
        offset,
        sort_by: sortBy,
        sort_direction: sortDirection,
      },
    });
    return response.data;
  },

  createRow: async (id: string, data: Record<string, unknown>): Promise<DataTableRow> => {
    const response = await api.post<DataTableRow>(
      `/data-tables/${id}/rows`,
      { data },
      { timeout: AI_REQUEST_TIMEOUT_MS },
    );
    return response.data;
  },

  updateRow: async (id: string, rowId: string, data: Record<string, unknown>): Promise<DataTableRow> => {
    const response = await api.put<DataTableRow>(`/data-tables/${id}/rows/${rowId}`, { data });
    return response.data;
  },

  deleteRow: async (id: string, rowId: string): Promise<void> => {
    await api.delete(`/data-tables/${id}/rows/${rowId}`);
  },

  clearRows: async (id: string): Promise<void> => {
    await api.delete(`/data-tables/${id}/rows`);
  },

  bulkCreateRows: async (id: string, rows: Array<{ data: Record<string, unknown> }>): Promise<DataTableImportResult> => {
    const response = await api.post<DataTableImportResult>(`/data-tables/${id}/rows/bulk`, rows);
    return response.data;
  },

  importCsv: async (id: string, file: File): Promise<DataTableImportResult> => {
    const formData = new FormData();
    formData.append("file", file);
    const response = await api.post<DataTableImportResult>(`/data-tables/${id}/import-csv`, formData, {
      headers: { "Content-Type": "multipart/form-data" },
    });
    return response.data;
  },

  exportCsv: async (id: string): Promise<Blob> => {
    const response = await api.get(`/data-tables/${id}/export-csv`, { responseType: "blob" });
    return response.data;
  },

  listShares: async (id: string): Promise<DataTableShare[]> => {
    const response = await api.get<DataTableShare[]>(`/data-tables/${id}/shares`);
    return response.data;
  },

  addShare: async (id: string, email: string, permission = "read"): Promise<DataTableShare> => {
    const response = await api.post<DataTableShare>(`/data-tables/${id}/shares`, { email, permission });
    return response.data;
  },

  removeShare: async (id: string, userId: string): Promise<void> => {
    await api.delete(`/data-tables/${id}/shares/${userId}`);
  },

  listTeamShares: async (id: string): Promise<DataTableTeamShare[]> => {
    const response = await api.get<DataTableTeamShare[]>(`/data-tables/${id}/team-shares`);
    return response.data;
  },

  addTeamShare: async (id: string, teamId: string, permission = "read"): Promise<DataTableTeamShare> => {
    const response = await api.post<DataTableTeamShare>(`/data-tables/${id}/team-shares`, { team_id: teamId, permission });
    return response.data;
  },

  removeTeamShare: async (id: string, teamId: string): Promise<void> => {
    await api.delete(`/data-tables/${id}/team-shares/${teamId}`);
  },
};

/** The version fields `assistant_done` carries for the reply it saved. */
function replyVersionInfo(parsed: Record<string, unknown>): ReplyVersionInfo {
  const info: ReplyVersionInfo = {};
  if (typeof parsed.version === "number") info.version = parsed.version;
  if (typeof parsed.version_count === "number") info.versionCount = parsed.version_count;
  if (typeof parsed.reply_started_at === "string") info.startedAt = parsed.reply_started_at;
  if (Array.isArray(parsed.taken_actions)) {
    info.takenActions = parsed.taken_actions.filter((item): item is string => typeof item === "string");
  }
  return info;
}

export const chatApi = {
  listConversations: async (): Promise<Conversation[]> => {
    const response = await api.get<{ conversations: Conversation[] }>("/chats");
    return response.data.conversations;
  },

  createConversation: async (body: ConversationCreate = {}): Promise<Conversation> => {
    const response = await api.post<Conversation>("/chats", body);
    return response.data;
  },

  getConversation: async (id: string): Promise<ConversationDetail> => {
    const response = await api.get<ConversationDetail>(`/chats/${id}`);
    return response.data;
  },

  updateConversation: async (id: string, body: ConversationUpdate): Promise<Conversation> => {
    const response = await api.put<Conversation>(`/chats/${id}`, body);
    return response.data;
  },

  deleteConversation: async (id: string): Promise<void> => {
    await api.delete(`/chats/${id}`);
  },

  clearConversations: async (): Promise<void> => {
    await api.delete("/chats");
  },

  sendMessage: async (
    id: string,
    content: string,
    credentialId: string,
    model: string,
    attachments: FileAttachmentPayload[],
    editMessageId: string | null = null,
  ): Promise<SendMessageResponse> => {
    const response = await api.post<SendMessageResponse>(`/chats/${id}/messages`, {
      content,
      credential_id: credentialId,
      model,
      allow_build: true,
      browser_approval: true,
      browser_input: true,
      ...(attachments.length > 0 ? { attachments } : {}),
      // Edit and resend: the server removes this message and everything after it first.
      ...(editMessageId ? { edit_message_id: editMessageId } : {}),
    });
    return response.data;
  },

  /** Answer the latest message again; the earlier answer stays as a version of the reply. */
  regenerateReply: async (
    conversationId: string,
    messageId: string,
    credentialId: string,
    model: string,
  ): Promise<ReplyRegenerateResponse> => {
    const response = await api.post<ReplyRegenerateResponse>(
      `/chats/${conversationId}/messages/${messageId}/regenerate`,
      { credential_id: credentialId, model, allow_build: true, browser_approval: true, browser_input: true },
    );
    return response.data;
  },

  /** Show another version of the latest reply; the next message continues from it. */
  selectReplyVersion: async (
    conversationId: string,
    messageId: string,
    version: number,
  ): Promise<Message> => {
    const response = await api.put<Message>(
      `/chats/${conversationId}/messages/${messageId}/version`,
      { version },
    );
    return response.data;
  },

  /** The message the user is likely to send next, for the composer's grey text. */
  suggestNextPrompt: async (
    conversationId: string,
    credentialId: string,
    model: string,
    signal?: AbortSignal,
  ): Promise<NextPromptResponse> => {
    const response = await api.post<NextPromptResponse>(
      `/chats/${conversationId}/suggestion`,
      { credential_id: credentialId, model },
      { signal },
    );
    return response.data;
  },

  updateQueuedMessage: async (
    conversationId: string,
    itemId: string,
    content: string,
  ): Promise<QueuedMessage> => {
    const response = await api.patch<QueuedMessage>(
      `/chats/${conversationId}/queue/${itemId}`,
      { content },
    );
    return response.data;
  },

  deleteQueuedMessage: async (conversationId: string, itemId: string): Promise<void> => {
    await api.delete(`/chats/${conversationId}/queue/${itemId}`);
  },

  sendQueuedMessageNow: async (conversationId: string, itemId: string): Promise<void> => {
    await api.post(`/chats/${conversationId}/queue/${itemId}/send-now`);
  },

  /** Where the newest picture of a `browse_web` run is, for an `<img>`; the session cookie opens it. */
  browserFrameUrl: (id: string, runId: string): string =>
    `${API_URL}/api/chats/${encodeURIComponent(id)}/browser/${encodeURIComponent(runId)}/frame`,

  /** Answer a browser that waits for its user. */
  decideBrowserSend: async (id: string, decision: BrowserDecision): Promise<void> => {
    await api.post(`/chats/${id}/browser/${decision.runId}/decision`, decisionBody(decision));
  },

  /** Let a running browser send forms and press buttons without asking, or ask again. */
  setBrowserAutoApprove: async (id: string, runId: string, enabled: boolean): Promise<void> => {
    await api.put(`/chats/${id}/browser/${runId}/auto-approve`, { enabled });
  },

  cancelStream: async (id: string): Promise<void> => {
    await api.post(`/chats/${id}/cancel`);
  },

  subscribeStream: async (
    id: string,
    onChunk: (payload: { text: string; messageId?: string }) => void,
    onDone: () => void,
    onError: (msg: string) => void,
    onToolStart?: (payload: { id: string; name: string; label: string; args: Record<string, unknown>; messageId?: string }) => void,
    onToolEnd?: (payload: { id: string; response_summary: string; elapsed_ms: number; status: ToolCallTerminalStatus; messageId?: string }) => void,
    onToolOutput?: (images: string[]) => void,
    onTitle?: (title: string) => void,
    onWorkflowCreated?: (workflow: WorkflowPreview, messageId?: string) => void,
    onCompressed?: (payload: { messages_compressed: number; tokens_before: number; tokens_after: number; elapsed_ms: number; messageId?: string }) => void,
    onContext?: (payload: ContextUsage) => void,
    onAssistantDone?: (payload: { messageId?: string; pausedForClarification: boolean; cancelled: boolean; createdAt?: string; reply: ReplyVersionInfo }) => void,
    onQueuedMessageCreated?: (queuedMessage: QueuedMessage) => void,
    onQueuedMessageUpdated?: (queuedMessage: QueuedMessage) => void,
    onQueuedMessageDeleted?: (queuedMessageId: string) => void,
    onQueueCleared?: () => void,
    onQueuedMessageStarted?: (payload: { queuedMessageId: string; userMessage: Message }) => void,
    onEvalSuiteSaved?: (suite: EvalSuitePreview, messageId?: string) => void,
    signal?: AbortSignal,
    onLive?: (event: ChatLiveEvent) => void,
    onWidgetChange?: (change: ChatWidgetChange) => void,
    onOpen?: () => void,
  ): Promise<void> => {
    const base = import.meta.env.VITE_API_URL || "";
    const url = `${base}/api/chats/${id}/stream`;
    const response = await fetch(url, {
      method: "GET",
      credentials: "include",
      headers: { Accept: "text/event-stream" },
      signal,
    });
    if (isProxyFailure(response.status)) throw new StreamLostError();
    if (!response.ok || !response.body) {
      onError(`HTTP ${response.status}`);
      return;
    }
    onOpen?.();
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let reading = true;
    let yieldCounter = 0;
    while (reading) {
      const { done, value } = await readPart(reader);
      // The server ends a stream with `done` or `error`; without one, the connection was cut.
      if (done) throw new StreamLostError();
      buffer += decoder.decode(value, { stream: true });
      yieldCounter++;
      if (yieldCounter % 20 === 0) {
        await new Promise<void>((r) => setTimeout(r, 0));
      }
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";
      for (const line of lines) {
        if (!line.startsWith("data: ")) continue;
        try {
          const parsed = JSON.parse(line.slice(6));
          const messageId = typeof parsed.message_id === "string" ? parsed.message_id : undefined;
          if (parsed.type === "content") {
            onChunk({
              text: typeof parsed.text === "string" ? parsed.text : "",
              messageId,
            });
          }
          else if (parsed.type === "done") { onDone(); reading = false; break; }
          else if (parsed.type === "draft" && typeof parsed.text === "string") {
            onLive?.({ type: "draft", round: Number(parsed.round) || 0, text: parsed.text });
          }
          else if (parsed.type === "progress" && typeof parsed.message === "string") {
            onLive?.({ type: "progress", round: Number(parsed.round) || 0, message: parsed.message });
          }
          else if (parsed.type === "recovered") {
            onLive?.({ type: "recovered" });
          }
          else if (
            parsed.type === "tool_progress" &&
            typeof parsed.id === "string" &&
            typeof parsed.message === "string"
          ) {
            onLive?.({ type: "tool_progress", id: parsed.id, message: parsed.message });
          }
          else if (typeof parsed.type === "string" && parsed.type.startsWith("browser_")) {
            const event = parseBrowserEvent(parsed);
            if (event) onLive?.(event);
          }
          else if (parsed.type === "assistant_done") {
            onAssistantDone?.({
              messageId,
              pausedForClarification: parsed.paused_for_clarification === true,
              cancelled: parsed.cancelled === true,
              createdAt: typeof parsed.created_at === "string" ? parsed.created_at : undefined,
              reply: replyVersionInfo(parsed),
            });
          }
          else if (parsed.type === "error") {
            let message = "Dashboard chat failed";
            if (typeof parsed.text === "string") {
              message = parsed.text;
            } else if (typeof parsed.message === "string") {
              message = parsed.message;
            }
            onError(message);
            reading = false;
            break;
          }
          else if (parsed.type === "tool_start" && typeof parsed.id === "string") {
            onToolStart?.({
              id: parsed.id,
              name: typeof parsed.name === "string" ? parsed.name : "",
              label: typeof parsed.label === "string" ? parsed.label : "",
              args: (parsed.args && typeof parsed.args === "object") ? parsed.args : {},
              messageId,
            });
          } else if (parsed.type === "tool_end" && typeof parsed.id === "string") {
            onToolEnd?.({
              id: parsed.id,
              response_summary:
                typeof parsed.response_summary === "string" ? parsed.response_summary : "",
              elapsed_ms: typeof parsed.elapsed_ms === "number" ? parsed.elapsed_ms : 0,
              status: parseToolCallTerminalStatus(parsed.status),
              messageId,
            });
          } else if (parsed.type === "compressed") {
            onCompressed?.({
              messages_compressed:
                typeof parsed.messages_compressed === "number" ? parsed.messages_compressed : 0,
              tokens_before:
                typeof parsed.tokens_before === "number" ? parsed.tokens_before : 0,
              tokens_after:
                typeof parsed.tokens_after === "number" ? parsed.tokens_after : 0,
              elapsed_ms: typeof parsed.elapsed_ms === "number" ? parsed.elapsed_ms : 0,
              messageId,
            });
          } else if (parsed.type === "context") {
            onContext?.({
              used: typeof parsed.used === "number" ? parsed.used : 0,
              limit: typeof parsed.limit === "number" ? parsed.limit : 0,
              breakdown: parsed.breakdown ?? {
                system: 0, workflows: 0,
                user_rules: 0, history: 0, attachment: 0,
              },
            });
          } else if (
            parsed.type === "tool_output" &&
            Array.isArray(parsed.images) &&
            parsed.images.length > 0
          ) {
            onToolOutput?.(parsed.images);
          } else if (parsed.type === "title" && typeof parsed.title === "string") {
            onTitle?.(parsed.title);
          } else if (
            parsed.type === "workflow_created" &&
            typeof parsed.workflow_id === "string" &&
            typeof parsed.workflow_name === "string" &&
            typeof parsed.workflow_url === "string" &&
            Array.isArray(parsed.nodes) &&
            Array.isArray(parsed.edges)
          ) {
            onWorkflowCreated?.({
              id: parsed.workflow_id,
              name: parsed.workflow_name,
              description: typeof parsed.workflow_description === "string"
                ? parsed.workflow_description
                : null,
              url: parsed.workflow_url,
              nodes: parsed.nodes,
              edges: parsed.edges,
            }, messageId);
          } else if (parsed.type === "eval_suite_saved") {
            const suite = parseEvalSuiteSaved(parsed);
            if (suite) onEvalSuiteSaved?.(suite, messageId);
          } else if (parsed.type === "dashboard") {
            const change = parseChatWidgetChange(parsed);
            if (change) onWidgetChange?.(change);
          } else if (parsed.type === "queued_message_created" && parsed.queued_message) {
            onQueuedMessageCreated?.(parsed.queued_message as QueuedMessage);
          } else if (parsed.type === "queued_message_updated" && parsed.queued_message) {
            onQueuedMessageUpdated?.(parsed.queued_message as QueuedMessage);
          } else if (
            parsed.type === "queued_message_deleted" &&
            typeof parsed.queued_message_id === "string"
          ) {
            onQueuedMessageDeleted?.(parsed.queued_message_id);
          } else if (parsed.type === "queue_cleared") {
            onQueueCleared?.();
          } else if (
            parsed.type === "queued_message_started" &&
            typeof parsed.queued_message_id === "string" &&
            parsed.user_message
          ) {
            onQueuedMessageStarted?.({
              queuedMessageId: parsed.queued_message_id,
              userMessage: parsed.user_message as Message,
            });
          }
        } catch {
          // ignore malformed lines
        }
      }
    }
  },

  markConversationRead: async (id: string): Promise<void> => {
    await api.patch(`/chats/${id}/read`);
  },

  getQuickPrompts: async (): Promise<string[]> => {
    const response = await api.get<{ prompts: string[] }>("/chats/quick-prompts");
    return response.data.prompts;
  },

  saveQuickPrompts: async (prompts: string[]): Promise<string[]> => {
    const response = await api.put<{ prompts: string[] }>("/chats/quick-prompts", { prompts });
    return response.data.prompts;
  },

  getContextSummary: async (
    conversationId: string,
    credentialId: string,
    model: string,
  ): Promise<ContextUsage> => {
    const response = await api.get<ContextUsage>(
      `/chats/${conversationId}/context-summary`,
      { params: { credential_id: credentialId, model } },
    );
    return response.data;
  },
};

export const codeApi = {
  format: async (code: string): Promise<string> => {
    const response = await api.post<{ formatted: string }>("/code/format", {
      code,
    });
    return response.data.formatted;
  },
};

export const expressionApi = {
  evaluate: async (
    request: ExpressionEvaluateRequest,
  ): Promise<ExpressionEvaluateResponse> => {
    const response = await api.post<ExpressionEvaluateResponse>(
      "/expressions/evaluate",
      request,
    );
    return response.data;
  },

  previewCompletions: async (
    request: ExpressionCompletionPreviewRequest,
  ): Promise<ExpressionCompletionPreviewResponse> => {
    const response = await api.post<ExpressionCompletionPreviewResponse>(
      "/expressions/completion-previews",
      request,
    );
    return response.data;
  },

  generate: async (
    request: ExpressionGenerateRequest,
  ): Promise<ExpressionGenerateResponse> => {
    return await postResultStream<ExpressionGenerateResponse>(
      api,
      "/expressions/generate",
      request,
    );
  },
};

export interface DecisionQuestionsGenerateRequest {
  prompt: string;
  credential_id: string;
  model: string;
  existing_question_ids?: string[];
  state_sample?: string;
  image_names?: string[];
}

export const decisionsApi = {
  generateQuestions: async (
    request: DecisionQuestionsGenerateRequest,
  ): Promise<DecisionQuestionsSuggestion> => {
    return await postResultStream<DecisionQuestionsSuggestion>(
      api,
      "/decisions/generate-questions",
      request,
    );
  },
};

export default api;

export const alertsApi = {
  list: async (filters: AlertListFilters = {}): Promise<AlertListResponse> => {
    const response = await api.get<AlertListResponse>("/alerts", { params: filters });
    return response.data;
  },

  get: async (alertId: string): Promise<Alert> => {
    const response = await api.get<Alert>(`/alerts/${alertId}`);
    return response.data;
  },

  create: async (payload: AlertPayload): Promise<Alert> => {
    const response = await api.post<Alert>("/alerts", payload);
    return response.data;
  },

  update: async (alertId: string, payload: AlertUpdatePayload): Promise<Alert> => {
    const response = await api.patch<Alert>(`/alerts/${alertId}`, payload);
    return response.data;
  },

  remove: async (alertId: string): Promise<void> => {
    await api.delete(`/alerts/${alertId}`);
  },

  /** Evaluate a saved alert right now. Does not fire and writes no event. */
  test: async (alertId: string): Promise<AlertPreview> => {
    const response = await api.post<AlertPreview>(`/alerts/${alertId}/test`);
    return response.data;
  },

  /** Backtest an unsaved condition. Powers the wizard's Review step. */
  preview: async (payload: AlertPreviewRequest): Promise<AlertPreview> => {
    const response = await api.post<AlertPreview>("/alerts/preview", payload);
    return response.data;
  },

  listEvents: async (
    alertId: string,
    params: { limit?: number; offset?: number } = {},
  ): Promise<AlertEventListResponse> => {
    const response = await api.get<AlertEventListResponse>(`/alerts/${alertId}/events`, { params });
    return response.data;
  },

  listAllEvents: async (
    params: {
      unacknowledged?: boolean;
      time_range?: AlertEventTimeRange;
      limit?: number;
      offset?: number;
    } = {},
  ): Promise<AlertEventListResponse> => {
    const response = await api.get<AlertEventListResponse>("/alerts/events", { params });
    return response.data;
  },

  acknowledgeEvent: async (eventId: string): Promise<AlertEvent> => {
    const response = await api.post<AlertEvent>(`/alerts/events/${eventId}/acknowledge`);
    return response.data;
  },

  draft: async (payload: AlertDraftRequest): Promise<AlertDraftResponse> => {
    return await postResultStream<AlertDraftResponse>(api, "/alerts/ai-draft", payload);
  },

  listShares: async (alertId: string): Promise<AlertShareEntry[]> => {
    const response = await api.get<AlertShareEntry[]>(`/alerts/${alertId}/shares`);
    return response.data;
  },

  addShare: async (alertId: string, userEmail: string): Promise<AlertShareEntry> => {
    const response = await api.post<AlertShareEntry>(`/alerts/${alertId}/shares`, {
      user_email: userEmail,
    });
    return response.data;
  },

  removeShare: async (alertId: string, userId: string): Promise<void> => {
    await api.delete(`/alerts/${alertId}/shares/${userId}`);
  },

  listTeamShares: async (alertId: string): Promise<AlertTeamShareEntry[]> => {
    const response = await api.get<AlertTeamShareEntry[]>(`/alerts/${alertId}/team-shares`);
    return response.data;
  },

  addTeamShare: async (alertId: string, teamId: string): Promise<AlertTeamShareEntry> => {
    const response = await api.post<AlertTeamShareEntry>(`/alerts/${alertId}/team-shares`, {
      team_id: teamId,
    });
    return response.data;
  },

  removeTeamShare: async (alertId: string, teamId: string): Promise<void> => {
    await api.delete(`/alerts/${alertId}/team-shares/${teamId}`);
  },
};

// ---------- Credential setup (MCP credential forms) ----------

import type { CredentialSetupRequest } from "@/types/credentialSetup";

export const credentialSetupApi = {
  get: async (requestId: string): Promise<CredentialSetupRequest> => {
    const response = await api.get<CredentialSetupRequest>(`/credential-setup/${requestId}`);
    return response.data;
  },

  complete: async (requestId: string, credentialId: string): Promise<CredentialSetupRequest> => {
    const response = await api.post<CredentialSetupRequest>(
      `/credential-setup/${requestId}/complete`,
      { credential_id: credentialId },
    );
    return response.data;
  },

  decline: async (requestId: string): Promise<CredentialSetupRequest> => {
    const response = await api.post<CredentialSetupRequest>(
      `/credential-setup/${requestId}/decline`,
    );
    return response.data;
  },
};

// ---------- Gmail pickers (Gmail Trigger form) ----------

import type { GmailAddress, GmailLabel } from "@/types/gmail";

export const gmailApi = {
  listLabels: async (credentialId: string): Promise<GmailLabel[]> => {
    const response = await api.get<{ labels: GmailLabel[] }>(`/gmail/${credentialId}/labels`);
    return response.data.labels;
  },

  listAddresses: async (credentialId: string): Promise<GmailAddress[]> => {
    const response = await api.get<{ addresses: GmailAddress[] }>(
      `/gmail/${credentialId}/addresses`,
    );
    return response.data.addresses;
  },
};

// ---------- Slack pickers (Slack Trigger form) ----------

import type { SlackChannel } from "@/types/slack";

export const slackApi = {
  listChannels: async (credentialId: string): Promise<SlackChannel[]> => {
    const response = await api.get<{ channels: SlackChannel[] }>(
      `/slack/bot/${credentialId}/channels`,
    );
    return response.data.channels;
  },
};

// ---------- Outlook pickers (Outlook Trigger form) ----------

import type { OutlookAddress, OutlookFolder } from "@/types/outlook";

export const outlookApi = {
  listFolders: async (credentialId: string): Promise<OutlookFolder[]> => {
    const response = await api.get<{ folders: OutlookFolder[] }>(
      `/outlook/${credentialId}/folders`,
    );
    return response.data.folders;
  },

  listAddresses: async (credentialId: string): Promise<OutlookAddress[]> => {
    const response = await api.get<{ addresses: OutlookAddress[] }>(
      `/outlook/${credentialId}/addresses`,
    );
    return response.data.addresses;
  },
};
