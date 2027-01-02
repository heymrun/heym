import type { StatusTone } from "@/types/dashboard";
import type { ReviewQuestion } from "@/types/review";

/** Share this agent node's persistent memory graph with another agent (runtime prompt + optional write extraction). */
export interface AgentMemoryShareEntry {
  /** Workflow that contains the peer agent node (may differ from this node's workflow). */
  peerWorkflowId: string;
  peerCanvasNodeId: string;
  permission: "read" | "write";
}

export type WorkflowAuthType = "anonymous" | "jwt" | "header_auth";
export type WebhookBodyMode = "legacy" | "generic";

export interface SseNodeConfig {
  send_start: boolean;
  start_message: string | null;
}

export interface Workflow {
  id: string;
  name: string;
  description: string | null;
  kind?: string;
  /** The signed-in user's folder for this workflow; null at the top level. */
  folder_id?: string | null;
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
  auth_type: WorkflowAuthType;
  auth_header_key: string | null;
  /** What the signed-in user may do. Absent on older payloads; treat as "write". */
  permission?: WorkflowSharePermission;
  /** Owner-only. Null for direct and team collaborators even when a secret is set. */
  auth_header_value: string | null;
  auth_header_value_set: boolean;
  webhook_body_mode: WebhookBodyMode;
  allow_anonymous: boolean;
  owner_id: string;
  cache_ttl_seconds: number | null;
  rate_limit_requests: number | null;
  rate_limit_window_seconds: number | null;
  /** The one HTTP verb this workflow accepts. Absent on older payloads; treat as POST. */
  http_method?: string;
  sse_enabled: boolean;
  sse_node_config: Record<string, SseNodeConfig>;
  auto_recover_runs: boolean;
  encrypt_run_history?: boolean;
  error_workflow_id: string | null;
  minutes_saved_per_run: number | null;
  workflow_timeout_seconds: number | null;
  /** Production runs allowed at once; null turns the limit off. */
  concurrency_limit?: number | null;
  /** Runs allowed to wait for a slot; null means no limit. */
  concurrency_max_queue?: number | null;
  /** Seconds a run may wait before it expires; null means no expiry. */
  concurrency_max_wait_seconds?: number | null;
  /** Display name of the workflow owner; null when it cannot be resolved. */
  owner_name?: string | null;
  portal_enabled?: boolean;
  portal_slug?: string | null;
  created_at: string;
  updated_at: string;
}

/**
 * How a workflow starts, derived by the backend from its nodes and, for workflows with no
 * trigger node, from the trigger source of their most recent run.
 */
export type WorkflowTriggerStatus =
  | "scheduled"
  | "listening"
  | "paused"
  | "manual"
  | "api"
  | "subWorkflow"
  | "portal"
  | "web";

/** Trigger status plus the two states only the client knows about. */
export type WorkflowRowStatus = WorkflowTriggerStatus | "running" | "removeScheduled";

export interface WorkflowListItem {
  id: string;
  name: string;
  description: string | null;
  folder_id: string | null;
  first_node_type: NodeType | null;
  trigger_status: WorkflowTriggerStatus;
  scheduled_for_deletion: string | null;
  owner_email?: string | null;
  /** Sent by the workflow list only. */
  is_owner?: boolean | null;
  created_at: string;
  updated_at: string;
}

export interface Folder {
  id: string;
  name: string;
  description?: string | null;
  parent_id: string | null;
  icon?: string | null;
  owner_id: string;
  created_at: string;
  updated_at: string;
}

export interface FolderWithContents extends Folder {
  children: Folder[];
  workflows: WorkflowListItem[];
}

export interface FolderTree {
  id: string;
  name: string;
  description?: string | null;
  parent_id: string | null;
  icon?: string | null;
  children: FolderTree[];
  workflows: WorkflowListItem[];
  /** Client-only grouping. These folders are not stored and accept no folder actions. */
  virtual?: boolean;
}

export interface WorkflowNode {
  id: string;
  type: NodeType;
  position: { x: number; y: number };
  data: NodeData;
}

export type StickyNoteColor = "yellow" | "sky" | "emerald" | "rose" | "violet" | "zinc";

export interface WorkflowEdge {
  id: string;
  source: string;
  target: string;
  sourceHandle?: string;
  targetHandle?: string;
}

export interface AgentTool {
  name: string;
  description: string;
  parameters: string;
  code: string;
}

export type MCPTransportType = "stdio" | "sse" | "streamable_http";
export type AgentSkillFileEncoding = "text" | "base64";

export interface AgentMCPConnection {
  id: string;
  transport: MCPTransportType;
  label?: string;
  timeoutSeconds: number;
  command?: string;
  args?: string[] | string;
  env?: Record<string, string> | string;
  url?: string;
  headers?: Record<string, string> | string;
  auth?: "oauth";
  oauthCredentialId?: string;
}

export interface AgentSkillFile {
  path: string;
  content: string;
  encoding?: AgentSkillFileEncoding;
  mimeType?: string;
}

export interface AgentSkill {
  id: string;
  name: string;
  content: string;
  files?: AgentSkillFile[];
  timeoutSeconds?: number;
  driveFilesEnabled?: boolean;
}

/** Changes a Google Drive or Google Sheets trigger can start a run for. */
export type GoogleTriggerEvent = "created" | "updated" | "deleted";

export type GmailMailbox =
  | "inbox"
  | "primary"
  | "social"
  | "promotions"
  | "updates"
  | "forums"
  | "important"
  | "starred"
  | "sent"
  | "all"
  | "label";

export type GmailAfterAction = "none" | "markRead" | "archive" | "markReadAndArchive" | "trash";

export type OutlookMailbox =
  | "inbox"
  | "focused"
  | "other"
  | "important"
  | "sent"
  | "all"
  | "folder";

export type OutlookAfterAction = "none" | "markRead" | "archive" | "markReadAndArchive" | "delete";

export type NodeType =
  | "textInput"
  | "cron"
  | "telegramTrigger"
  | "websocketTrigger"
  | "fileUploadTrigger"
  | "llm"
  | "agent"
  | "codex"
  | "opencodeGo"
  | "condition"
  | "switch"
  | "execute"
  | "output"
  | "wait"
  | "http"
  | "websocketSend"
  | "sticky"
  | "merge"
  | "set"
  | "converter"
  | "code"
  | "jsonOutputMapper"
  | "htmlOutputMapper"
  | "telegram"
  | "slack"
  | "approval"
  | "discord"
  | "sendEmail"
  | "gmailSend"
  | "outlookSend"
  | "errorHandler"
  | "variable"
  | "loop"
  | "disableNode"
  | "enableNode"
  | "redis"
  | "rag"
  | "decision"
  | "grist"
  | "github"
  | "jira"
  | "linear"
  | "googleSheets"
  | "googleDrive"
  | "googleMeet"
  | "outlookCalendar"
  | "googleDriveTrigger"
  | "googleSheetsTrigger"
  | "bigquery"
  | "supabase"
  | "clickhouse"
  | "notion"
  | "sentry"
  | "throwError"
  | "rabbitmq"
  | "imapTrigger"
  | "gmailTrigger"
  | "outlookTrigger"
  | "heym"
  | "heymTrigger"
  | "crawler"
  | "consoleLog"
  | "playwright"
  | "dataTable"
  | "drive"
  | "s3"
  | "slackTrigger"
  | "discordTrigger"
  | "mcpCall"
  | "chartOutput"
  | "plugin"
  | "pluginTrigger";

export interface PluginFieldDef {
  key: string;
  label: string;
  type: "string" | "number" | "boolean" | "select";
  required?: boolean;
  secret?: boolean;
  default?: string | number | boolean | null;
  options?: { label: string; value: string }[];
  dynamic?: boolean;
  expression?: boolean;
}

export interface PluginNodeSummary {
  key: string;
  name: string;
  kind: "action" | "trigger";
  description: string;
  fields: PluginFieldDef[];
  dsl_hint?: string;
  doc_slug?: string;
  has_icon?: boolean;
}

export interface PluginSummary {
  id: string;
  name: string;
  version: string;
  kind: string;
  description: string;
  enabled: boolean;
  nodes: PluginNodeSummary[];
  has_icon?: boolean;
}

export type VariableType =
  | "string"
  | "number"
  | "boolean"
  | "object"
  | "array"
  | "auto";

export interface OutputSchemaField {
  key: string;
  value: string;
}

export interface MappingField {
  key: string;
  value: string;
}

export interface InputField {
  key: string;
  defaultValue?: string;
}

export interface ExecuteInputMapping {
  key: string;
  value: string;
}

export type ReasoningEffort = "none" | "low" | "medium" | "high" | "xhigh" | "max";

export type CodexReasoningEffort = "low" | "medium" | "high" | "xhigh" | "max" | "ultra";

export type GuardrailCategory =
  | "violence"
  | "hate_speech"
  | "sexual_content"
  | "nsfw"
  | "self_harm"
  | "harassment"
  | "illegal_activity"
  | "political_extremism"
  | "spam_phishing"
  | "personal_data"
  | "prompt_injection";

export type GuardrailSeverity = "low" | "medium" | "high";

export type LLMOutputType = "text" | "image";

export type RedisOperation = "set" | "get" | "hasKey" | "deleteKey";

export type RagOperation = "insert" | "upsert" | "delete" | "search";

export type GristOperation =
  | "getRecord"
  | "getRecords"
  | "createRecord"
  | "createRecords"
  | "updateRecord"
  | "updateRecords"
  | "deleteRecord"
  | "listTables"
  | "listColumns";

export type DataTableOperation =
  | "find"
  | "getAll"
  | "count"
  | "getById"
  | "insert"
  | "update"
  | "remove"
  | "upsert";

export type ClickHouseOperation =
  | "query"
  | "find"
  | "getAll"
  | "count"
  | "getById"
  | "insert"
  | "update"
  | "remove"
  | "upsert";

export type CrawlerMode = "basic" | "extract";
export type WebSocketTriggerEventName = "onMessage" | "onConnected" | "onClosed";

export interface CrawlerSelector {
  name: string;
  selector: string;
  attributes?: string[];
}

export type PlaywrightStepAction =
  | "navigate"
  | "refresh"
  | "click"
  | "type"
  | "fill"
  | "wait"
  | "screenshot"
  | "getText"
  | "getAttribute"
  | "getHTML"
  | "getVisibleTextOnPage"
  | "hover"
  | "selectOption"
  | "scrollDown"
  | "scrollUp"
  | "aiStep";

export interface PlaywrightStep {
  action: PlaywrightStepAction;
  /** Deactivated steps stay in the list but are skipped when the node runs. */
  disabled?: boolean;
  selector?: string;
  url?: string;
  text?: string;
  value?: string;
  attribute?: string;
  timeout?: number;
  outputKey?: string;
  /** Pixels to scroll (scrollDown/scrollUp). Default 300. */
  amount?: number;
  /** AI step: instructions for LLM to generate actions from page HTML */
  instructions?: string;
  /** AI step: credential for LLM API */
  credentialId?: string;
  /** AI step: model for LLM */
  model?: string;
  /** AI step: log generated steps to console */
  logStepsToConsole?: boolean;
  /** AI step: save generated steps for future usages */
  saveStepsForFuture?: boolean;
  /** AI step: if saved selector fails 2x, ask LLM for text/role-based alternative */
  autoHealMode?: boolean;
  /** AI step: cached steps from previous run (used when saveStepsForFuture, avoids LLM call) */
  savedSteps?: {
    action: string;
    selector?: string;
    text?: string;
    value?: string;
    timeout?: number;
    amount?: number;
  }[];
  /** AI step: send screenshot to LLM (helps with dynamic/visual elements) */
  sendScreenshot?: boolean;
  /** AI step: timeout in ms for LLM API call (default 120000) */
  aiStepTimeout?: number;
}

export interface DecisionQuestionOption {
  key: string;
  description: string;
}

/**
 * One question sent to a decision model. Kept as a flat record rather than a
 * discriminated union so switching `type` preserves what the user already typed.
 * A box locates something in an image and uses `instructions` only.
 */
export interface DecisionQuestion {
  id: string;
  type: "noul" | "choice" | "score" | "box";
  instructions: string;
  /** noul: what a yes means */
  criteriaTrue?: string;
  /** noul: what a no means */
  criteriaFalse?: string;
  /** choice: the options to pick between */
  options?: DecisionQuestionOption[];
  /** score: ordered levels, lowest first */
  levels?: string[];
}

/** One image a decision node sends, placed in the state under `name`. */
export interface DecisionImage {
  /** State key; questions refer to the image by this name in backticks. */
  name: string;
  /** Expression resolving to an http(s) URL, a data:image/... URL or plain base64. */
  source: string;
}

export interface DecisionQuestionsSuggestion {
  state: string | null;
  questions: DecisionQuestion[];
}

/** A Slack button a person can press; its value is what the step outputs. */
export interface SlackButton {
  label: string;
  value: string;
  style: "" | "primary" | "danger";
}

/** One field of a Slack or approval form. Options are comma separated for select fields. */
export interface SlackFormField {
  label: string;
  name: string;
  type: "text" | "multiline" | "number" | "email" | "date" | "select";
  required: boolean;
  options: string;
}

export interface NodeData {
  label: string;
  value?: string;
  inputFields?: InputField[];
  /** Plugin node: id of the installed plugin package this node maps to. */
  pluginId?: string;
  /** Plugin node: key of the node within the plugin package. */
  pluginNodeKey?: string;
  /** Plugin node: per-field configuration values keyed by manifest field key. */
  config?: Record<string, unknown>;
  model?: string;
  temperature?: number;
  maxTokens?: number;
  condition?: string;
  expression?: string;
  cases?: string[];
  executeTargets?: string[];
  executeInput?: string;
  executeWorkflowId?: string;
  executeInputMappings?: ExecuteInputMapping[];
  executeDoNotWait?: boolean;
  targetWorkflowInputFields?: InputField[];
  targetWorkflowName?: string;
  message?: string;
  chatId?: string;
  username?: string;
  avatarUrl?: string;
  /** slack with a Slack Bot credential: the operation and its fields. */
  slackOperation?: string;
  slackChannel?: string;
  slackUser?: string;
  slackThreadTs?: string;
  slackMessageTs?: string;
  slackBroadcast?: boolean;
  /** slack: post with another name and logo (an image address or an emoji) than the app's. */
  slackSendAs?: boolean;
  slackSenderName?: string;
  slackSenderIcon?: string;
  slackButtons?: SlackButton[];
  slackFormTitle?: string;
  slackSubmitLabel?: string;
  slackFormFields?: SlackFormField[];
  slackAllowedUsers?: string;
  slackOutcomeStatus?: string;
  slackOutcomeTitle?: string;
  slackEmoji?: string;
  slackLimit?: string;
  /** slack downloadFile: a message, a link, a file id or a list; sendFile: Drive files. */
  slackFile?: string;
  slackUploadFile?: string;
  /** approval: what is asked; `message` is the question, `approvalDraft` the text to approve. */
  approvalKind?: "approval" | "choice" | "form";
  approvalDraft?: string;
  approvalOptions?: SlackButton[];
  approvalFields?: SlackFormField[];
  /** approval: email addresses of the only people who may answer; empty lets everyone answer. */
  approvalDeciders?: string;
  /** approval: the AI step that writes again on a change request; "none" offers no changes. */
  approvalRevisedBy?: string;
  /** approval: hours until the reminder (0 for none) and until the run ends without an answer. */
  approvalRemindHours?: number;
  approvalCloseHours?: number;
  /** slackTrigger: which events start a run (default all) and the channel for `channel`. */
  slackEventScope?: string;
  slackEventChannel?: string;
  /** slackTrigger: the only channels `mentions` starts in, comma separated; empty means all. */
  slackMentionChannels?: string;
  /** slackTrigger: only messages that carry files start a run. */
  slackEventFilesOnly?: boolean;
  duration?: number;
  cronExpression?: string;
  pollIntervalMinutes?: number;
  /** imapTrigger: save each attachment of the email to the owner's Heym Drive during the run. */
  imapDownloadAttachments?: boolean;
  /** gmailTrigger: which mail starts a run (inbox, a tab, a system mailbox, all mail or a label). */
  gmailMailbox?: GmailMailbox;
  /** gmailTrigger: Gmail label id when gmailMailbox is "label"; gmailLabelName is its display name. */
  gmailLabelId?: string;
  gmailLabelName?: string;
  /** gmailTrigger: only email sent or delivered to one of these addresses starts a run. */
  gmailAliases?: string[];
  /** gmailTrigger: save each attachment of the email to the owner's Heym Drive during the run. */
  gmailDownloadAttachments?: boolean;
  /** gmailTrigger: what Heym does to the email once its run has started. */
  gmailAfterAction?: GmailAfterAction;
  /** outlookTrigger: which mail starts a run (inbox, Focused or Other, a system mailbox or a folder). */
  outlookMailbox?: OutlookMailbox;
  /** outlookTrigger: Graph folder id when outlookMailbox is "folder"; outlookFolderName is its path. */
  outlookFolderId?: string;
  outlookFolderName?: string;
  /** outlookTrigger: only flagged email starts a run, once when it is flagged. */
  outlookFlaggedOnly?: boolean;
  /** outlookTrigger: only email sent or delivered to one of these addresses starts a run. */
  outlookAliases?: string[];
  /** outlookTrigger: save each attachment of the email to the owner's Heym Drive during the run. */
  outlookDownloadAttachments?: boolean;
  /** outlookTrigger: what Heym does to the email once its run has started. */
  outlookAfterAction?: OutlookAfterAction;
  /** heymTrigger: platform events to subscribe to; empty means every event. */
  eventNames?: string[];
  /** heym: which Heym read to perform. */
  heymOperation?: string;
  heymWorkflowId?: string;
  heymBoardId?: string;
  heymBoardColumnId?: string;
  heymBoardCardId?: string;
  heymLimit?: string;
  heymStatus?: string;
  heymSinceDays?: string;
  /** heym sendChatMessage: the message sent to Heym Chat. */
  heymChatMessage?: string;
  /** heym sendChatMessage: run in a temporary conversation that is deleted afterwards. */
  heymChatNoHistory?: boolean;
  /** heym sendChatMessage: write into the conversation in heymChatConversationId. */
  heymChatContinue?: boolean;
  heymChatConversationId?: string;
  /** heym sendChatMessage: return as soon as the message is accepted. */
  heymChatFireAndForget?: boolean;
  ttlMinutes?: number;
  maxSizeMb?: number;
  allowedTypes?: string;
  curl?: string;
  websocketUrl?: string;
  websocketHeaders?: string;
  websocketSubprotocols?: string;
  websocketMessage?: string;
  websocketTriggerEvents?: WebSocketTriggerEventName[];
  note?: string;
  stickyTitle?: string;
  stickyColor?: StickyNoteColor;
  stickyWidth?: number;
  stickyHeight?: number;
  status?: string;
  active?: boolean;
  allowDownstream?: boolean;
  outputSchema?: OutputSchemaField[];
  inputCount?: number;
  mappings?: MappingField[];
  /** htmlOutputMapper page, or a chartOutput `html` widget: a template with $node.field spans filled in. */
  html?: string;
  statusCode?: number;
  contentType?: string;
  conversion?: string;
  source?: string;
  delimiter?: string;
  hasHeader?: boolean;
  includeHeader?: boolean;
  trimValues?: boolean;
  converterColumns?: string;
  converterFileId?: string;
  converterTargetFormat?: string;
  codeSource?: string;
  codeRequirements?: string;
  codeParameters?: string;
  codeAllowNetwork?: boolean;
  /** Drive files mounted read-only for the run: an id, ids, or an expression resolving to them. */
  codeFiles?: string;
  ocrLanguage?: string;
  ocrLanguageCustom?: string;
  ocrEncoding?: string;
  ocrNormalizeUnicode?: boolean;
  ocrPsm?: string;
  ocrDpi?: string | number;
  ocrPageRange?: string;
  sttLanguage?: string;
  sttLanguageCustom?: string;
  ttsLanguage?: string;
  ttsVoice?: string;
  ttsFormat?: string;
  pinnedData?: Record<string, unknown> | null;
  credentialId?: string;
  githubCredentialId?: string;
  repositoryUrl?: string;
  baseBranch?: string;
  taskPrompt?: string;
  publishMode?:
    | "diff_only"
    | "draft_pr"
    | "open_pr"
    | "commit_push"
    | "direct_commit"
    | "update_existing_pr"
    | "open_or_update_pr"
    | "patch_artifact";
  branchName?: string;
  codexModel?: string;
  codexReasoningEffort?: CodexReasoningEffort;
  opencodeModel?: string;
  opencodeVariant?: string;
  systemInstruction?: string;
  userMessage?: string;
  batchModeEnabled?: boolean;
  responsesApiEnabled?: boolean;
  imageInputEnabled?: boolean;
  imageInput?: string;
  isReasoningModel?: boolean;
  reasoningEffort?: ReasoningEffort;
  batchRuntimeStatus?: "pending" | "processing" | "completed" | "failed";
  batchRuntimeRawStatus?: string;
  batchRuntimeRequestCounts?: {
    total: number;
    completed: number;
    failed: number;
  };
  jsonOutputEnabled?: boolean;
  jsonOutputSchema?: string;
  extraBodyEnabled?: boolean;
  extraBody?: string;
  hitlEnabled?: boolean;
  hitlSummary?: string;
  /** agent: email addresses of the only people who may answer its reviews. */
  hitlDeciders?: string;
  outputType?: LLMOutputType;
  tools?: AgentTool[];
  mcpConnections?: AgentMCPConnection[];
  skills?: AgentSkill[];
  isOrchestrator?: boolean;
  subAgentLabels?: string[];
  subWorkflowIds?: string[];
  subWorkflowNames?: Record<string, string>;
  /** When true, agent builds a knowledge graph from runs (async); sub-agents write to their own graph. */
  persistentMemoryEnabled?: boolean;
  /** Other agent nodes that may read (or read/write) this node's memory graph at runtime. */
  memoryShares?: AgentMemoryShareEntry[];
  isSubAgent?: boolean;
  agentProvidedFields?: string[];
  maxToolIterations?: number;
  /** Decision node: what the model should read. Expression-capable. */
  state?: string;
  /** Decision node: ordered question rows, serialised to a map at execution time. */
  questions?: DecisionQuestion[];
  /** Decision node: send the image rows with the request. */
  imagesEnabled?: boolean;
  /** Decision node: ordered image rows, each placed in the state under its name. */
  images?: DecisionImage[];
  customBodyEnabled?: boolean;
  customBody?: string;
  toolTimeoutSeconds?: number;
  /** Per-node LLM request timeout in seconds (passed to the model client). Default 60. */
  requestTimeoutSeconds?: number;
  variableName?: string;
  variableValue?: string;
  variableType?: VariableType;
  /** When true, store in Global Variable Store (persistent, $global.name) */
  isGlobal?: boolean;
  arrayExpression?: string;
  to?: string;
  cc?: string;
  bcc?: string;
  subject?: string;
  emailBody?: string;
  attachments?: string;
  /** gmailSend / outlookSend: an address of the account to send as; blank sends as the account. */
  fromAddress?: string;
  targetNodeLabel?: string;
  redisOperation?: RedisOperation;
  redisKey?: string;
  redisValue?: string;
  redisTtl?: number;
  ragOperation?: RagOperation;
  dbType?: string;
  vectorStoreId?: string;
  documentContent?: string;
  documentMetadata?: string;
  documentIdField?: string;
  documentId?: string;
  queryText?: string;
  searchLimit?: number;
  metadataFilters?: string;
  hybridSearch?: boolean;
  enableReranker?: boolean;
  rerankerCredentialId?: string;
  rerankerTopN?: number;
  /** Decision model name; used only when `rerankerCredentialId` is a Decision Model credential. */
  rerankerModel?: string;
  gristOperation?: GristOperation;
  gristDocId?: string;
  gristTableId?: string;
  gristRecordId?: string;
  gristRecordData?: string;
  gristRecordsData?: string;
  gristFilter?: string;
  gristSort?: string;
  gristLimit?: number;
  gristRecordIds?: string;
  gristRecordDataInputMode?: "raw" | "selective";
  gristFilterInputMode?: "raw" | "selective";
  gristColumns?: Array<{ id: string; name: string; type: string }>;
  githubOperation?:
    | "getRepository"
    | "getRepositoryLicense"
    | "getRepositoryProfile"
    | "listPopularPaths"
    | "listReferrers"
    | "listOrganizationRepositories"
    | "listUserRepositories"
    | "getUserRepositories"
    | "getUserIssues"
    | "inviteUser"
    | "getIssue"
    | "listIssues"
    | "getRepositoryIssues"
    | "createComment"
    | "createIssue"
    | "updateIssue"
    | "lockIssue"
    | "listPullRequests"
    | "getRepositoryPullRequests"
    | "createPullRequest"
    | "createReview"
    | "getReview"
    | "listReviews"
    | "updateReview"
    | "listReleases"
    | "getRelease"
    | "createRelease"
    | "updateRelease"
    | "deleteRelease"
    | "listWorkflows"
    | "getWorkflow"
    | "enableWorkflow"
    | "disableWorkflow"
    | "getWorkflowUsage"
    | "dispatchWorkflow"
    | "dispatchWorkflowAndWait"
    | "getFile"
    | "listFiles"
    | "upsertFile"
    | "deleteFile";
  githubOwner?: string;
  githubRepo?: string;
  githubOrganization?: string;
  githubInviteEmail?: string;
  githubIssueNumber?: string;
  githubTitle?: string;
  githubBody?: string;
  githubCommentBody?: string;
  githubState?: string;
  githubStateReason?: string;
  githubAssignee?: string;
  githubCreator?: string;
  githubMentioned?: string;
  githubLabelsFilter?: string;
  githubSince?: string;
  githubSort?: string;
  githubDirection?: string;
  githubLabels?: string;
  githubAssignees?: string;
  githubLockReason?: string;
  githubHead?: string;
  githubBase?: string;
  githubPullRequestNumber?: string;
  githubReviewId?: string;
  githubReviewEvent?: "APPROVE" | "REQUEST_CHANGES" | "COMMENT" | "PENDING";
  githubReviewBody?: string;
  githubCommitId?: string;
  githubDraft?: boolean;
  githubPrerelease?: boolean;
  githubFilePath?: string;
  githubFileContent?: string;
  githubCommitMessage?: string;
  githubBranch?: string;
  githubPerPage?: string;
  githubCursor?: string;
  githubReturnAll?: boolean;
  githubTagName?: string;
  githubReleaseId?: string;
  githubWorkflowId?: string;
  githubWorkflowInputs?: string;
  githubWaitTimeoutSeconds?: string;
  githubPollIntervalSeconds?: string;
  linearOperation?:
    | "getViewer"
    | "listTeams"
    | "listProjects"
    | "listIssues"
    | "listWorkflowStates"
    | "listTeamMembers"
    | "getIssue"
    | "createIssue"
    | "updateIssue"
    | "deleteIssue"
    | "addIssueLink"
    | "createComment"
    | "listComments"
    | "updateComment"
    | "deleteComment"
    | "resolveComment"
    | "unresolveComment";
  linearTeamId?: string;
  linearProjectId?: string;
  linearIssueId?: string;
  linearTitle?: string;
  linearDescription?: string;
  linearStateId?: string;
  linearAssigneeId?: string;
  linearPriority?: string;
  linearIssueLinkUrl?: string;
  linearCommentId?: string;
  linearCommentBody?: string;
  linearParentCommentId?: string;
  linearLimit?: string;
  linearAfter?: string;
  linearReturnAll?: boolean;
  jiraOperation?:
    | "getMyself"
    | "listProjects"
    | "searchIssues"
    | "getIssue"
    | "createIssue"
    | "updateIssue"
    | "deleteIssue"
    | "getIssueChangelog"
    | "notifyIssue"
    | "listComments"
    | "createComment"
    | "getComment"
    | "updateComment"
    | "deleteComment"
    | "listTransitions"
    | "transitionIssue"
    | "addAttachment"
    | "getAttachment"
    | "listAttachments"
    | "deleteAttachment"
    | "getUser"
    | "createUser"
    | "deleteUser";
  jiraProjectKey?: string;
  jiraIssueKey?: string;
  jiraIssueType?: string;
  jiraIssueTypeId?: string;
  jiraSummary?: string;
  jiraDescription?: string;
  jiraJql?: string;
  jiraFields?: string;
  jiraAssigneeAccountId?: string;
  jiraLabels?: string;
  jiraCommentBody?: string;
  jiraCommentId?: string;
  jiraTransitionId?: string;
  jiraAttachmentId?: string;
  jiraAttachmentFilename?: string;
  jiraAttachmentBase64?: string;
  jiraAttachmentMimeType?: string;
  jiraIncludeBinary?: boolean;
  jiraNotifySubject?: string;
  jiraNotifyTextBody?: string;
  jiraNotifyHtmlBody?: string;
  jiraNotifyTo?: string;
  jiraAccountId?: string;
  jiraUsername?: string;
  jiraUserEmail?: string;
  jiraUserDisplayName?: string;
  jiraUserProducts?: string;
  jiraLimit?: string;
  jiraStartAt?: string;
  jiraNextPageToken?: string;
  errorMessage?: string;
  httpStatusCode?: number;
  retryEnabled?: boolean;
  retryMaxAttempts?: number;
  retryWaitSeconds?: number;
  onErrorEnabled?: boolean;
  retryAttempt?: number;
  /** When true, this node's output is surfaced in the Canvas Execution Highlights popup. */
  highlight?: boolean;
  /** Transient UI flag: triggers the Runbook slide-in entrance animation in BaseNode. */
  __runbookEntrance?: boolean;
  rabbitmqOperation?: string;
  rabbitmqExchange?: string;
  rabbitmqRoutingKey?: string;
  rabbitmqQueueName?: string;
  rabbitmqMessageBody?: string;
  rabbitmqDelayMs?: number;
  crawlerUrl?: string;
  crawlerWaitSeconds?: number;
  crawlerMaxTimeout?: number;
  crawlerMode?: CrawlerMode;
  crawlerSelectors?: CrawlerSelector[];
  logMessage?: string;
  playwrightSteps?: PlaywrightStep[];
  /** Steps (default) or Run Code (custom Playwright Python). */
  playwrightMode?: "steps" | "code";
  playwrightCode?: string;
  playwrightHeadless?: boolean;
  /** Opt-in: reduce common Playwright automation signals. Properties label: Reduce automation flags. */
  playwrightStealth?: boolean;
  playwrightTimeout?: number;
  playwrightCaptureNetwork?: boolean;
  playwrightAuthEnabled?: boolean;
  playwrightAuthStateExpression?: string;
  playwrightAuthCheckSelector?: string;
  playwrightAuthCheckTimeout?: number;
  playwrightAuthFallbackSteps?: PlaywrightStep[];
  guardrailsEnabled?: boolean;
  guardrailsCategories?: GuardrailCategory[];
  guardrailsSeverity?: GuardrailSeverity;
  guardrailCredentialId?: string;
  guardrailModel?: string;
  fallbackCredentialId?: string;
  fallbackModel?: string;
  dataTableId?: string;
  dataTableOperation?: DataTableOperation;
  dataTableFilter?: string;
  dataTableData?: string;
  dataTableRowId?: string;
  dataTableLimit?: number | null;
  dataTableSort?: string;
  dataTableInputMode?: "raw" | "selective";
  driveOperation?:
    | "get"
    | "getAll"
    | "delete"
    | "setPassword"
    | "setTtl"
    | "setMaxDownloads"
    | "shareWithMyTeams"
    | "unshareWithMyTeams"
    | "downloadUrl"
    | "save";
  driveFileId?: string;
  driveLimit?: number | null;
  drivePassword?: string;
  driveTtlHours?: number;
  driveMaxDownloads?: number;
  driveIncludeBinary?: boolean;
  driveSourceUrl?: string;
  driveFilename?: string;
  driveBase64Content?: string;
  s3Operation?: "putObject" | "getObject" | "deleteObject" | "listObjects" | "createBucket" | "deleteBucket" | "createFolder" | "deleteFolder" | "getAllFolder" | "listBuckets" | "copyObject";
  s3Bucket?: string;
  s3Key?: string;
  s3SourceBucket?: string;
  s3SourceKey?: string;
  s3Prefix?: string;
  s3ContinuationToken?: string;
  s3Body?: string;
  s3ContentType?: string;
  s3MaxKeys?: string;
  s3IncludeBinary?: boolean;
  bqOperation?: string;
  bqProjectId?: string;
  bqQuery?: string;
  bqMaxResults?: string;
  bqDatasetId?: string;
  bqTableId?: string;
  bqRowsInputMode?: "raw" | "selective";
  bqRows?: string;
  bqMappings?: Array<{ key: string; value: string }>;
  supabaseOperation?: "select" | "insert" | "update" | "upsert" | "delete";
  supabaseSchema?: string;
  supabaseTable?: string;
  supabaseSelectColumns?: string;
  supabaseFilter?: string;
  supabaseLimit?: string;
  supabaseOrderBy?: string;
  supabaseAscending?: boolean;
  supabaseRowsInputMode?: "raw" | "auto";
  supabaseDataInputMode?: "raw" | "auto";
  supabaseIgnoredInputFields?: string;
  supabaseRows?: string;
  supabaseOnConflict?: string;
  supabaseData?: string;
  clickhouseOperation?: ClickHouseOperation;
  clickhouseTable?: string;
  clickhouseQuery?: string;
  clickhouseFilter?: string;
  clickhouseLimit?: string;
  clickhouseSort?: string;
  clickhouseRowId?: string;
  clickhouseInputMode?: "raw" | "selective";
  clickhouseData?: string;
  clickhouseMappings?: Array<{ key: string; value: string }>;
  notionOperation?:
    | "search"
    | "getPage"
    | "createPage"
    | "updatePage"
    | "trashPage"
    | "restorePage"
    | "createDatabase"
    | "retrieveDatabase"
    | "updateDatabase"
    | "retrieveDataSource"
    | "createDataSource"
    | "updateDataSource"
    | "queryDataSource"
    | "getBlockChildren"
    | "updateBlock"
    | "deleteBlock"
    | "appendBlocks";
  notionQuery?: string;
  notionPageId?: string;
  notionDatabaseId?: string;
  notionDatabase?: string;
  notionDataSourceId?: string;
  notionDataSource?: string;
  notionDataSourceInputMode?: "select" | "expression";
  notionParentPageId?: string;
  notionParentPageInputMode?: "select" | "expression";
  notionBlockId?: string;
  notionBlock?: string;
  notionProperties?: string;
  notionChildren?: string;
  notionFilter?: string;
  notionSort?: string;
  notionSorts?: string;
  notionIcon?: string;
  notionCover?: string;
  notionPageSize?: string;
  notionStartCursor?: string;
  notionAppendPosition?: "start" | "end" | "after_block";
  notionAfterBlockId?: string;
  sentryOperation?:
    | "createProject"
    | "createRelease"
    | "createTeam"
    | "deleteIssue"
    | "deleteProject"
    | "deleteRelease"
    | "deleteTeam"
    | "getEvent"
    | "getIssue"
    | "getProject"
    | "getRelease"
    | "listEvents"
    | "listIssues"
    | "listOrganizations"
    | "listProjects"
    | "listReleases"
    | "listTeams"
    | "updateIssue"
    | "updateOrganization"
    | "updateProject"
    | "updateRelease"
    | "updateTeam";
  sentryOrganizationSlug?: string;
  sentryProjectSlug?: string;
  sentryTeamSlug?: string;
  sentryIssueId?: string;
  sentryEventId?: string;
  sentryReleaseVersion?: string;
  sentryName?: string;
  sentrySlug?: string;
  sentryPlatform?: string;
  sentryStatus?: string;
  sentryAssignedTo?: string;
  sentryQuery?: string;
  sentryStatsPeriod?: string;
  sentryLimit?: string;
  sentryReleaseProjects?: string;
  sentryReleaseRefs?: string;
  sentryPayload?: string;
  gsOperation?: string;
  gsSpreadsheetId?: string;
  gsSheetName?: string;
  gsStartRow?: string;
  /** 1-based sheet row number to update (updateRange only; falls back to gsStartRow if unset). */
  gsUpdateRow?: string;
  gsMaxRows?: string;
  gsHasHeader?: boolean;
  gsRowCount?: string;
  gsKeepHeader?: boolean;
  gsAppendPlacement?: "append" | "prepend";
  gsValuesInputMode?: "raw" | "selective";
  gsValuesSelectiveRows?: string;
  gsValuesSelectiveCols?: string;
  gsValues?: string;
  gmOperation?: "create" | "read" | "update" | "delete";
  gmCalendarId?: string;
  gmTimeZone?: string;
  gmStartDate?: string;
  gmEndDate?: string;
  gmIncludeBusyTitles?: boolean;
  gmIncludeBusyDetails?: boolean;
  gmEventId?: string;
  gmTitle?: string;
  gmDescription?: string;
  gmStartTime?: string;
  gmEndTime?: string;
  gmAttendees?: string | string[];
  gmLocation?: string;
  ocOperation?: "read" | "create" | "update" | "delete";
  /** outlookCalendar: primary, a calendar name or ID, or (read only) another person's email. */
  ocCalendarId?: string;
  ocTimeZone?: string;
  ocStartDate?: string;
  ocEndDate?: string;
  ocIncludeBusyDetails?: boolean;
  ocEventId?: string;
  ocTitle?: string;
  ocDescription?: string;
  ocStartTime?: string;
  ocEndTime?: string;
  ocAttendees?: string | string[];
  ocLocation?: string;
  /** outlookCalendar create: add a Teams meeting when the calendar allows it. */
  ocTeamsMeeting?: boolean;
  gdOperation?: string;
  gdFolderId?: string;
  gdFileId?: string;
  gdMaxResults?: string;
  gdQuery?: string;
  gdIncludeTrashed?: boolean;
  /** Export target for Google-native files; empty means automatic (Docs→PDF, Sheets→XLSX, Slides→PPTX). */
  gdExportFormat?: string;
  gdFilename?: string;
  gdBase64Content?: string;
  gdNewName?: string;
  gdNewParentId?: string;
  /** When false (default) the item is trashed and recoverable; true deletes permanently. */
  gdPermanentDelete?: boolean;
  /** googleDriveTrigger: "folder" (default) watches direct children; "file" watches one file. */
  gdtScope?: "folder" | "file";
  gdtFolderId?: string;
  gdtFileId?: string;
  /** googleDriveTrigger: changes that start a run. */
  gdtEvents?: GoogleTriggerEvent[];
  /** googleDriveTrigger: subfolders themselves also start runs. */
  gdtIncludeFolders?: boolean;
  gstSpreadsheetId?: string;
  gstSheetName?: string;
  gstHasHeader?: boolean;
  /** googleSheetsTrigger: header name (or column letter without a header) that identifies a row. */
  gstKeyColumn?: string;
  /** googleSheetsTrigger: changes that start a run. */
  gstEvents?: GoogleTriggerEvent[];
  connection?: AgentMCPConnection;
  selectedTool?: string;
  toolArguments?: Record<string, string>;
  timeoutSeconds?: number;
  // chartOutput node
  chartType?:
    | "pie"
    | "bar"
    | "line"
    | "area"
    | "table"
    | "numeric"
    | "gauge"
    | "scatter"
    | "proportion"
    | "gantt"
    | "erDiagram"
    | "barGauge"
    | "text"
    | "html"
    | "hitl";
  orientation?: "horizontal" | "vertical";
  dataPath?: string;
  labelField?: string;
  valueField?: string;
  xField?: string;
  yField?: string;
  min?: number;
  max?: number;
  series?: { name: string; field: string }[];
  columns?: string[];
  // Table column shown as status chips, and tones for values the defaults do not cover.
  statusColumn?: string;
  statusTones?: Record<string, StatusTone>;
  // Table column whose cells are URLs, shown as a button, and the button's text.
  linkColumn?: string;
  linkLabel?: string;
  unit?: string;
  // Static markdown body for the `text` chart type.
  text?: string;
  title?: string;
  // Optional external link for a chartOutput widget; surfaced as an icon in the dashboard widget title.
  url?: string;
}

/** "read" lets a collaborator view and run a workflow; "write" also lets them edit it. */
export type WorkflowSharePermission = "read" | "write";

export interface WorkflowShare {
  id: string;
  user_id: string;
  email: string;
  name: string;
  permission: WorkflowSharePermission;
  shared_at: string;
}

export interface WorkflowTeamShare {
  id: string;
  team_id: string;
  team_name: string;
  permission: WorkflowSharePermission;
  shared_at: string;
}

export interface ExecutionTokenMetadata {
  id: string;
  expires_at: string;
  created_at: string;
  revoked: boolean;
}

export interface ExecutionTokenListItem extends ExecutionTokenMetadata {
  creator_id: string;
  creator_email: string;
}

export interface ExecutionToken extends ExecutionTokenMetadata {
  token: string;
}

export type HighlightRecordKind = "input" | "output" | "agent" | "llm" | "final";

export interface HighlightRecord {
  node_id: string;
  node_label: string;
  node_type: string;
  kind: HighlightRecordKind;
  runs: string[];
}

export interface HighlightPayload {
  records: HighlightRecord[];
}

export interface ExecutionResult {
  workflow_id: string;
  status: "success" | "error" | "pending" | "awaiting_file_upload";
  outputs: Record<string, unknown>;
  execution_time_ms: number;
  node_results: NodeResult[];
  execution_history_id?: string | null;
  highlight?: HighlightPayload | null;
}

export interface FileUploadSlotStatus {
  status: "pending" | "consumed" | "expired";
  run_id: string | null;
  run: {
    status: string;
    outputs: Record<string, unknown>;
    node_results: NodeResult[];
    execution_time_ms: number;
    execution_history_id: string;
  } | null;
  expires_at?: string;
  consumed_at?: string | null;
}

export interface ExecutionHistoryEntry {
  id: string;
  started_at: string;
  inputs: Record<string, unknown>;
  status: "running" | "success" | "error" | "pending" | "skipped" | "failed";
  result: ExecutionResult | null;
  trigger_source?: string | null;
  recovered?: boolean;
  encrypted?: boolean;
  /** Set once the user unlocked an encrypted run in this session. */
  unlocked?: boolean;
  executed_by_instance_id?: string | null;
  executed_by_instance_name?: string | null;
}

/** `one_time_run`: Chat ran it once in a temporary workflow, which is deleted afterwards. */
export type HistoryRunType = "workflow" | "dashboard_chat" | "workflow_assistant" | "one_time_run";

export interface AllExecutionHistoryEntry {
  id: string;
  workflow_id: string | null;
  workflow_name: string;
  run_type?: HistoryRunType;
  inputs: Record<string, unknown>;
  outputs: Record<string, unknown>;
  node_results: NodeResult[];
  status: "running" | "success" | "error" | "pending" | "skipped" | "failed";
  execution_time_ms: number;
  started_at: string;
  trigger_source?: string | null;
  recovered?: boolean;
  encrypted?: boolean;
  unlocked?: boolean;
  executed_by_instance_id?: string | null;
  executed_by_instance_name?: string | null;
  highlight?: HighlightPayload | null;
}

/** Lightweight list item without inputs/outputs/node_results. */
export interface AllExecutionHistoryEntryLight {
  id: string;
  workflow_id: string | null;
  workflow_name: string;
  run_type: HistoryRunType;
  started_at: string;
  status: string;
  execution_time_ms: number;
  trigger_source?: string | null;
  recovered?: boolean;
  encrypted?: boolean;
  executed_by_instance_id?: string | null;
  executed_by_instance_name?: string | null;
  /** The signed-in user who started the run; null for cron, webhook and messaging triggers. */
  executed_by_user_id?: string | null;
  executed_by_user_name?: string | null;
  can_delete?: boolean;
}

export interface HistoryListResponse<T = AllExecutionHistoryEntryLight> {
  total: number;
  items: T[];
}

export interface WorkflowConcurrencyPatch {
  concurrency_limit?: number | null;
  concurrency_max_queue?: number | null;
  concurrency_max_wait_seconds?: number | null;
}

/** The SSE `queued` event of a run waiting for a concurrency slot. */
export interface QueuedRunEvent {
  execution_id: string;
  position: number;
  size: number;
  running: number;
  limit: number | null;
}

export interface ActiveExecutionItem {
  execution_id: string;
  workflow_id: string;
  workflow_name: string;
  started_at: string;
  inputs: Record<string, unknown>;
  running_node_ids: string[];
  node_results: NodeResult[];
  /** running = live worker; pending = waiting on HITL / Codex review; queued = waiting for a concurrency slot */
  status?: "running" | "pending" | "queued";
  pending_kind?: "hitl" | "codex" | null;
  /** A one-time job of Chat that waits for a person; its temporary workflow has no canvas. */
  one_time?: boolean;
  queue_position?: number | null;
  queue_size?: number | null;
}

export interface ServerExecutionHistory {
  id: string;
  workflow_id: string;
  inputs: Record<string, unknown>;
  outputs: Record<string, unknown>;
  node_results: NodeResult[];
  status: string;
  execution_time_ms: number;
  started_at: string;
  trigger_source?: string | null;
  recovered?: boolean;
  /** Encrypted runs carry placeholders until unlocked. */
  encrypted?: boolean;
  highlight?: HighlightPayload | null;
}

export interface NodeResult {
  node_id: string;
  node_label: string;
  node_type: string;
  status: "success" | "error" | "pending" | "running" | "skipped";
  output: Record<string, unknown>;
  execution_time_ms: number;
  error: string | null;
  /** e.g. `{ invocation: "sub_agent_tool" }` for orchestrator-delegated agent runs */
  metadata?: Record<string, unknown>;
}

export interface ExpressionEvaluateCanvasResult {
  node_id: string;
  label: string;
  output: unknown;
}

export interface ExpressionEvaluateRequest {
  expression: string;
  workflow_id: string;
  current_node_id: string;
  field_name?: string;
  input_body?: unknown;
  selected_loop_iteration_index?: number | null;
  node_results: ExpressionEvaluateCanvasResult[];
}

export interface ExpressionEvaluateResponse {
  result: unknown;
  result_type: "string" | "number" | "boolean" | "array" | "object" | "null";
  preserved_type: boolean;
  error: string | null;
  selected_loop_total?: number | null;
}

export interface ExpressionCompletionPreviewRequest {
  expressions: string[];
  workflow_id: string;
  current_node_id: string;
  field_name?: string;
  input_body?: unknown;
  selected_loop_iteration_index?: number | null;
  node_results: ExpressionEvaluateCanvasResult[];
}

export interface ExpressionCompletionPreviewItem {
  expression: string;
  preview: string | null;
  result_type: string | null;
}

export interface ExpressionCompletionPreviewResponse {
  previews: ExpressionCompletionPreviewItem[];
}

export interface AgentProgressEntry {
  name: string;
  arguments: Record<string, unknown>;
  result: unknown;
  elapsed_ms?: number;
  source?: string;
  mcp_server?: string;
  phase?: "start" | "end" | "result";
  tool_call_id?: string | null;
  timestamp?: number;
  /** Set for call_sub_workflow when the workflow display name is known */
  workflow_name?: string;
}

export interface AgentProgressEvent {
  type: "agent_progress";
  node_id: string;
  node_label: string;
  entry: AgentProgressEntry;
}

export interface LLMBatchProgressEntry {
  batchId: string;
  status: "pending" | "processing" | "completed" | "failed";
  rawStatus: string;
  provider: string;
  model: string;
  requestCounts: {
    total: number;
    completed: number;
    failed: number;
  };
  total: number;
  completed: number;
  failed: number;
  timestamp: number;
  batchStatus?: string;
}

export interface LLMBatchProgressEvent {
  type: "llm_batch_progress";
  node_id: string;
  node_label: string;
  entry: LLMBatchProgressEntry;
}

export interface HITLReview {
  request_id: string;
  workflow_name: string;
  agent_label: string;
  summary: string;
  original_draft_text: string;
  status: string;
  decision?: string | null;
  edited_text?: string | null;
  refusal_reason?: string | null;
  resolved_output: Record<string, unknown>;
  expires_at: string;
  resolved_at?: string | null;
  question: ReviewQuestion;
}

/** An answer: `changes` carries `note`, and `answer` carries `choice` or `values`. */
export interface HITLDecisionPayload {
  action: "accept" | "edit" | "refuse" | "changes" | "answer";
  edited_text?: string;
  refusal_reason?: string;
  note?: string;
  choice?: string;
  values?: Record<string, string>;
}

export interface CodexFollowup {
  request_id: string;
  workflow_name: string;
  codex_label: string;
  summary: string;
  question: string;
  task_prompt: string;
  repository_url: string;
  base_branch: string;
  branch_name: string;
  status: string;
  answer_text?: string | null;
  resolved_output: Record<string, unknown>;
  expires_at: string;
  answered_at?: string | null;
}

export interface CodexFollowupAnswerPayload {
  answer_text: string;
}

export interface WorkflowVersion {
  id: string;
  workflow_id: string;
  version_number: number;
  name: string;
  description: string | null;
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
  auth_type: WorkflowAuthType;
  auth_header_key: string | null;
  /** Owner-only, same rule as Workflow.auth_header_value. */
  auth_header_value: string | null;
  auth_header_value_set: boolean;
  webhook_body_mode: WebhookBodyMode;
  cache_ttl_seconds: number | null;
  rate_limit_requests: number | null;
  rate_limit_window_seconds: number | null;
  created_by_id: string;
  created_at: string;
}

export interface WorkflowEditPerson {
  id: string;
  name: string;
}

/** One version in Edit History, without its graph. */
export interface WorkflowEdit {
  version_number: number;
  /** Set while the version's graph is stored, so it can be compared, previewed and restored. */
  version_id: string | null;
  is_current: boolean;
  /** Null when the save behind this version was not recorded. */
  edited_by: WorkflowEditPerson | null;
  edited_at: string | null;
  comment: string | null;
  comment_by: WorkflowEditPerson | null;
  comment_at: string | null;
}

export interface WorkflowEditHistory {
  total_edits: number;
  current_version: number;
  has_unrecorded_edits: boolean;
  has_more: boolean;
  items: WorkflowEdit[];
}

export interface VersionChange {
  type: string;
  field: string;
  old_value: Record<string, unknown> | unknown[] | string | number | null;
  new_value: Record<string, unknown> | unknown[] | string | number | null;
}

export interface NodeChange {
  node_id: string;
  change_type: "added" | "removed" | "modified";
  old_node: WorkflowNode | null;
  new_node: WorkflowNode | null;
  changes: VersionChange[];
}

export interface EdgeChange {
  edge_id: string | null;
  change_type: "added" | "removed" | "modified";
  old_edge: WorkflowEdge | null;
  new_edge: WorkflowEdge | null;
}

export interface WorkflowVersionDiff {
  version_id: string;
  version_number: number;
  compared_to_version_id: string | null;
  compared_to_version_number: number | null;
  node_changes: NodeChange[];
  edge_changes: EdgeChange[];
  config_changes: VersionChange[];
}
