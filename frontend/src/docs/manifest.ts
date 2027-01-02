export interface DocItem {
  slug: string;
  title: string;
}

export interface DocCategory {
  id: string;
  label: string;
  items: DocItem[];
}

export interface DocSearchItem {
  categoryId: string;
  categoryLabel: string;
  slug: string;
  title: string;
}

export const DOCS_MANIFEST: Record<string, DocCategory> = {
  "getting-started": {
    id: "getting-started",
    label: "Getting Started",
    items: [
      { slug: "introduction", title: "Introduction" },
      { slug: "why-heym", title: "Why Heym" },
      { slug: "quick-start", title: "Quick Start" },
      { slug: "migrate-to-heym", title: "Migrate to Heym" },
      { slug: "core-concepts", title: "Core Concepts" },
      { slug: "running-and-deployment", title: "Running & Deployment" },
      { slug: "kubernetes", title: "Kubernetes Deployment" },
    ],
  },
  nodes: {
    id: "nodes",
    label: "Nodes",
    items: [
      { slug: "agent-node", title: "Agent Node" },
      { slug: "codex-node", title: "Codex" },
      { slug: "opencode-go-node", title: "OpenCode Go" },
      { slug: "mcp-call-node", title: "MCP Call Node" },
      { slug: "plugin-node", title: "Plugin" },
      { slug: "plugin-trigger-node", title: "Plugin Trigger" },
      { slug: "input-node", title: "Input" },
      { slug: "cron-node", title: "Cron" },
      { slug: "telegram-trigger-node", title: "Telegram Trigger" },
      { slug: "discord-trigger-node", title: "Discord Trigger" },
      { slug: "imap-trigger-node", title: "IMAP Trigger" },
      { slug: "gmail-trigger-node", title: "Gmail Trigger" },
      { slug: "outlook-trigger-node", title: "Outlook Trigger" },
      { slug: "google-drive-trigger-node", title: "Google Drive Trigger" },
      { slug: "google-sheets-trigger-node", title: "Google Sheets Trigger" },
      { slug: "heym-trigger-node", title: "Heym Trigger" },
      { slug: "websocket-trigger-node", title: "WebSocket Trigger" },
      { slug: "file-upload-trigger-node", title: "File Upload Trigger" },
      { slug: "rabbitmq-node", title: "RabbitMQ" },
      { slug: "llm-node", title: "LLM" },
      { slug: "rag-node", title: "RAG / Vector Store" },
      { slug: "decision-node", title: "Decision" },
      { slug: "condition-node", title: "Condition" },
      { slug: "switch-node", title: "Switch" },
      { slug: "merge-node", title: "Merge" },
      { slug: "loop-node", title: "Loop" },
      { slug: "approval-node", title: "Approval" },
      { slug: "set-node", title: "Set" },
      { slug: "converter-node", title: "Converter" },
      { slug: "code-node", title: "Code" },
      { slug: "variable-node", title: "Variable" },
      { slug: "execute-node", title: "Execute" },
      { slug: "heym-node", title: "Heym" },
      { slug: "http-node", title: "HTTP" },
      { slug: "websocket-send-node", title: "WebSocket Send" },
      { slug: "telegram-node", title: "Telegram" },
      { slug: "slack-node", title: "Slack" },
      { slug: "slack-trigger-node", title: "Slack Trigger" },
      { slug: "discord-node", title: "Discord" },
      { slug: "send-email-node", title: "Send Email" },
      { slug: "gmail-send-node", title: "Gmail Send" },
      { slug: "outlook-send-node", title: "Outlook Send" },
      { slug: "redis-node", title: "Redis" },
      { slug: "grist-node", title: "Grist" },
      { slug: "github-node", title: "GitHub" },
      { slug: "jira-node", title: "Jira" },
      { slug: "linear-node", title: "Linear" },
      { slug: "google-sheets-node", title: "Google Sheets" },
      { slug: "google-drive-node", title: "Google Drive" },
      { slug: "google-meet-node", title: "Google Meet" },
      { slug: "outlook-calendar-node", title: "Outlook Calendar" },
      { slug: "bigquery-node", title: "BigQuery" },
      { slug: "supabase-node", title: "Supabase" },
      { slug: "clickhouse-node", title: "ClickHouse" },
      { slug: "notion-node", title: "Notion" },
      { slug: "sentry-node", title: "Sentry" },
      { slug: "amazon-s3-node", title: "Amazon S3" },
      { slug: "drive-node", title: "Drive" },
      { slug: "datatable-node", title: "DataTable" },
      { slug: "crawler-node", title: "Crawler" },
      { slug: "playwright-node", title: "Playwright" },
      { slug: "output-node", title: "Output" },
      { slug: "json-output-mapper-node", title: "JSON output mapper" },
      { slug: "html-output-mapper-node", title: "HTML output mapper" },
      { slug: "chart-output-node", title: "Chart Output" },
      { slug: "wait-node", title: "Wait" },
      { slug: "sticky-note-node", title: "Sticky Note" },
      { slug: "console-log-node", title: "Console Log" },
      { slug: "disable-node", title: "Disable Node" },
      { slug: "enable-node", title: "Enable Node" },
      { slug: "throw-error-node", title: "Throw Error" },
      { slug: "error-handler-node", title: "Error Handler" },
    ],
  },
  reference: {
    id: "reference",
    label: "Reference",
    items: [
      { slug: "node-types", title: "Node Types" },
      { slug: "features", title: "Full Feature Set" },
      { slug: "expression-dsl", title: "Expression DSL" },
      { slug: "global-variables", title: "Global Variables" },
      { slug: "expression-evaluation-dialog", title: "Expression Evaluation Dialog" },
      { slug: "workflow-structure", title: "Workflow Structure" },
      { slug: "canvas-features", title: "Canvas Features" },
      { slug: "canvas-collaboration", title: "Canvas Collaboration" },
      { slug: "keyboard-shortcuts", title: "Keyboard Shortcuts" },
      { slug: "ai-assistant", title: "AI Assistant" },
      { slug: "workflow-analysis", title: "Workflow Analysis" },
      { slug: "chat-with-heym", title: "Chat with Heym" },
      { slug: "chat-voice", title: "Chat Voice (TTS & STT)" },
      { slug: "a2a", title: "A2A" },
      { slug: "workflow-organization", title: "Workflow Organization" },
      { slug: "quick-drawer", title: "Quick Drawer" },
      { slug: "contextual-showcase", title: "Contextual Showcase" },
      { slug: "credentials", title: "Credentials" },
      { slug: "credentials-sharing", title: "Credentials Sharing" },
      { slug: "teams", title: "Teams" },
      { slug: "parallel-execution", title: "Parallel Execution" },
      { slug: "agent-architecture", title: "Agent Architecture" },
      { slug: "agent-persistent-memory", title: "Agent Persistent Memory" },
      { slug: "human-in-the-loop", title: "Human-in-the-Loop" },
      { slug: "webhooks", title: "Webhooks" },
      { slug: "execution-tokens", title: "Execution Tokens" },
      { slug: "sse-streaming", title: "SSE Streaming" },
      { slug: "triggers", title: "Triggers" },
      { slug: "execution-history", title: "Execution History" },
      { slug: "run-history-encryption", title: "Run History Encryption" },
      { slug: "edit-history", title: "Edit History" },
      { slug: "user-settings", title: "Settings" },
      { slug: "opentelemetry", title: "OpenTelemetry Tracing" },
      { slug: "audit", title: "Audit Logging" },
      { slug: "download-import", title: "Download & Import" },
      { slug: "portal", title: "Portal" },
      { slug: "file-generation", title: "File Generation" },
      { slug: "file-analysis", title: "File Analysis" },
      { slug: "drive", title: "Drive" },
      { slug: "security", title: "Security" },
      { slug: "sso", title: "Single Sign-On" },
      { slug: "cluster", title: "Load Distribution" },
      { slug: "incident-playbook", title: "Incident Playbook (L0)" },
      { slug: "operations-runbook", title: "Operations Runbook (L1)" },
      { slug: "plugin-authoring", title: "Plugin Authoring" },
      { slug: "integrations", title: "Third-Party Integrations" },
      { slug: "guardrails", title: "Guardrails" },
      { slug: "enterprise", title: "Enterprise" },
      { slug: "heym-work", title: "Heym Work" },
    ],
  },
  tabs: {
    id: "tabs",
    label: "Tabs",
    items: [
      { slug: "workflows-tab", title: "Workflows" },
      { slug: "board-tab", title: "Kanban Board" },
      { slug: "templates-tab", title: "Templates" },
      { slug: "global-variables-tab", title: "Variables" },
      { slug: "chat-tab", title: "Chat" },
      { slug: "drive-tab", title: "Drive" },
      { slug: "credentials-tab", title: "Credentials" },
      { slug: "vectorstores-tab", title: "Vectorstores" },
      { slug: "mcp-tab", title: "MCP / A2A" },
      { slug: "traces-tab", title: "Traces" },
      { slug: "alerts-tab", title: "Alerts" },
      { slug: "analytics-tab", title: "Analytics" },
      { slug: "dashboard-tab", title: "Dashboard" },
      { slug: "evals-tab", title: "Evals" },
      { slug: "teams-tab", title: "Teams" },
      { slug: "datatable-tab", title: "DataTable" },
      { slug: "scheduled-tab", title: "Scheduled" },
      { slug: "logs-tab", title: "Logs" },
    ],
  },
};

export function getDocPath(categoryId: string, slug: string, section?: string): string {
  return `/docs/${categoryId}/${slug}${section ? `#${section}` : ""}`;
}

export function getPrevNextDoc(
  currentPath: string
): { prev: { path: string; title: string } | null; next: { path: string; title: string } | null } {
  const items = getAllDocItems();
  const normalized = currentPath.replace(/^\//, "").replace(/\/$/, "").replace(/^docs\//, "");
  const idx = items.findIndex((i) => `${i.categoryId}/${i.slug}` === normalized);
  if (idx < 0) return { prev: null, next: null };
  const prevItem = idx > 0 ? items[idx - 1] : null;
  const nextItem = idx >= 0 && idx < items.length - 1 ? items[idx + 1] : null;
  return {
    prev: prevItem ? { path: getDocPath(prevItem.categoryId, prevItem.slug), title: prevItem.title } : null,
    next: nextItem ? { path: getDocPath(nextItem.categoryId, nextItem.slug), title: nextItem.title } : null,
  };
}

export function getAllDocItems(
  extraCategories: Record<string, DocCategory> = {},
): DocSearchItem[] {
  const items: DocSearchItem[] = [];
  const categories = { ...DOCS_MANIFEST, ...extraCategories };
  for (const [categoryId, category] of Object.entries(categories)) {
    for (const item of category.items) {
      items.push({
        categoryId,
        categoryLabel: category.label,
        slug: item.slug,
        title: item.title,
      });
    }
  }
  return items;
}
