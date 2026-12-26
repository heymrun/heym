import type { ReasoningEffort } from "@/types/workflow";

export type CredentialType =
  | "openai"
  | "codex"
  | "opencode"
  | "google"
  | "github"
  | "jira"
  | "linear"
  | "custom"
  | "bearer"
  | "header"
  | "discord"
  | "discord_trigger"
  | "telegram"
  | "slack"
  | "slack_trigger"
  | "slack_bot"
  | "imap"
  | "smtp"
  | "redis"
  | "qdrant"
  | "pgvector"
  | "grist"
  | "rabbitmq"
  | "cohere"
  | "flaresolverr"
  | "google_sheets"
  | "google_drive"
  | "google_meet"
  | "gmail"
  | "outlook"
  | "outlook_calendar"
  | "bigquery"
  | "supabase"
  | "notion"
  | "sentry"
  | "s3"
  | "elevenlabs"
  | "clickhouse"
  | "rag"
  | "decision"
  | "model_router"
  | "agent_mcp_login"
  | "browser_session";

export interface Credential {
  id: string;
  name: string;
  type: CredentialType;
  masked_value: string | null;
  header_key: string | null;
  public_fields?: Record<string, string | null>;
  /** `k8s:<namespace>/<secret-name>` when a Kubernetes Secret manages it (read-only). */
  source?: string | null;
  /** No configured ENCRYPTION_KEY decrypts it: it can only be deleted and re-created. */
  unreadable?: boolean;
  /** The provider refused the stored sign-in: the owner has to connect the account again. */
  sign_in_ended?: boolean;
  created_at: string;
  updated_at?: string;
}

export interface CredentialListItem {
  id: string;
  name: string;
  type: CredentialType;
  masked_value: string | null;
  header_key: string | null;
  public_fields?: Record<string, string | null>;
  /** `k8s:<namespace>/<secret-name>` when a Kubernetes Secret manages it (read-only). */
  source?: string | null;
  /** No configured ENCRYPTION_KEY decrypts it: it can only be deleted and re-created. */
  unreadable?: boolean;
  /** The provider refused the stored sign-in: the owner has to connect the account again. */
  sign_in_ended?: boolean;
  created_at: string;
  is_shared?: boolean;
  shared_by?: string | null;
}

export interface CredentialForIntellisense {
  name: string;
  type: CredentialType;
}

export interface CredentialShare {
  id: string;
  user_id: string;
  email: string;
  name: string;
  shared_at: string;
}

export interface LLMModel {
  id: string;
  name: string;
  is_reasoning: boolean;
  /** The model to preselect when the user has no preference. */
  is_default?: boolean;
  /** Reasoning efforts the model takes next to a temperature, unlike an `is_reasoning` model. */
  reasoning_efforts?: ReasoningEffort[];
  supports_batch: boolean;
  batch_support_reason?: string | null;
  supports_responses?: boolean;
  responses_support_reason?: string | null;
  context_window?: number | null;
}

export interface CodexUsageWindow {
  key: string;
  label: string;
  used_percent: number;
  window_minutes: number;
  reset_after_seconds?: number | null;
  reset_at?: number | null;
}

export interface CodexUsageCredits {
  has_credits: boolean;
  balance?: string | null;
  unlimited: boolean;
}

export interface CodexUsage {
  available: boolean;
  plan_type?: string | null;
  active_limit?: string | null;
  windows: CodexUsageWindow[];
  credits?: CodexUsageCredits | null;
  error?: string | null;
}

export interface OpenCodeUsageWindow {
  key: string;
  label: string;
  used_percent: number;
  status: string;
  resets_at?: string | null;
  reset_after_seconds?: number | null;
}

export interface OpenCodeUsage {
  available: boolean;
  windows: OpenCodeUsageWindow[];
  error?: string | null;
}

export interface CredentialConfigOpenAI {
  api_key: string;
}

export interface CredentialConfigCodex {
  access_token: string;
  auth_mode?: "chatgpt" | "access_token";
  refresh_token?: string;
  id_token?: string;
  account_id?: string;
  expires_at?: string | null;
}

export interface CredentialConfigDecision {
  base_url: string;
  api_key?: string;
  /** Test-only: the credential holds no model, each Decision node picks its own. */
  model?: string;
}

export interface CredentialConfigOpenCode {
  api_key: string;
  base_url?: string;
}

export interface CredentialConfigModelRouterOption {
  id: string;
  label: string;
  credential_id: string;
  model: string;
  criteria: string;
  is_default: boolean;
}

/** Holds references only: a router has no key of its own, so nothing here is masked. */
export interface CredentialConfigModelRouter {
  decision_credential_id: string;
  decision_model: string;
  routing_instructions: string;
  options: CredentialConfigModelRouterOption[];
}

export interface CredentialConfigGoogle {
  api_key: string;
  /** Set for Gemini on Google Cloud's Agent Platform (Vertex AI); blank means AI Studio. */
  project_id?: string;
  location?: string;
}

export interface CredentialConfigGitHub {
  api_key: string;
  base_url?: string;
}

export interface CredentialConfigJira {
  /** Basic auth username/email; not used when `auth_mode` is `pat`. */
  email?: string;
  /** Cloud API token, Basic auth password, or a Data Center personal access token. */
  api_token: string;
  base_url: string;
  deployment?: "cloud" | "data_center";
  /** Missing means `basic`. `pat` (Bearer) is only valid with `data_center`. */
  auth_mode?: "basic" | "pat";
  api_version?: string;
}

export interface CredentialConfigLinear {
  api_key?: string;
  auth_mode?: "api_key" | "oauth";
  client_id?: string;
  client_secret?: string;
  access_token?: string;
  refresh_token?: string;
  token_expiry?: string;
}

/** An entry in a browser agent's vault. Its value was sent once and never comes back. */
export interface BrowserVaultEntry {
  id: string;
  key: string;
  description: string;
  /** A base address such as `example.com`, or `*` for every website. */
  site: string;
  shared: boolean;
  /** Saved with an encryption key this instance no longer has. */
  unreadable: boolean;
  created_at: string;
  updated_at: string;
}

/** What is saved for an entry; a blank `value` keeps the one that is there. */
export interface BrowserVaultEntryInput {
  key: string;
  value: string | null;
  description: string;
  site: string;
  shared: boolean;
}

/** A browser agent: a website and the cookies of the user's session there. */
export interface CredentialConfigBrowserSession {
  base_url: string;
  /** Left out while editing to keep the saved ones. */
  cookies?: Record<string, unknown>[];
}

export interface CredentialConfigElevenLabs {
  api_key: string;
}

export interface CredentialConfigCustom {
  base_url: string;
  api_key: string;
}

export interface CredentialConfigBearer {
  bearer_token: string;
}

export interface CredentialConfigHeader {
  header_key: string;
  header_value: string;
}

export interface CredentialConfigSlack {
  webhook_url: string;
}

export interface CredentialConfigDiscord {
  webhook_url: string;
}

export interface CredentialConfigDiscordTrigger {
  public_key: string;
}

export interface CredentialConfigTelegram {
  bot_token: string;
  secret_token?: string;
}

export interface CredentialConfigSlackTrigger {
  signing_secret: string;
}

export interface CredentialConfigSlackBot {
  bot_token: string;
  signing_secret?: string;
}

export interface CredentialConfigImap {
  imap_host: string;
  imap_port: string;
  imap_username: string;
  imap_password: string;
  imap_mailbox?: string;
  imap_use_ssl?: boolean;
}

export interface CredentialConfigSmtp {
  smtp_server: string;
  smtp_port: string;
  smtp_email: string;
  smtp_password: string;
  smtp_from?: string;
}

export interface CredentialConfigRedis {
  redis_host: string;
  redis_port: string;
  redis_password: string;
  redis_db: string;
}

export interface CredentialConfigQdrant {
  qdrant_host: string;
  qdrant_port: string;
  qdrant_api_key: string;
  openai_api_key: string;
}

export interface CredentialConfigPgvector {
  openai_api_key: string;
}

export type VectorStoreBackend = "qdrant" | "pgvector";

/** The embedding half of a RAG credential — also the payload the test endpoint takes. */
export interface CredentialConfigRagEmbedding {
  embedding_base_url: string;
  embedding_api_key: string;
  embedding_model: string;
  embedding_dimensions: string;
  /** Ask the endpoint to return `embedding_dimensions` instead of the model's native width. */
  embedding_request_dimensions: boolean;
}

export interface CredentialConfigRag extends CredentialConfigRagEmbedding {
  db_type: VectorStoreBackend;
  qdrant_host: string;
  qdrant_port: string;
  qdrant_api_key: string;
}

export interface CredentialConfigGrist {
  api_key: string;
  server_url: string;
}

export interface CredentialConfigRabbitmq {
  rabbitmq_host: string;
  rabbitmq_port: string;
  rabbitmq_username: string;
  rabbitmq_password: string;
  rabbitmq_vhost: string;
}

export interface CredentialConfigCohere {
  api_key: string;
  base_url?: string;
  model?: string;
}

export interface CredentialConfigFlaresolverr {
  flaresolverr_url: string;
}

export interface CredentialConfigOutlook {
  client_id: string;
  client_secret: string;
  /** Microsoft sign-in tenant: common, organizations, consumers, a tenant id or a domain. */
  tenant: string;
}

/** Outlook Mail or Outlook Calendar signed in to an on-premises Exchange Server (EWS). */
export interface CredentialConfigOutlookExchange {
  auth_mode: "ews";
  ews_email: string;
  /** Domain sign-in such as CONTOSO\jane, or the user principal name. */
  ews_username: string;
  /** Blank on edit keeps the stored password for the same user name and server. */
  ews_password: string;
  /** Host or https EWS address; blank finds it through the domain's Autodiscover record. */
  ews_server: string;
}

export interface CredentialConfigGoogleSheets {
  client_id: string;
  client_secret: string;
  access_token?: string;
  refresh_token?: string;
  token_expiry?: string;
  scope?: string;
}

export interface CredentialConfigS3 {
  aws_access_key_id: string;
  aws_secret_access_key: string;
  aws_region: string;
  aws_session_token?: string;
}

export interface CredentialConfigSupabase {
  supabase_url: string;
  supabase_key: string;
  supabase_schema?: string;
}

export interface CredentialConfigClickHouse {
  host: string;
  port?: number;
  username?: string;
  password?: string;
  database?: string;
  secure?: boolean;
}

export interface CredentialConfigNotion {
  api_token?: string;
  client_id?: string;
  client_secret?: string;
  access_token?: string;
  auth_mode?: "token" | "oauth";
}

export interface CredentialConfigSentry {
  api_token: string;
  base_url?: string;
}

export type CredentialConfig =
  | CredentialConfigOpenAI
  | CredentialConfigCodex
  | CredentialConfigOpenCode
  | CredentialConfigDecision
  | CredentialConfigModelRouter
  | CredentialConfigGoogle
  | CredentialConfigGitHub
  | CredentialConfigJira
  | CredentialConfigLinear
  | CredentialConfigCustom
  | CredentialConfigBearer
  | CredentialConfigHeader
  | CredentialConfigTelegram
  | CredentialConfigSlack
  | CredentialConfigDiscord
  | CredentialConfigDiscordTrigger
  | CredentialConfigSlackTrigger
  | CredentialConfigSlackBot
  | CredentialConfigImap
  | CredentialConfigSmtp
  | CredentialConfigRedis
  | CredentialConfigQdrant
  | CredentialConfigPgvector
  | CredentialConfigRag
  | CredentialConfigRagEmbedding
  | CredentialConfigGrist
  | CredentialConfigRabbitmq
  | CredentialConfigCohere
  | CredentialConfigFlaresolverr
  | CredentialConfigGoogleSheets
  | CredentialConfigOutlook
  | CredentialConfigOutlookExchange
  | CredentialConfigSupabase
  | CredentialConfigClickHouse
  | CredentialConfigNotion
  | CredentialConfigSentry
  | CredentialConfigS3
  | CredentialConfigElevenLabs
  | CredentialConfigBrowserSession;

export interface CreateCredentialRequest {
  name: string;
  type: CredentialType;
  config: CredentialConfig;
}

export interface UpdateCredentialRequest {
  name?: string;
  config?: CredentialConfig;
}

/**
 * A partial config sent alongside `credential_id` to override one stored field for a
 * test run. The API merges it onto the stored config, so the rest need not be resent.
 */
export interface CredentialTestOverride {
  model?: string;
}

export interface CredentialTestRequest {
  type: CredentialType;
  config?: CredentialConfig | CredentialTestOverride;
  credential_id?: string;
}

export interface CredentialTestResponse {
  success: boolean;
  message: string;
}

/** A ChatGPT device code sign-in for a Codex credential: the user enters `user_code` at OpenAI. */
export interface CodexDeviceSignInStart {
  user_code: string;
  verification_url: string;
  /** Seconds between polls, as OpenAI asks. */
  interval: number;
  expires_at: string;
  /** Sealed by the server; only `codexDevicePoll` can read it. */
  state: string;
}

export interface CodexDeviceSignInPoll {
  status: "pending" | "complete";
  config: Record<string, unknown> | null;
  account_id: string;
}

export interface SupabaseTablesResponse {
  tables: string[];
  success: boolean;
}

export interface SupabaseColumnsResponse {
  columns: string[];
  success: boolean;
}

export interface ClickHouseColumn {
  name: string;
  type: string;
}

export interface ClickHouseColumnsResponse {
  columns: ClickHouseColumn[];
  success: boolean;
}

export interface NotionDataSourceItem {
  id: string;
  title: string;
  url?: string | null;
}

export interface NotionDataSourcesResponse {
  data_sources: NotionDataSourceItem[];
  next_cursor?: string | null;
  has_more: boolean;
  success: boolean;
}

export interface NotionPageItem {
  id: string;
  title: string;
  url?: string | null;
}

export interface NotionPagesResponse {
  pages: NotionPageItem[];
  next_cursor?: string | null;
  has_more: boolean;
  success: boolean;
}

export const CREDENTIAL_TYPE_LABELS: Record<CredentialType, string> = {
  openai: "OpenAI",
  codex: "OpenAI Codex",
  opencode: "OpenCode Go",
  google: "Google AI",
  github: "GitHub",
  jira: "Jira",
  linear: "Linear",
  custom: "Custom (OpenAI Compatible)",
  bearer: "Authorization Bearer Token",
  header: "Header Authorization",
  telegram: "Telegram Bot",
  discord: "Discord Webhook",
  discord_trigger: "Discord Trigger (Public Key)",
  slack: "Slack Webhook",
  slack_trigger: "Slack Trigger (Signing Secret)",
  slack_bot: "Slack Bot (Token)",
  imap: "IMAP Email Inbox",
  smtp: "SMTP Email",
  redis: "Redis",
  qdrant: "RAG: Qdrant + OpenAI",
  pgvector: "RAG: Psql + OpenAI",
  rag: "RAG: Custom Embeddings",
  decision: "Decision Model",
  model_router: "Model Router (Auto Model)",
  grist: "Grist",
  rabbitmq: "RabbitMQ",
  cohere: "Cohere or Custom Reranker",
  flaresolverr: "FlareSolverr",
  google_sheets: "Google Sheets (OAuth2)",
  google_drive: "Google Drive (OAuth2)",
  google_meet: "Google Meet (OAuth2)",
  gmail: "Gmail (OAuth2)",
  outlook: "Outlook Mail (OAuth2)",
  outlook_calendar: "Outlook Calendar (OAuth2)",
  bigquery: "BigQuery (OAuth2)",
  supabase: "Supabase",
  clickhouse: "ClickHouse",
  notion: "Notion (Token or OAuth)",
  sentry: "Sentry",
  s3: "Amazon S3",
  elevenlabs: "ElevenLabs (Voice)",
  agent_mcp_login: "MCP OAuth Login",
  browser_session: "Browser Agent",
};

export const CREDENTIAL_TYPE_DESCRIPTIONS: Record<CredentialType, string> = {
  openai: "Connect to OpenAI API for GPT models",
  decision:
    "Connect to a decision model endpoint that answers typed questions with probabilities",
  model_router:
    "Let a decision model pick which of your models serves each request",
  codex: "Use a ChatGPT/Codex access token for the local Codex runner",
  opencode: "Use an OpenCode Go gateway API key for the OpenCode Go coding agent",
  google: "Connect to Gemini through Google AI Studio or your Google Cloud project",
  github: "Store a GitHub personal access token for GitHub API, MCP, and agent workflows",
  jira: "Connect to Jira for project, issue, comment, attachment, user, notification, and transition automation",
  linear: "Connect to Linear for workspace, project, issue, and comment automation",
  custom: "Connect to any OpenAI-compatible API endpoint",
  bearer: "Store a Bearer token for Authorization header",
  header: "Store custom HTTP headers (key:value)",
  telegram: "Connect a Telegram bot for inbound webhook triggers and outbound bot messages",
  discord: "Send messages via Discord incoming webhooks",
  discord_trigger: "Verify incoming Discord interaction webhooks using an application public key",
  slack: "Send messages via Slack incoming webhooks",
  slack_trigger: "Verify incoming Slack event webhooks using a signing secret",
  slack_bot:
    "Use a Slack app bot token for DMs, threads, approvals, buttons, forms and Slack Trigger",
  imap: "Poll an IMAP inbox for new emails and trigger workflows when mail arrives",
  smtp: "Send emails via SMTP server",
  redis: "Connect to Redis for caching and data storage",
  qdrant: "Connect to QDrant for vector storage with OpenAI embeddings",
  pgvector:
    "Vector storage inside Heym's own Postgres database with OpenAI embeddings (no external DB)",
  rag: "Use any OpenAI-compatible embedding endpoint by URL, and pick Qdrant or Postgres (pgvector) as the vector store",
  grist: "Connect to Grist spreadsheet for data operations",
  rabbitmq: "Connect to RabbitMQ for message queue operations",
  cohere: "Connect to Cohere or a Cohere-compatible endpoint for reranking search results",
  flaresolverr: "Connect to FlareSolverr for web scraping with browser automation",
  google_sheets: "Connect to Google Sheets via OAuth2 — read, write, append, and query spreadsheets",
  google_drive: "Connect to Google Drive via OAuth2 — list, download, update, and delete files",
  google_meet: "Connect Google Calendar to find free times and manage Meet invitations",
  gmail: "Connect a Gmail account to start workflows from new email, by tab, label or alias",
  outlook:
    "Connect an Outlook.com or Microsoft 365 mailbox to start workflows from new or flagged email",
  outlook_calendar:
    "Connect an Outlook.com or Microsoft 365 calendar to find free time and send Teams invitations",
  bigquery: "Connect to Google BigQuery via OAuth2 — run SQL queries and insert rows",
  supabase: "Connect to Supabase PostgREST — query and mutate Postgres-backed tables",
  clickhouse:
    "Connect to ClickHouse — run SQL and CRUD over OLAP tables via the HTTP interface",
  notion: "Connect to Notion with an internal token or user-authorized OAuth workspace",
  sentry: "Connect to Sentry for organizations, projects, issues, events, and releases",
  s3: "Connect to Amazon S3 — manage buckets, folders, and objects",
  elevenlabs: "Text-to-speech and speech-to-text for chat voice features",
  agent_mcp_login: "Created by OAuth Login on an Agent or MCP Call connection. Delete it to sign out.",
  browser_session: "Let Chat work on a website in a browser that is signed in with your session cookies",
};

export interface ModelRouterOptionResponse {
  id: string;
  label: string;
  credential_id: string;
  model: string;
  criteria: string;
  is_default: boolean;
}

export interface ModelRouterConfigResponse {
  decision_credential_id: string;
  decision_model: string;
  routing_instructions: string;
  options: ModelRouterOptionResponse[];
  timeout_seconds?: number | null;
}
