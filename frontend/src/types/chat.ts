import type { WorkflowEdge, WorkflowNode } from "@/types/workflow"

export interface WorkflowPreview {
  id: string
  name: string
  description: string | null
  url: string
  nodes: WorkflowNode[]
  edges: WorkflowEdge[]
}

/** An eval suite the chat created or changed, shown as a link card like a saved workflow. */
export interface EvalSuitePreview {
  id: string
  name: string
  suiteType: 'prompt' | 'agent'
  url: string
}

export type ToolCallStatus = 'running' | 'success' | 'error' | 'pending' | 'timeout' | 'compressed' | 'cancelled'
export type ToolCallTerminalStatus = 'success' | 'error' | 'pending' | 'timeout' | 'cancelled'

export interface ToolCall {
  id: string
  name: string
  label: string
  args: Record<string, unknown>
  response_summary?: string
  elapsed_ms?: number
  status: ToolCallStatus
  /** What the step is doing now, while it runs, e.g. the node a workflow run is on. */
  progress?: string
  /** What the model wrote in the same round before this call; shown above it. */
  narration?: string
  /** What the browser of a `browse_web` step shows; live only, never stored. */
  browser?: BrowserView
}

/** One browser run as its events describe it. The picture itself is fetched separately. */
export interface BrowserView {
  runId: string
  /** Counts the pictures; a new number means there is a new one to fetch. */
  number: number
  url: string
  /** The mouse in page pixels, and how often it was pressed. */
  pointer: { x: number; y: number; clicks: number }
  width: number
  height: number
  closed: boolean
  /** What was done in it so far, oldest first. */
  steps: BrowserStep[]
  /** The newest question the browser asked its user. */
  question?: BrowserQuestion
  /** Whether it goes on without asking, and the user who may change that; none where nobody is asked. */
  autoApprove?: { enabled: boolean; userId: string }
}

/**
 * What a browser waits for: its user's approval of a filled-in form or a button in their account, or
 * (`input`) something only they can enter on the page or do elsewhere.
 */
export interface BrowserQuestion {
  id: string
  kind: 'approval' | 'input'
  /** The user whose message started the browser; nobody else can answer. */
  userId: string
  url: string
  /** The button that is pressed on approval. */
  button: string
  /** What the form holds; empty for a button that sends no form. */
  fields: { name: string; value: string }[]
  /** `input`: what is needed, in the model's words. */
  message: string
  /** `input`: the fields the user fills in; none when they do something outside the page. */
  inputs: { name: string; secret: string }[]
  status: 'waiting' | 'approved' | 'changed' | 'declined' | 'filled' | 'expired'
  /** Approved by auto-approve, not by a click. */
  auto: boolean
  /** A tool the website offers to agents waits: `button` is its name, `fields` what it gets. */
  tool?: boolean
}

/** The user's answer; `note` says what to change, `values` is what they typed for each input. */
export interface BrowserDecision {
  runId: string
  questionId: string
  kind: 'approved' | 'changed' | 'declined' | 'filled'
  note: string
  values?: string[]
}

/** A browser of the user that waits for them: before it sends something, or for their input. */
export interface WaitingBrowser {
  question_id: string
  conversation_id: string
  conversation_title: string
  kind: 'approval' | 'input'
  url: string
}

/** One action in the browser. A step without an end when the browser closes was stopped. */
export interface BrowserStep {
  index: number
  text: string
  status: 'running' | 'done' | 'failed'
  elapsedMs: number
}

export type BrowserEvent =
  | { type: 'browser_frame'; view: Omit<BrowserView, 'steps' | 'question' | 'autoApprove'> }
  | { type: 'browser_step'; runId: string; step: BrowserStep }
  | { type: 'browser_question'; runId: string; question: BrowserQuestion }
  | { type: 'browser_auto_approve'; runId: string; autoApprove: { enabled: boolean; userId: string } }
  | { type: 'browser_closed'; runId: string }

/** Live events of a running chat turn; none of them is stored with the message. */
export type ChatLiveEvent =
  | BrowserEvent
  | { type: 'draft'; round: number; text: string }
  | { type: 'progress'; round: number; message: string }
  | { type: 'tool_progress'; id: string; message: string }
  // The server restarted while the turn ran and goes on with it: its answer is written again.
  | { type: 'recovered' }

/** A tool step starting in a streamed assistant turn. */
export interface AssistantToolStartEvent {
  id: string
  name: string
  label: string
  args: Record<string, unknown>
}

/** A tool step finishing in a streamed assistant turn. */
export interface AssistantToolEndEvent {
  id: string
  response_summary: string
  elapsed_ms: number
  status: ToolCallTerminalStatus
}

export interface ContextBreakdown {
  system: number
  workflows: number
  user_rules: number
  history: number
  attachment: number
}

export interface ContextUsage {
  used: number
  limit: number
  breakdown: ContextBreakdown
}

export interface Conversation {
  id: string
  title: string
  /**
   * Where the conversation started: the Chat tab, the heym_chat MCP tool, an A2A client, or a
   * workflow's Heym node (Send Chat Message). A Heym node's chat without history is never listed.
   */
  source: 'chat' | 'mcp' | 'a2a' | 'workflow' | 'space'
  /** The app or MCP client that started it; null for Heym's Chat tab and when unknown. */
  client?: ConversationClient | null
  /** Set when the conversation is shared with a team (Heym Work's Spaces). */
  team_id?: string | null
  is_pinned: boolean
  is_running: boolean
  has_unread: boolean
  created_at: string
  updated_at: string
  /** Search results only: message text around the match, when the title did not match. */
  match_snippet?: string | null
}

export type ConversationClient = 'work' | 'claude' | 'chatgpt'

/**
 * What a conversation started with. `integration`: the first message is an integration's
 * instruction (MCP, A2A, a workflow), not the person's own words.
 */
export interface FirstRequest {
  text: string
  kind: 'user' | 'integration'
}

export interface QueuedMessage {
  id: string
  content: string
  credential_id: string
  model: string
  attachment_name: string | null
  /** Every attached file's name, in order. */
  attachment_names?: string[]
  /** Who queued it; in a team conversation the turn runs as this person. */
  author_user_id?: string | null
  created_at: string
  updated_at: string
}

export interface Message {
  id: string
  role: 'user' | 'assistant'
  content: string
  images?: string[]
  /** The attached files' names, shown until the stored content carries them. */
  attachmentNames?: string[]
  workflowPreview?: WorkflowPreview
  evalSuites?: EvalSuitePreview[]
  tool_calls?: ToolCall[]
  /** Who sent a user message. */
  author_user_id?: string | null
  created_at: string
  /** A regenerated reply: the version it shows, 1-based, and how many it has. */
  version?: number | null
  version_count?: number | null
  /** A regenerated version: when it started, so its time counts from the regenerate. */
  reply_started_at?: string | null
  /** The latest reply only: actions its versions took; Regenerate never runs them again. */
  taken_actions?: string[] | null
  /** The suggested next message after this reply: null until asked, "" when there is none. */
  next_prompt?: string | null
}

/** What `assistant_done` says about the reply it saved. */
export interface ReplyVersionInfo {
  version?: number
  versionCount?: number
  startedAt?: string
  takenActions?: string[]
}

export interface ReplyRegenerateResponse {
  conversation_id: string
  message_id: string
  status: 'started'
}

/** The next message the composer offers as grey text; `message_id` is the reply it follows. */
export interface NextPromptResponse {
  suggestion: string | null
  message_id: string | null
}

export interface ConversationDetail extends Conversation {
  last_credential_id: string | null
  last_model: string | null
  messages: Message[]
  queued_messages: QueuedMessage[]
  /** Null when nothing was recorded; older conversations are not guessed. */
  first_request?: FirstRequest | null
}

export interface ConversationCreate {
  title?: string
  source?: 'chat' | 'space'
  team_id?: string
  instructions?: string
}

export interface ConversationUpdate {
  title?: string
  is_pinned?: boolean
  instructions?: string
  team_id?: string
}

export interface MessageCreate {
  content: string
  credential_id: string
  model: string
}

export interface SendMessageResponse {
  conversation_id: string
  status: 'started' | 'queued'
  user_message: Message | null
  queued_message: QueuedMessage | null
}

export type SSEChunk =
  | { type: 'content'; text: string; message_id?: string }
  | { type: 'tool_start'; id: string; name: string; label: string; args: Record<string, unknown>; message_id?: string }
  | { type: 'tool_end'; id: string; response_summary: string; elapsed_ms: number; status: ToolCallTerminalStatus; message_id?: string }
  | { type: 'compressed'; messages_compressed: number; tokens_before: number; tokens_after: number; elapsed_ms: number; message_id?: string }
  | { type: 'context'; used: number; limit: number; breakdown: ContextBreakdown }
  | { type: 'tool_output'; images: string[] }
  | { type: 'workflow_created'; workflow: WorkflowPreview; message_id?: string }
  | { type: 'eval_suite_saved'; suite_id: string; suite_name: string; suite_type: 'prompt' | 'agent'; suite_url: string; message_id?: string }
  | { type: 'title'; title: string }
  | { type: 'assistant_done'; message_id?: string; paused_for_clarification?: boolean; cancelled?: boolean; created_at?: string; version?: number; version_count?: number; reply_started_at?: string; taken_actions?: string[] }
  | { type: 'queued_message_created'; queued_message: QueuedMessage }
  | { type: 'queued_message_updated'; queued_message: QueuedMessage }
  | { type: 'queued_message_deleted'; queued_message_id: string }
  | { type: 'queue_cleared' }
  | { type: 'queued_message_started'; queued_message_id: string; user_message: Message }
  | { type: 'done' }
  | { type: 'error'; text?: string; message?: string }

/** A chat message attachment as the API takes it. */
export interface FileAttachmentPayload {
  name: string
  kind: "text" | "image" | "pdf" | "zip" | "file"
  content: string
  /** kind "file": the Drive file id; the server fills name, size and type from Drive. */
  file_id?: string
}
