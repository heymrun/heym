# Node Types

Heym provides a variety of node types for building workflows. Use [expressions](./expression-dsl.md) like `$input.text` and `$nodeLabel.field` in node configuration.

## Trigger Nodes

| Node | Description | Outputs |
|------|-------------|---------|
| [Input](../nodes/input-node.md) | Text entry point for the workflow (HTTP/[webhook](./webhooks.md)) | 1 |
| [Cron](../nodes/cron-node.md) | Trigger on a schedule (cron expression) | 1 |
| [Telegram Trigger](../nodes/telegram-trigger-node.md) | Trigger when a Telegram bot webhook update arrives | 1 |
| [Slack Trigger](../nodes/slack-trigger-node.md) | Trigger when Slack sends an Events API webhook | 1 |
| [Discord Trigger](../nodes/discord-trigger-node.md) | Trigger when Discord sends an application interaction webhook | 1 |
| [IMAP Trigger](../nodes/imap-trigger-node.md) | Trigger when a new email arrives in an IMAP mailbox | 1 |
| [Gmail Trigger](../nodes/gmail-trigger-node.md) | Trigger when a new email arrives in a Gmail mailbox, tab or label; can mark it read, archive it or move it to Trash | 1 |
| [Outlook Trigger](../nodes/outlook-trigger-node.md) | Trigger when a new or flagged email arrives in an Outlook or Microsoft 365 mailbox, Focused Inbox or folder; can mark it read, archive it or move it to Deleted Items | 1 |
| [Google Drive Trigger](../nodes/google-drive-trigger-node.md) | Trigger when a file is created, updated, or deleted in a Drive folder | 1 |
| [Google Sheets Trigger](../nodes/google-sheets-trigger-node.md) | Trigger when a row is added, updated, or deleted in a sheet | 1 |
| [Heym Trigger](../nodes/heym-trigger-node.md) | Trigger when Heym publishes a platform event (batched array) | 1 |
| [WebSocket Trigger](../nodes/websocket-trigger-node.md) | Trigger from an outbound connection to an external WebSocket server | 1 |
| [File Upload Trigger](../nodes/file-upload-trigger-node.md) | Mint a single-use upload link and start when a large file is uploaded | 1 |
| [RabbitMQ](../nodes/rabbitmq-node.md) | Trigger when a message is received from a queue | 1 |
| [Error Handler](../nodes/error-handler-node.md) | Run when any node errors (no incoming edge) | 1 |

See [Triggers](./triggers.md) for all entry points.

## AI Nodes

| Node | Description | Inputs | Outputs |
|------|-------------|--------|---------|
| [LLM](../nodes/llm-node.md) | Process text with a language model | 1 | 1 |
| [Decision](../nodes/decision-node.md) | Ask a decision model typed questions and branch on the probabilities it returns | 1 | 1 |
| [AI Agent](../nodes/agent-node.md) | LLM with tool calling, skills, MCP, optional [human review](./human-in-the-loop.md), and optional [persistent memory graph](./agent-persistent-memory.md). See [Agent Architecture](./agent-architecture.md). | 1 | 1, plus optional `review` output |
| [Codex](../nodes/codex-node.md) | Run the local Codex CLI against a GitHub repository using a ChatGPT/Codex access token | 1 | 1, plus `question` output |
| [OpenCode Go](../nodes/opencode-go-node.md) | Run the OpenCode CLI against a GitHub repository in a hardened container using an OpenCode Go gateway API key | 1 | 1 |
| [MCP Call](../nodes/mcp-call-node.md) | Call a specific MCP tool directly without an LLM selecting it | 1 | 1 |
| [RAG / Vector Store](../nodes/rag-node.md) | Insert, upsert, delete, or search (vector or hybrid vector + BM25) in a Qdrant or Postgres (pgvector) [vector store](../tabs/vectorstores-tab.md) for RAG | 1 | 1 |

## Logic Nodes

| Node | Description | Inputs | Outputs |
|------|-------------|--------|---------|
| [Condition](../nodes/condition-node.md) | Branch based on if/else | 1 | 2 (true/false) |
| [Switch](../nodes/switch-node.md) | Route by matching a value to cases | 1 | n |
| [Merge](../nodes/merge-node.md) | Wait for multiple inputs and merge | n | 1 |
| [Loop](../nodes/loop-node.md) | Iterate over an array | 1 | 2 (loop/done) |
| [Approval](../nodes/approval-node.md) | Ask a person to approve, pick an answer or fill in a form, and wait | 1 | 3 (output/rejected/hitl) |

## Data Nodes

| Node | Description | Inputs | Outputs |
|------|-------------|--------|---------|
| [Set](../nodes/set-node.md) | Transform and map data | 1 | 1 |
| [Converter](../nodes/converter-node.md) | Convert data between formats (CSV, JSON, XML), OCR images or PDFs to text, transcribe audio to text, and turn text into speech | 1 | 1 |
| [Code](../nodes/code-node.md) | Run Python in a disposable, network-isolated sandbox with its own requirements.txt | 1 | 1 |
| [Variable](../nodes/variable-node.md) | Set or get a variable (workflow-local or [global](./global-variables.md)) | 1 | 1 |
| [Execute](../nodes/execute-node.md) | Call another workflow | 1 | 1 |
| [Heym](../nodes/heym-node.md) | Read Heym workflows, execution history, and kanban boards, or send a message to Heym Chat | 1 | 1 (2 with Send Chat Message) |

## Integration Nodes

| Node | Description | Inputs | Outputs |
|------|-------------|--------|---------|
| [HTTP](../nodes/http-node.md) | Make HTTP requests (cURL) | 0 or 1 | 1 |
| [WebSocket Send](../nodes/websocket-send-node.md) | Connect to an external WebSocket and send one message | 1 | 1 |
| [Telegram](../nodes/telegram-node.md) | Send Telegram bot messages | 1 | 1 |
| [Slack](../nodes/slack-node.md) | Send Slack messages | 1 | 1 |
| [Discord](../nodes/discord-node.md) | Send Discord webhook messages | 1 | 1 |
| [Send Email](../nodes/send-email-node.md) | Send emails via SMTP | 1 | 1 |
| [Gmail Send](../nodes/gmail-send-node.md) | Send emails from a Gmail account, optionally as one of its Send mail as addresses | 1 | 1 |
| [Outlook Send](../nodes/outlook-send-node.md) | Send emails from an Outlook or Microsoft 365 mailbox, optionally as an alias or shared mailbox | 1 | 1 |
| [Redis](../nodes/redis-node.md) | Redis operations (set, get, hasKey, deleteKey) | 1 | 1 |
| [Grist](../nodes/grist-node.md) | Read/write Grist spreadsheets | 1 | 1 |
| [GitHub](../nodes/github-node.md) | Manage repositories, users, issues, pull requests, reviews, releases, Actions workflows, and files through the GitHub REST API | 1 | 1 |
| [Jira](../nodes/jira-node.md) | Manage Jira projects, issues, comments, attachments, users, notifications, and workflow transitions through the Jira REST API | 1 | 1 |
| [Linear](../nodes/linear-node.md) | Manage Linear teams, projects, issues, workflow states, and comments through GraphQL | 1 | 1 |
| [Google Sheets](../nodes/google-sheets-node.md) | Read/write Google Sheets via OAuth2 | 1 | 1 |
| [Google Drive](../nodes/google-drive-node.md) | List, download, update, and delete Google Drive files via OAuth2 | 1 | 1 |
| [Google Meet](../nodes/google-meet-node.md) | Read availability and create, update or delete Meet invitations | 1 | 1 |
| [Outlook Calendar](../nodes/outlook-calendar-node.md) | Read Outlook or Microsoft 365 availability and create, update or delete invitations with Teams links | 1 | 1 |
| [BigQuery](../nodes/bigquery-node.md) | Run SQL queries and insert rows in BigQuery | 1 | 1 |
| [Supabase](../nodes/supabase-node.md) | Query and mutate Supabase tables through PostgREST | 1 | 1 |
| [ClickHouse](../nodes/clickhouse-node.md) | Run SQL, CRUD, and count operations against ClickHouse | 1 | 1 |
| [Notion](../nodes/notion-node.md) | Manage Notion databases, data sources, pages, and blocks | 1 | 1 |
| [Sentry](../nodes/sentry-node.md) | Manage Sentry organizations, projects, teams, issues, events, and releases | 1 | 1 |
| [Amazon S3](../nodes/amazon-s3-node.md) | Manage buckets and folders; list, upload, download, copy, and delete objects | 1 | 1 |
| [DataTable](../nodes/datatable-node.md) | Read/write Heym DataTables (first-party storage) | 1 | 1 |
| [Drive](../nodes/drive-node.md) | Manage Drive files: delete, set password, TTL, max downloads, team share/unshare | 1 | 1 |

## Automation Nodes

| Node | Description | Inputs | Outputs |
|------|-------------|--------|---------|
| [Crawler](../nodes/crawler-node.md) | Scrape web pages with FlareSolverr | 1 | 1 |
| [Playwright](../nodes/playwright-node.md) | Browser automation with AI step and Auto Heal | 1 | 1 |

## Utility Nodes

| Node | Description | Inputs | Outputs |
|------|-------------|--------|---------|
| [Wait](../nodes/wait-node.md) | Delay execution | 1 | 1 |
| [Output](../nodes/output-node.md) | Output endpoint | 1 | 1 |
| [JSON output mapper](../nodes/json-output-mapper-node.md) | Map fields to a JSON object; sole terminal = top-level webhook/run body | 1 | 0 |
| [HTML output mapper](../nodes/html-output-mapper-node.md) | Render an HTML page; sole terminal = webhook responds with text/html | 1 | 0 |
| [Chart Output](../nodes/chart-output-node.md) | Terminal dashboard widget output that maps upstream rows into chart payloads | 1 | 0 |
| [Sticky Note](../nodes/sticky-note-node.md) | Add markdown notes to the canvas (not executed) | 0 | 0 |
| [Console Log](../nodes/console-log-node.md) | Log to backend console | 1 | 1 |
| [Disable Node](../nodes/disable-node.md) | Disable another node in the workflow | 1 | 1 |
| [Enable Node](../nodes/enable-node.md) | Enable a disabled node in the workflow | 1 | 1 |
| [Throw Error](../nodes/throw-error-node.md) | Stop workflow with error response | 1 | 0 |

## Plugin Nodes

Plugin nodes are provided by plugins installed on the instance. Each installed
plugin appears in the palette under **Plugins** with its own name; under the hood
it maps to one of these two node types.

| Node | Description | Inputs | Outputs |
|------|-------------|--------|---------|
| [Plugin](../nodes/plugin-node.md) | Custom action provided by an installed plugin | 1 | 1 |
| [Plugin Trigger](../nodes/plugin-trigger-node.md) | Custom trigger provided by an installed plugin | 0 | 1 |

## Related

- [Canvas Features](./canvas-features.md) – Data pin, execution logs, enable/disable, extract to sub-workflow
- [Agent Node](../nodes/agent-node.md) – Detailed reference for the AI Agent node
- [Agent Architecture](./agent-architecture.md) – Sub-agents, orchestrator, skills, MCP, tool calling
- [Agent Persistent Memory](./agent-persistent-memory.md) – Per-node knowledge graph, sharing, and background extraction
- [Human-in-the-Loop](./human-in-the-loop.md) – Pause a run until a person decides
- [Expression DSL](./expression-dsl.md) – Referencing data in node config
- [Expression Evaluation Dialog](./expression-evaluation-dialog.md) – Expandable editor with live backend preview
- [File Upload Trigger](../nodes/file-upload-trigger-node.md) – Accept large multipart uploads through single-use links
- [WebSocket Trigger](../nodes/websocket-trigger-node.md) – Realtime outbound socket trigger
- [WebSocket Send](../nodes/websocket-send-node.md) – Push messages to external sockets
- [Workflow Structure](./workflow-structure.md) – JSON format for nodes and edges
- [Triggers](./triggers.md) – All workflow entry points
- [Credentials Tab](../tabs/credentials-tab.md) – Add API keys for LLM, HTTP, and other nodes
- [Credentials Sharing](./credentials-sharing.md) – Share credentials with other users
- [Portal](./portal.md) – Expose workflows as public chat UIs
- [Vectorstores Tab](../tabs/vectorstores-tab.md) – Create vector stores for RAG nodes
