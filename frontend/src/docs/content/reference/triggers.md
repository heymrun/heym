# Triggers

Workflows are started by **trigger nodes** or **entry points**. Each trigger type has its own endpoint or background process.

## Trigger Nodes

Start nodes (no incoming edges) that initiate execution:

| Node Type | Description |
|-----------|-------------|
| [Input](../nodes/input-node.md) (textInput) | HTTP entry point. Receives `body`, `headers`, `query` from requests. |
| [Cron](../nodes/cron-node.md) | Runs on a schedule (cron expression, e.g. `0 * * * *` for hourly). |
| [Telegram Trigger](../nodes/telegram-trigger-node.md) | Starts when Telegram sends a bot webhook update to the node-specific webhook URL. |
| [Discord Trigger](../nodes/discord-trigger-node.md) | Starts when Discord sends an Interactions API webhook to the node-specific endpoint. |
| [IMAP Trigger](../nodes/imap-trigger-node.md) | Polls an IMAP mailbox and starts once for each newly detected email. |
| [Gmail Trigger](../nodes/gmail-trigger-node.md) | Polls a Gmail mailbox, tab or label through the Gmail API and starts once for each new email. |
| [Outlook Trigger](../nodes/outlook-trigger-node.md) | Polls an Outlook or Microsoft 365 mailbox, Focused Inbox or folder through Microsoft Graph and starts once for each new or flagged email. |
| [Google Drive Trigger](../nodes/google-drive-trigger-node.md) | Polls a Drive folder or file and starts once per created, updated, or deleted file. |
| [Google Sheets Trigger](../nodes/google-sheets-trigger-node.md) | Polls a sheet tab and starts once per added, updated, or deleted row. |
| [Heym Trigger](../nodes/heym-trigger-node.md) | Starts when Heym publishes a platform event. Events in one dispatch window arrive together as an array. |
| [WebSocket Trigger](../nodes/websocket-trigger-node.md) | Opens an outbound client connection to an external socket and starts on selected socket events. |
| [File Upload Trigger](../nodes/file-upload-trigger-node.md) | Mints a single-use upload URL and starts when a caller posts a large multipart file. |
| [RabbitMQ](../nodes/rabbitmq-node.md) (receive) | Starts when a message is consumed from a RabbitMQ queue. |
| [Slack Trigger](../nodes/slack-trigger-node.md) | Starts when Slack sends an event via the Events API webhook. |

## Entry Points

| Trigger | Endpoint / Source | Auth |
|---------|-------------------|------|
| **Webhook/API** | `POST /api/workflows/{id}/execute` | `anonymous` / `jwt` / `header_auth` |
| **MCP** | `POST /api/mcp`, `/tools/call`, `/message`, `/sse` | `X-MCP-Key` header or `Authorization: Bearer` (headers only) |
| **Portal** | `POST /api/portal/{slug}/execute` | Portal session token |
| **Board** | [Board](../tabs/board-tab.md) card move / follow-up run into a column with a workflow chain (`trigger_source="board"`) | JWT (runs as the user who moved, ran or answered the card) |
| **Cron** | Cron scheduler (runs every 60s, evaluates cron expressions) | N/A |
| **IMAP** | IMAP trigger manager (leader worker, per-node polling interval) | IMAP username/password |
| **Gmail** | Gmail trigger manager (leader worker, per-node polling interval) | Gmail OAuth2 credential |
| **Outlook** | Outlook trigger manager (leader worker, per-node polling interval) | Outlook Mail OAuth2 credential |
| **Google Drive / Sheets** | Google trigger poller (leader worker, per-node polling interval) | Google OAuth2 credential |
| **WebSocket** | Outbound WebSocket trigger manager (leader worker, persistent client connections) | Optional per-node headers |
| **File Upload** | `POST /api/file-intake/u/{token}` after a slot is minted | Single-use capability token |
| **RabbitMQ** | RabbitMQ consumer (leader worker) | N/A |
| **Slack** | `POST /api/slack/webhook/{node_id}` | HMAC-SHA256 signing secret |
| **Discord** | `POST /api/discord/webhook/{node_id}` | Ed25519 application public key |
| **Telegram** | `POST /api/telegram/webhook/{node_id}` | Required `x-telegram-bot-api-secret-token` |
| **Editor** | Same as Webhook, via `workflowStore.executeWorkflow` | JWT |

### Webhook / API

- **Endpoint**: `POST /api/workflows/{workflow_id}/execute`
- **Input**: Request body is passed as `body` to textInput nodes
- **Body mode**: Workflows can use `defined` field-shaped examples or `generic` raw JSON examples in the editor and cURL dialog
- **Auth**: Configured per workflow (`auth_type`, `allow_anonymous`)

See [Webhooks](./webhooks.md) for details on TTL, cache, rate limiting, and auth.

### MCP

Workflows with `mcp_enabled=true` appear as tools to MCP clients. Tool name is derived from the workflow name. See [MCP Tab](../tabs/mcp-tab.md).

### Portal

Public chat UI at `/chat/{slug}`. See [Portal](./portal.md) for details.

### Cron

The cron scheduler runs every 60 seconds, finds workflows with active `cron` nodes, evaluates cron expressions, and runs matching workflows. Input includes `{"triggered_by": "cron"}`.

### IMAP

The IMAP trigger manager runs in the leader worker and checks active `imapTrigger` nodes on their configured `pollIntervalMinutes`. Each node stores an IMAP cursor (`UIDVALIDITY` + last seen UID, and which mailbox it belongs to; pointing the node at another mailbox takes a new baseline). Input includes `email` (with its `uid` and `uidvalidity`), `triggered_by: "imap"`, `trigger_node_id`, and `triggered_at`. The input carries attachment metadata only, never file contents. With **Download attachments to Drive** on, the trigger node fetches the email again by UID during the run and saves its attachments to Heym Drive, so those runs stay on the [main instance](./cluster.md).

### Gmail

The Gmail trigger manager runs in the leader worker and checks active `gmailTrigger` nodes on their `pollIntervalMinutes`. Each node stores a cursor in the database: the Gmail history id it has read up to, and which account it belongs to. Each email is taken by moving the cursor before its run starts, so it runs once across every worker and instance. Input includes `email` (with its Gmail `id`, `threadId` and `labelIds`), `triggered_by: "gmail"`, `trigger_node_id`, and `triggered_at`. After the run has started, the node's after-run action (mark read, archive, move to Trash) is applied. With **Download attachments to Drive** on, the trigger node fetches the email again by its Gmail id during the run, so those runs stay on the [main instance](./cluster.md).

### Outlook

The Outlook trigger manager runs in the leader worker and checks active `outlookTrigger` nodes on their `pollIntervalMinutes`. Microsoft Graph has no mailbox-wide history id, so each node keeps a small snapshot in the database: by default the received time it has read up to plus the emails seen in the last 10 minutes, and with **Flagged email only** the flagged emails of the mailbox. Each email is taken by updating the snapshot before its run starts, so it runs once across every worker and instance; if the run cannot start, the snapshot is put back and the next poll tries again. Input includes `email` (with its Outlook `id`, `conversationId`, `folderId` and `flagged`), `triggered_by: "outlook"`, `trigger_node_id`, and `triggered_at`. After the run has started, the node's after-run action (mark read, move to Archive, move to Deleted Items) is applied. With **Download attachments to Drive** on, the trigger node fetches the email again by its Outlook id during the run, so those runs stay on the [main instance](./cluster.md).

### Google Drive and Google Sheets

The Google trigger poller runs in the leader worker and checks active `googleDriveTrigger` and `googleSheetsTrigger` nodes on their `pollIntervalMinutes`. Each node keeps a snapshot in the database: file metadata for Drive, keyed fingerprints of cells for Sheets (never cell values). Polls are claimed per node and each change is consumed with a compare-and-swap, so a change starts one run across every worker and instance. Input includes `change`, `triggered_by` (`"google_drive"` or `"google_sheets"`), `trigger_node_id`, and `triggered_at`.

### Heym Platform Events

The Heym event dispatcher polls the `heym_events` log every 5 seconds and delivers matching events to active `heymTrigger` nodes. Delivery is claimed per (event, workflow, node) through a unique constraint, so an event fires exactly once per subscribing node across every worker, container, and machine. Every event claimed in one pass is delivered in a single run: input includes `events` (always an array, oldest first), `count`, `triggered_by: "heym_event"`, `trigger_node_id`, and `triggered_at`. Only events published in the last 5 minutes are dispatched, which stops an outage from replaying a backlog; events are retained for 7 days.

### WebSocket

The WebSocket trigger manager runs in the leader worker and keeps one outbound client connection per active [WebSocket Trigger](../nodes/websocket-trigger-node.md) node. It can emit runs for `onMessage`, `onConnected`, and `onClosed`. Input includes `eventName`, `url`, `triggered_by: "websocket"`, `trigger_node_id`, and one of `message`, `connection`, or `close`.

### File Upload

The [File Upload Trigger](../nodes/file-upload-trigger-node.md) mints a TTL-bounded, single-use
upload slot when the workflow is invoked through the API, MCP, or canvas. Uploading multipart form
data to `POST /api/file-intake/u/{token}` consumes the slot, stores the file as a Drive file, and
starts the workflow synchronously. Input includes `file`, `uploaded_at`,
`triggered_by: "file_upload"`, and upload metadata. Set `Accept: text/event-stream`
to receive [heartbeats and the final result](./sse-streaming.md#file-uploads-and-run-widgets)
without leaving a long-running request silent.

### Telegram

Telegram sends bot webhook updates to `POST /api/telegram/webhook/{node_id}`. The payload is passed into the workflow as `update`, `message`, optional `callback_query`, sanitized `headers`, `triggered_by`, `trigger_node_id`, and `triggered_at`. The trigger node requires a `telegram` credential with a non-empty `secret_token`, and Heym verifies `x-telegram-bot-api-secret-token` before execution (returning `400` if the credential or secret token is missing, or `403` if the header does not match).

### Discord

Discord sends interaction webhooks to `POST /api/discord/webhook/{node_id}`. The payload is passed into the workflow as `interaction`, `type`, `data`, sanitized `headers`, `triggered_by`, `trigger_node_id`, and `triggered_at`. Heym verifies the request using Ed25519 and the selected `discord_trigger` credential's application public key before execution.

### RabbitMQ

The RabbitMQ consumer starts when the leader worker initializes. Workflows with `rabbitmq` nodes where `rabbitmqOperation === "receive"` get a consumer. Input includes `message_data` (body, headers, routing_key, etc.) and `triggered_by: "rabbitmq"`.

## Pausing a Trigger

A trigger is paused when someone [disables its node](./canvas-features.md#enable--disable), when an administrator uses [Pause triggers](../tabs/workflows-tab.md#instance-administration), or when its owner's account is [deactivated](./security.md#account-deactivation). What a pause stops depends on how the trigger starts runs:

| Trigger | While paused |
|---------|--------------|
| Cron, IMAP, Gmail, Outlook, Google Drive, Google Sheets, Heym, WebSocket, RabbitMQ (receive) | Starts no runs |
| Slack, through the credential's events URL `/api/slack/events/{credential_id}` | Starts no runs |
| Slack, through the node's own webhook URL | A verified request still starts the workflow |
| Telegram, Discord | A verified request still starts the workflow |
| File Upload | An upload link that was already issued still starts the workflow, once, until it expires |

A run that starts this way uses the workflow owner's credentials as usual. The paused trigger itself is skipped like any disabled node, so its message, event or file does not reach the downstream nodes.

To stop these runs completely:

- **Telegram, Discord, Slack webhook URL**: remove the trigger node and save, or delete the workflow.
- **File Upload**: delete the workflow, or wait until its links expire (60 minutes by default, 7 days at most). Removing the trigger node does not end links that were already issued.

A pause never blocks API, Portal, MCP, manual, or sub-workflow calls.

## Concurrency Limit

A workflow with a [concurrency limit](./webhooks.md#concurrency-limit-and-queued-runs) queues production runs from every entry point above when its slots are full, first in, first out, across all instances. How a caller learns the result depends on the entry point:

| Entry point | While the run waits |
|-------------|---------------------|
| Webhook / API | `202 Accepted` with an `execution_id` and a status URL |
| SSE streaming, Quick Drawer, Portal chat | The stream stays open and sends `queued` events |
| Portal without streaming | The request waits for the result |
| MCP | A `queued` result to poll with `heym_execution_status` |
| Cron, IMAP, Gmail, Outlook, Google Drive / Sheets, WebSocket, RabbitMQ, Slack, Discord, Telegram, Heym events, error workflows, Dashboard run widgets | The trigger waits for the result, as long as a run on another [instance](./cluster.md) would. The run executes either way and is written to history |

When the queue is full, the run does not start and history records it as `queue_full`. Editor test runs, sub-workflow calls ([Execute](../nodes/execute-node.md) node and agent workflow tools), [Evals](../tabs/evals-tab.md), chat build-mode test runs and review resumes are never queued. [Board](../tabs/board-tab.md) card runs, [File Upload](../nodes/file-upload-trigger-node.md) runs, runs started by the AI assistant's run-workflow tool, and alert notify workflows also start without waiting for a slot.

## trigger_source

Execution history records `trigger_source` for every entry point:

| Value | When |
|-------|------|
| `"API"` | Webhook / API call with no explicit header (default) |
| `"Canvas"` | Run from the workflow editor canvas |
| `"Quick Drawer"` | Run from the editor quick-drawer panel, including file runs uploaded from its drop zone |
| `"cron"` | Cron scheduler |
| `"imap"` | IMAP trigger manager |
| `"gmail"` | Gmail trigger manager |
| `"outlook"` | Outlook trigger manager |
| `"google_drive"` | Google Drive Trigger poller |
| `"google_sheets"` | Google Sheets Trigger poller |
| `"websocket"` | Outbound WebSocket trigger manager |
| `"file_upload"` | File Upload Trigger upload endpoint (links minted over HTTP, MCP, or the canvas) |
| `"dashboard"` | Dashboard widget runs, and uploads from a file drop widget |
| `"telegram"` | Telegram bot webhook |
| `"Discord"` | Discord interactions webhook |
| `"MCP"` | MCP tool call |
| `"portal"` | Portal execute |
| `"dashboard_chat"` | AI assistant chat |
| `"AI Agents"` | Sub-workflow invoked by an AI agent node |
| `"SUB_WORKFLOW"` | Sub-workflow invoked by an Execute Workflow node |
| custom | Any value sent in `X-Trigger-Source` header or `trigger_source` query/body param |
| (not set) | RabbitMQ consumer |

## Inputs by Trigger

- **HTTP/Webhook**: `body`, `headers`, `query` from the request
- **Cron**: `{"triggered_by": "cron"}`
- **Telegram**: `update` + `message` + optional `callback_query` + sanitized `headers` + `triggered_by: "telegram"` + `trigger_node_id` + `triggered_at`
- **Discord**: `interaction` + `type` + `data` + sanitized `headers` + `triggered_by: "Discord"` + `trigger_node_id` + `triggered_at`
- **IMAP**: `email` (including `uid` and `uidvalidity`) + `triggered_by: "imap"` + `trigger_node_id` + `triggered_at`
- **Gmail**: `email` (including `id`, `threadId` and `labelIds`) + `triggered_by: "gmail"` + `trigger_node_id` + `triggered_at`
- **Outlook**: `email` (including `id`, `conversationId`, `folderId` and `flagged`) + `triggered_by: "outlook"` + `trigger_node_id` + `triggered_at`
- **Google Drive / Sheets**: `change` + `triggered_by: "google_drive"` or `"google_sheets"` + `trigger_node_id` + `triggered_at`
- **WebSocket**: `eventName` + `url` + `triggered_by: "websocket"` + `message` / `connection` / `close`
- **File Upload**: `file` + `uploaded_at` + `triggered_by: "file_upload"`
- **RabbitMQ**: `message_data` + `triggered_by: "rabbitmq"`
- **Slack**: `event` (full Slack event object) + `headers` (sanitized) + `triggered_by: "Slack"` + `trigger_node_id`
- **Portal**: `body.inputs` + optional `conversation_history`

## Related

- [Webhooks](./webhooks.md) – Webhook TTL, cache, rate limit, auth
- [Workflow Structure](./workflow-structure.md) – Nodes and edges
- [Node Types](./node-types.md) – [Input](../nodes/input-node.md), [Cron](../nodes/cron-node.md), [Telegram Trigger](../nodes/telegram-trigger-node.md), [IMAP Trigger](../nodes/imap-trigger-node.md), [Gmail Trigger](../nodes/gmail-trigger-node.md), [Outlook Trigger](../nodes/outlook-trigger-node.md), [Google Drive Trigger](../nodes/google-drive-trigger-node.md), [Google Sheets Trigger](../nodes/google-sheets-trigger-node.md), [Heym Trigger](../nodes/heym-trigger-node.md), [WebSocket Trigger](../nodes/websocket-trigger-node.md), [File Upload Trigger](../nodes/file-upload-trigger-node.md), [RabbitMQ](../nodes/rabbitmq-node.md)
- [Discord Trigger](../nodes/discord-trigger-node.md) – Discord interactions webhook trigger
- [Quick Start](../getting-started/quick-start.md) – Build a workflow with Input
- [Portal](./portal.md) – Portal trigger and chat UI
- [Execution History](./execution-history.md) – View past runs and trigger_source
