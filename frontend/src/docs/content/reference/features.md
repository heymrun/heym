# Heym Full Feature Set

A comprehensive overview of all Heym capabilities. Each section describes a feature or concept in a few sentences. 

---

## Getting Started

### [Introduction](../getting-started/introduction.md)

Heym is infrastructure for running and governing AI agents in production. You build agentic systems on a visual canvas and run them with confidence: orchestrate agents, automate business processes, inspect every execution, and keep humans in control on your own infrastructure. It supports visual workflows, AI-powered nodes ([LLM](../nodes/llm-node.md), [Agent Node](../nodes/agent-node.md), [Qdrant RAG](../nodes/rag-node.md)), an [AI Assistant](./ai-assistant.md), integrations ([HTTP](../nodes/http-node.md), [GitHub](../nodes/github-node.md), [Jira](../nodes/jira-node.md), [Notion](../nodes/notion-node.md), [WebSocket Send](../nodes/websocket-send-node.md), [Telegram](../nodes/telegram-node.md), [Slack](../nodes/slack-node.md), inbound [IMAP Trigger](../nodes/imap-trigger-node.md), [Gmail Trigger](../nodes/gmail-trigger-node.md) and [Outlook Trigger](../nodes/outlook-trigger-node.md) email, [Google Drive Trigger](../nodes/google-drive-trigger-node.md) and [Google Sheets Trigger](../nodes/google-sheets-trigger-node.md) changes, outbound [Send Email](../nodes/send-email-node.md), [Gmail Send](../nodes/gmail-send-node.md) and [Outlook Send](../nodes/outlook-send-node.md)), scheduling with [Cron](../nodes/cron-node.md), and [Portal](./portal.md) chat portals for end users.

See also [Core Concepts](../getting-started/core-concepts.md), [Node Types](./node-types.md), and [Third-Party Integrations](./integrations.md).

### [Why Heym](../getting-started/why-heym.md)

Why Heym walks the agent lifecycle (build, orchestrate, run, observe, evaluate, control, expose) and shows what one self-hosted runtime handles at each stage. That covers the [LLM](../nodes/llm-node.md) node and [Agent Node](../nodes/agent-node.md) with tool calling, Python tools, [MCP](../tabs/mcp-tab.md) connections, skills, and multi-agent orchestration; triggers, retries, and [load distribution](./cluster.md); [Traces](../tabs/traces-tab.md) with per-run USD cost and OpenTelemetry export; [Evals](../tabs/evals-tab.md); [human review checkpoints](./human-in-the-loop.md), guardrails, SSO, and an audit trail; and REST, MCP, and Portal endpoints. A capability comparison with n8n, Zapier, and Make.com closes the page.

See also [Agent Node](../nodes/agent-node.md), [LLM](../nodes/llm-node.md), [Qdrant RAG](../nodes/rag-node.md), and [Agent Architecture](./agent-architecture.md).

### [Quick Start](../getting-started/quick-start.md)

Get your first workflow running in minutes: create a workflow from the [Workflows](../tabs/workflows-tab.md) tab, add an [Input](../nodes/input-node.md) node, an [LLM](../nodes/llm-node.md) node, and an [Output](../nodes/output-node.md) node, then connect them. Configure the [LLM](../nodes/llm-node.md) with a credential and set `userMessage` to `$input.text`; use Run or the [AI Assistant](./ai-assistant.md) to execute or generate workflows with natural language.

Pairs naturally with [Input](../nodes/input-node.md), [LLM](../nodes/llm-node.md), [Output](../nodes/output-node.md), and [Expression DSL](./expression-dsl.md).

### [Core Concepts](../getting-started/core-concepts.md)

Workflows are directed graphs of nodes connected by edges; execution flows from trigger nodes ([Input](../nodes/input-node.md), [Cron](../nodes/cron-node.md), [Telegram Trigger](../nodes/telegram-trigger-node.md), [Discord Trigger](../nodes/discord-trigger-node.md), [IMAP Trigger](../nodes/imap-trigger-node.md), [Gmail Trigger](../nodes/gmail-trigger-node.md), [Outlook Trigger](../nodes/outlook-trigger-node.md), [Google Drive Trigger](../nodes/google-drive-trigger-node.md), [Google Sheets Trigger](../nodes/google-sheets-trigger-node.md), [Heym Trigger](../nodes/heym-trigger-node.md), [WebSocket Trigger](../nodes/websocket-trigger-node.md)) through processing nodes to [Output](../nodes/output-node.md) nodes. Each node has a type, data (configuration), and inputs/outputs; edges define data flow. Nodes reference upstream data via [Expression DSL](./expression-dsl.md) expressions such as `$nodeLabel.field`; independent nodes run in [parallel](./parallel-execution.md) automatically.

See also [Triggers](./triggers.md), [Parallel Execution](./parallel-execution.md), and [Workflow Structure](./workflow-structure.md).

### [Running & Deployment](../getting-started/running-and-deployment.md)

Heym provides `run.sh` for local development (database in Docker, FastAPI backend, Vite frontend) and `deploy.sh` for production with Docker Compose. Both use a `.env` file; key variables include `SECRET_KEY`, `ENCRYPTION_KEY`, `DATABASE_URL`, and `ALLOW_REGISTER`. Development runs on configurable frontend and backend ports; production serves the API under `/api` through the frontend container.

See also [Security](./security.md), [Enterprise](./enterprise.md), and [Settings](./user-settings.md).

### [Migrate to Heym](../getting-started/migrate-to-heym.md)

The AI Convert tool turns a workflow from another platform (n8n, Flowise, Dify, Langflow, sim.ai, Activepieces) or a plain-English description into a Heym workflow, streamed live onto a canvas and ready to [download and import](./download-import.md). It runs an AI safety check, then generates the DSL with input and rate limits in place. Open it at [heym.run/convert](https://heym.run/convert).

See also [Quick Start](../getting-started/quick-start.md), [Download & Import](./download-import.md), and [AI Assistant](./ai-assistant.md).

---

## Nodes

### Triggers

#### [Input](../nodes/input-node.md)

The Input node is the entry point for workflows that receive data from the user or API caller. It supports single or multiple input fields and exposes request metadata (headers, query params). Access body fields via `$nodeLabel.body.fieldKey`, headers via `$nodeLabel.headers`, and query via `$nodeLabel.query`.

Pairs naturally with [Condition](../nodes/condition-node.md), [LLM](../nodes/llm-node.md), and [Output](../nodes/output-node.md). For payload references and field access, see [Expression DSL](./expression-dsl.md) and [Webhooks](./webhooks.md).

#### [Cron](../nodes/cron-node.md)

The Cron node triggers a workflow on a schedule using a standard five-field cron expression. No user input is required—the workflow runs automatically at the specified times (e.g. hourly, daily, every 15 minutes). Output is a trigger event with no payload.

See also [Triggers](./triggers.md), [Wait](../nodes/wait-node.md), and [Execution History](./execution-history.md) for scheduled and delayed runs.

#### [IMAP Trigger](../nodes/imap-trigger-node.md)

The IMAP Trigger node polls an inbox on a configurable minute interval and starts a workflow for each newly detected email. It outputs parsed headers, sender and recipient lists, plain-text and HTML bodies, attachment metadata, and a trigger timestamp. With **Download attachments to Drive** on, it also saves each attachment to the workflow owner's [Heym Drive](../tabs/drive-tab.md) and outputs `attachments` (with Drive links) and `file_ids`, so an [Agent](../nodes/agent-node.md), [Converter](../nodes/converter-node.md) or [Drive](../nodes/drive-node.md) node can read invoices, contracts or scans straight from the email. Use it for support inbox triage, mailbox-to-[Slack](../nodes/slack-node.md) routing, invoice and document intake, or email-driven approval flows with [Human-in-the-Loop](./human-in-the-loop.md).

Pairs with [Send Email](../nodes/send-email-node.md), [LLM](../nodes/llm-node.md), and [Slack](../nodes/slack-node.md) for inbound triage and response workflows.

#### [Gmail Trigger](../nodes/gmail-trigger-node.md)

The Gmail Trigger node watches a Gmail or Google Workspace mailbox through the Gmail API with a Google OAuth credential and starts a workflow for each new email, with the same `email` output as the IMAP Trigger plus the Gmail message id, thread id and labels. It can watch the inbox, one inbox tab (Primary, Social, Promotions, Updates, Forums), Important, Starred, Sent, all received mail, or a label; it can limit runs to email sent to chosen aliases (Send mail as, plus addresses, Workspace aliases); and once a run starts it can mark the email read, archive it, or move it to Trash. **Download attachments to Drive** works as on the IMAP Trigger. Use it for Gmail support triage, label-driven invoice intake, and inbox-zero automations. Answer from the same account with [Gmail Send](../nodes/gmail-send-node.md).

#### [Outlook Trigger](../nodes/outlook-trigger-node.md)

The Outlook Trigger node watches an Outlook.com or Microsoft 365 mailbox through Microsoft Graph with a Microsoft OAuth credential and starts a workflow for each new email, with the same `email` output as the IMAP Trigger plus the Outlook message id, conversation id, folder, categories and flag. It can watch the inbox, Focused or Other, high-importance mail, Sent Items, all received mail, or one mail folder; **Flagged email only** starts a run when you flag an email, older ones included; it can limit runs to email sent to chosen aliases; and once a run starts it can mark the email read, move it to Archive, or move it to Deleted Items. **Download attachments to Drive** works as on the IMAP Trigger. Use it for Microsoft 365 support triage, folder-driven invoice intake, and flag-to-task follow-ups. Answer from the same mailbox with [Outlook Send](../nodes/outlook-send-node.md).

#### [Google Drive Trigger](../nodes/google-drive-trigger-node.md)

The Google Drive Trigger node watches a Drive folder, or one file, and starts a workflow once for each file that is created, updated, or deleted. It hands the file's metadata downstream, so a [Google Drive](../nodes/google-drive-node.md) node can read the file and an [LLM](../nodes/llm-node.md) can summarize it. Heym stores file metadata only.

#### [Google Sheets Trigger](../nodes/google-sheets-trigger-node.md)

The Google Sheets Trigger node watches one tab and starts a workflow once for each row that is added, updated, or deleted. It outputs the row's current values and the columns that changed. Set a key column so inserts and sorting are detected correctly. Heym stores keyed fingerprints of cells, never cell values.

#### [Heym Trigger](../nodes/heym-trigger-node.md)

The Heym Trigger node starts a workflow when Heym itself publishes a platform event: `heym.started`, `workflow.created`, `workflow.updated`, or `workflow.deleted`. Delivery is batched - every event published inside one five-second dispatch window arrives in a single run as `$nodeLabel.events`, always an array. Each event is claimed through a unique database constraint, so it fires exactly once per subscribing node no matter how many workers, containers, or machines are running. Use it for workflow change audit trails, deploy announcements, and instance health digests.

Pairs with the [Heym](../nodes/heym-node.md) node to look up the changed workflow, and with [Loop](../nodes/loop-node.md) to act once per event.

#### [Heym](../nodes/heym-node.md)

The Heym node reads workflow data through three operations: `listWorkflows` returns every workflow the run's user can reach with node counts and timestamps, `getWorkflow` returns one workflow's node and edge structure, and `getExecutionHistory` returns execution-history entries newest-first with optional status, time-window, and limit filters, alongside totals grouped by status. Results are scoped to the user the run belongs to, the same user its credentials resolve for: whoever runs it from the canvas, the API, Chat or MCP reads with their own reach, and a Cron, portal, event or other triggered run reads with the workflow owner's reach. Because a **Write** collaborator can add such a trigger, share **Read** with people who should not reach what the owner can. `getWorkflow` returns the full node configuration, which is what makes auditing a workflow for hardcoded keys or tokens possible; it exposes nothing the run's user could not already open in the editor. No credential is required. The board operations `getBoard`, `getBoardColumn` and `getBoardCardId` read kanban boards with board permissions. **Send Chat Message** (`sendChatMessage`) sends a message to Heym Chat, the same assistant as the Chat tab, MCP `heym_chat` and A2A, with the run's user's Chat default model: the person who ran the workflow, or the workflow owner on a Cron or other triggered run. Three switches control it: **Don't save chat history** runs the turn in a temporary conversation that is deleted afterwards, **Continue a conversation** writes into a conversation by its ID and fails when that conversation is gone, and **Don't wait for the reply** lets the workflow move on while the turn finishes in the background. While it waits for the reply and saves chat history, the node has two outputs: OUT for a finished turn and QUESTION when the assistant asks a clarifying question or opens a credential form. Without waiting or without history it has only OUT.

The same node can read a board and its columns, list a column's cards, and fetch a card by UUID. Card reads use board permissions. Each card includes a path that opens its details on the [Board tab](../tabs/board-tab.md#card-details).

#### [WebSocket Trigger](../nodes/websocket-trigger-node.md)

The WebSocket Trigger node opens an outbound client connection to an external WebSocket server and starts the workflow on `onMessage`, `onConnected`, or `onClosed`. It exposes parsed message payloads, reconnect state, close metadata, and the socket URL for downstream expressions.

Pairs with [WebSocket Send](../nodes/websocket-send-node.md), [HTTP](../nodes/http-node.md), and [SSE Streaming](./sse-streaming.md) for realtime integrations.

#### [Telegram Trigger](../nodes/telegram-trigger-node.md)

The Telegram Trigger node receives bot webhook updates and starts the workflow immediately. It exposes the full update payload, the primary message object, callback queries, sanitized headers, and a trigger timestamp. Use it for chatbots, AI assistants in [Telegram](../nodes/telegram-node.md), and button-driven flows.

Pairs with [Telegram](../nodes/telegram-node.md), [Agent Node](../nodes/agent-node.md), and [Webhooks](./webhooks.md) for bot-driven workflows.

#### [Slack Trigger](../nodes/slack-trigger-node.md)

The Slack Trigger node receives Slack Events API webhooks and starts a workflow automatically after verifying the request signature with a Slack Trigger or Slack Bot credential. With a Slack Bot credential it ignores the bot's own posts and edits. It can start on every event, on messages, on direct messages, on reactions, or on mentions of the bot, in all channels or only in the ones you choose. It exposes the event payload and sanitized headers for downstream routing, [LLM](../nodes/llm-node.md)-based classification, and reply flows.

Pairs with [Slack](../nodes/slack-node.md), [Agent Node](../nodes/agent-node.md), and [Third-Party Integrations](./integrations.md).

#### [Discord Trigger](../nodes/discord-trigger-node.md)

The Discord Trigger node receives Discord Interactions API webhooks, verifies Ed25519 signatures with the selected `discord_trigger` credential, and starts the workflow. It exposes the full interaction payload, command data, sanitized headers, and trigger metadata for downstream routing or replies.

Pairs with [Output](../nodes/output-node.md), [Discord](../nodes/discord-node.md), [Agent Node](../nodes/agent-node.md), and [Third-Party Integrations](./integrations.md).

#### [RabbitMQ](../nodes/rabbitmq-node.md)

The RabbitMQ node sends or receives messages from RabbitMQ queues and exchanges. Use it for message-driven workflows and event processing. Send mode publishes a message with optional delay; receive mode acts as a [trigger](./triggers.md) so the workflow starts when a message arrives. Output includes status, message_id, and body.

Pairs with [Condition](../nodes/condition-node.md), [Error Handler](../nodes/error-handler-node.md), and [Parallel Execution](./parallel-execution.md) for event-driven processing.

#### [Error Handler](../nodes/error-handler-node.md)

The Error Handler node runs automatically when any node in the workflow fails. No incoming edges are needed; it is triggered by the engine. Output is `error` with the message, the failed node's label, type and id (`$errorHandler.error.message`, `.error.node_label`, `.error.node_type`, `.error.node_id`), and `message`, the node's `message` field rendered (a canvas node pre-fills it with `$error.message`). Use it to send notifications through [Slack](../nodes/slack-node.md), [Telegram](../nodes/telegram-node.md), or [Send Email](../nodes/send-email-node.md), log errors, or return custom error responses.

As an alternative to handling errors on the canvas, a workflow can also delegate failures to a separate workflow — see [Error Workflow](#error-workflow). If the canvas already contains an Error Handler node, the error workflow is **not** called (the local handler takes precedence).

Common notification targets are [Slack](../nodes/slack-node.md), [Telegram](../nodes/telegram-node.md), and [Send Email](../nodes/send-email-node.md); run details are easier to inspect in [Execution History](./execution-history.md).

### AI

#### [Agent Node](../nodes/agent-node.md)

The AI Agent node is an [LLM](../nodes/llm-node.md) node with tool calling. It can run Python tools, call connected canvas nodes as tools, connect to [MCP](../tabs/mcp-tab.md) servers, use skills (instruction files and optional Python scripts), act as an orchestrator that delegates to other agent nodes, and call other workflows as tools. Output is available as `$nodeLabel.text`. An optional **Extra Body** toggle attaches a JSON object of provider-specific request parameters to every request in the tool-calling loop; it is off by default. An optional **Use Responses API** toggle routes the agent's model calls through the Responses API, which preserves the model's reasoning across tool calls so a reasoning model keeps its chain of thought through a multi-step loop; it is off by default and works with OpenAI and custom credentials.

Canvas node tools let an agent call configured workflow nodes directly from the canvas. Connect a supported node to the agent's tools handle, then mark specific fields as agent-provided with the bot icon. Those fields become tool parameters at runtime, while credentials and unmarked fields stay fixed in the node configuration.

The Skills section now includes **AI Build** for creating new skills, an inline AI edit action for existing skills, per-skill ZIP download, and an optional **Enable Drive files** switch for skills that need to read Heym Drive files at runtime. The Skill Builder modal streams a chat conversation on the left, accepts drag-and-drop files with each fine-tune comment, shows a live read-only preview of generated `SKILL.md` and `.py` files on the right, can download that preview as a ZIP, and saves uploaded fine-tune files back as bundled skill assets through the same ZIP ingestion flow used by manual uploads.

When its input carries a file of the run (uploaded through the workflow's File Upload trigger, written by its nodes, or fetched by a Drive node's Get), the agent opens it in an isolated, network-less Python sandbox with no setting to turn on: it inspects a PDF, spreadsheet, CSV, DOCX or JSON file's structure first and reads only what the task needs, and files it writes are saved to Drive. See [File Analysis](./file-analysis.md).

With **[Agent Persistent Memory](./agent-persistent-memory.md)** enabled, each agent node keeps its own knowledge graph: facts are loaded into the system prompt when non-empty, and successful runs trigger a background merge of new entities and relationships. Sub-agents use separate graphs. You can **share** an agent’s graph with other agents (same or other workflows) with read-only or read/write access from the graph dialog. The canvas brain control opens the graph editor.

Agent nodes can also enter [Human-in-the-Loop](./human-in-the-loop.md) mode. In this mode the agent gets a `request_human_review` tool and can pause at specific approval-required steps, create a one-time public review link, expose a `review` canvas branch for notification flows, and wait until a reviewer approves the Markdown review text, edits it, asks for changes, or rejects it. After a change request the agent revises its text and asks again. The node can name who decides. The node's HITL field acts as approval guidelines for when to ask, while the reviewer-facing summary is generated from each review request. For [MCP](../tabs/mcp-tab.md) tools, Heym uses the model to interpret those written instructions into `always`, `once`, or `never`, so freeform approval language maps to a concrete runtime policy. The run is marked `pending` and resumes from the stored execution snapshot after the decision arrives, and the same agent run can pause more than once if later steps also require review.

Agent nodes automatically compress their accumulated message history when it approaches 80% of the model's context window. The system prompt, first user message, and most recent user message are always preserved; everything in between is summarized using the same model and credential. Compression events are visible in the Debug panel, [Execution History](./execution-history.md), and the [Traces](../tabs/traces-tab.md) tab.

See also [LLM](../nodes/llm-node.md), [Agent Architecture](./agent-architecture.md), [Agent Persistent Memory](./agent-persistent-memory.md), [Human-in-the-Loop](./human-in-the-loop.md), and [File Generation](./file-generation.md).

#### [Codex](../nodes/codex-node.md)

The Codex node runs the OpenAI Codex CLI inside an isolated Heym workspace. It accepts a Codex credential (sign in with ChatGPT to use your subscription without per-token API costs, or paste an access token), a GitHub credential, repository URL, base branch, task prompt, publish mode (`diff_only` or `draft_pr`), branch name, and timeout. The runner clones the repository locally, passes the ChatGPT token bundle or `CODEX_ACCESS_TOKEN` only to the Codex process, and returns a structured summary, validation notes, changed files, diff, usage metadata, and an optional draft PR URL.

When Codex returns `needs_input`, the workflow pauses and exposes the `question` branch. Connect that branch to Slack, email, or another notification node; the public follow-up link resumes the saved execution snapshot after the answer is submitted. The Codex node can also be attached to an AI Agent as a tool, letting the agent delegate coding tasks; as a tool, a `needs_input` result is returned inline to the agent instead of pausing the workflow.

See also [GitHub](../nodes/github-node.md), [Credentials](./credentials.md), [Credentials Sharing](./credentials-sharing.md), and [Node Types](./node-types.md).

#### [OpenCode Go](../nodes/opencode-go-node.md)

The OpenCode Go node runs the OpenCode CLI (Go) against a GitHub repository. Isolation follows the Codex pattern: locally it runs as a host subprocess, while Docker deployments run it inside a hardened sibling container that shares the workspace volume. It accepts an OpenCode Go credential (a gateway API key with an optional base URL), a GitHub credential, repository URL, base branch, task prompt, publish mode, branch name, timeout, and an `opencode-go/<model>` model chosen from a live, searchable model list (with a built-in fallback). Heym performs all git/GitHub operations on the host and never places the GitHub token inside the sandbox; OpenCode only edits files on disk. The node returns a structured summary, validation notes, changed files, diff, and an optional pull request URL. It can be attached to an AI Agent as a tool.

See also [Codex](../nodes/codex-node.md), [GitHub](../nodes/github-node.md), [Credentials](./credentials.md), [Credentials Sharing](./credentials-sharing.md), and [Node Types](./node-types.md).

#### [LLM](../nodes/llm-node.md)

The LLM node processes text with a language model or generates images. It supports text generation, vision (image input), image generation, structured JSON output, provider-native Batch API execution for supported OpenAI and OpenAI-compatible endpoints, and an optional **Use Responses API** toggle that routes the call through the Responses API instead of Chat Completions (off by default; works with OpenAI and custom credentials, and cannot be combined with Batch mode). Configure credential, model, system and user messages, temperature, and max tokens; use [Expression DSL](./expression-dsl.md) in prompts. In batch mode the `userMessage` must resolve to an array, the node emits a `batchStatus` branch with progress updates, and the final output includes per-item batch results. An optional **Extra Body** toggle attaches a JSON object of provider-specific request parameters (for example `{"thinking": {"type": "disabled"}}`) to each API call; it is off by default. Optional [Guardrails](./guardrails.md) block unsafe content before the call.

Pairs naturally with [Qdrant RAG](../nodes/rag-node.md), [Agent Node](../nodes/agent-node.md), [Guardrails](./guardrails.md), and [Expression Evaluation Dialog](./expression-evaluation-dialog.md).

#### [Decision](../nodes/decision-node.md)

The Decision node asks a decision model typed questions about the run's state and returns probabilities instead of prose. A **State** field carries what the model should read — a lone expression keeps its own type, so `$input` sends the object rather than its text — and a list of questions carries the judgments. Questions come in four shapes: **noul** answers whether a condition holds, **choice** picks one option from a set you define and returns the full distribution, **score** rates the state along ordered levels and can land between them, and **box** finds where something is in an image. Turn on **Send images** to attach named images (a URL, a data URL or base64) that join the state under their names, so a question can ask "Is there a dog in `photo`?"; Heym rotates, resizes and re-encodes each image to the provider's limits and adds the provider's image opt-in header. Images and box questions are experimental at TypeSafe. Choice and score answers also carry a confidence, so a [Switch](../nodes/switch-node.md) can route on the answer while a [Condition](../nodes/condition-node.md) gates on how certain it was. **Generate with AI** drafts the state template and the question rows from a plain sentence, and **Custom request body** sends hand-written JSON for an endpoint whose contract differs. The provider response is passed through unchanged, and each call is recorded in [Traces](../tabs/traces-tab.md).

Needs a Decision Model credential; pairs naturally with [Switch](../nodes/switch-node.md), [Condition](../nodes/condition-node.md), and [Agent Node](../nodes/agent-node.md).

#### [RAG / Vector Store](../nodes/rag-node.md)

The RAG / Vector Store node inserts, upserts, deletes, and searches documents in a vector store for retrieval-augmented generation. A Database dropdown selects the backend — **Qdrant** (external server) or **Postgres (pgvector)** (Heym's own database, no external service), defaulting to Qdrant. Choose a vector store from the [Vectorstores](../tabs/vectorstores-tab.md) tab and set the operation to insert, upsert, delete, or search. Upsert and delete address a document by a unique id stored inside the payload — a **Document ID Field** names that field (default `doc_id`) and **Document ID** carries its value — so a document keeps the id your own system already uses: upsert replaces every matching point before storing the new version, and delete reports whether anything matched. Document metadata accepts expressions in its values, so `{"url": "$start.url"}` stores what the run produced. Search supports metadata filters, optional **Hybrid Search** (vector similarity fused with BM25 keyword matching, so exact terms such as IDs and error codes are found next to semantic matches) and optional reranking with Cohere or a Decision Model (which scores every result against the query), and returns an array of results with text, score, metadata, reranked and hybrid flags, and count for use in [LLM](../nodes/llm-node.md) or [Agent Node](../nodes/agent-node.md) flows.

Common downstream nodes are [LLM](../nodes/llm-node.md) and [Agent Node](../nodes/agent-node.md); vector store setup lives in [Vectorstores](../tabs/vectorstores-tab.md).

#### [MCP Call Node](../nodes/mcp-call-node.md)

The MCP Call node calls a specific [MCP](../tabs/mcp-tab.md) tool directly, without an LLM deciding which tool to invoke. Use it when you know exactly which tool to run at design time — for deterministic, single-step MCP tool execution in a workflow. Configure a connection (SSE, Streamable HTTP, or stdio; same fields as the [Agent Node](../nodes/agent-node.md) MCP connection), click **Fetch Tools** to populate a dropdown, select a tool, and fill in argument fields that are auto-rendered from the tool's input schema. SSE and Streamable HTTP also have **OAuth Login** beside **Fetch Tools** when the server requires an interactive sign-in. The login is saved as a credential and can be shared like any other credential. Each argument accepts a static value or a [DSL expression](./expression-dsl.md) such as `$userInput.body.text`. The result is available as `$nodeLabel.result` (JSON object if parseable, otherwise string). The MCP Call node cannot be connected to an [Agent Node](../nodes/agent-node.md) as a canvas tool.

See also [Agent Node](../nodes/agent-node.md), [MCP](../tabs/mcp-tab.md), and [Expression DSL](./expression-dsl.md).

### Logic

#### [Condition](../nodes/condition-node.md)

The Condition node branches the workflow based on an if/else expression. It has two output handles: one for when the condition is truthy and one for falsy. Use comparison and logical operators from the [Expression DSL](./expression-dsl.md) in the condition expression. The node outputs only its `branch`; read earlier nodes' fields by their labels.

See also [Switch](../nodes/switch-node.md), [Throw Error](../nodes/throw-error-node.md), and [Expression DSL](./expression-dsl.md).

#### [Switch](../nodes/switch-node.md)

The Switch node routes execution to different paths by matching a value against cases. Configure an expression to evaluate and a list of case values; each case gets a source handle and a default handle is used for non-matching values. The node outputs its `branch` and `value`, what the expression evaluated to (on `default` it matched no case); read earlier nodes' fields by their labels.

Use [Condition](../nodes/condition-node.md) for binary branching and [Merge](../nodes/merge-node.md) to rejoin routed paths; matching rules are covered in [Expression DSL](./expression-dsl.md).

#### [Merge](../nodes/merge-node.md)

The Merge node waits for multiple parallel inputs and combines them into a single output. Set the number of inputs to wait for; the node produces a merged object once all branches have completed. Use it to join results from parallel branches before continuing; do not use it when parallel branches end in separate Output nodes.

See also [Parallel Execution](./parallel-execution.md), [Loop](../nodes/loop-node.md), and [Output](../nodes/output-node.md) when recombining branches.

#### [Loop](../nodes/loop-node.md)

The Loop node iterates over an array, executing downstream nodes for each item. It requires a back-connection from the last node in the iteration body to advance. Inside the loop body use `item`, `index`, `total`, `isFirst`, and `isLast`; the loop has separate outputs for the iteration path and the done path.

Pairs with [Variable](../nodes/variable-node.md), [Merge](../nodes/merge-node.md), and [Expression DSL](./expression-dsl.md) for iterative workflows.

#### [Approval](../nodes/approval-node.md)

The Approval node asks a person and waits. They approve or reject a text, pick one of up to five answers, or fill in a form of up to ten fields. A yes or an answer leaves through `output`, a no through `rejected`, and nothing behind `output` runs after a no. When an AI node wrote the text, the person can ask for changes: the AI node writes it again and Heym asks once more. The question waits in Heym and, with a Slack Bot credential, also in Slack, and the first answer closes it everywhere. Name who decides, when Heym reminds, and after how long the run ends without an answer.

See also [Human-in-the-Loop](./human-in-the-loop.md), [Slack](../nodes/slack-node.md), and [Dashboard](../tabs/dashboard-tab.md#hitl-widgets).

### Data

#### [Set](../nodes/set-node.md)

The Set node transforms and maps input data to custom output. Define key-value mappings where each value is an [Expression DSL](./expression-dsl.md) expression. Use it for uppercase, substring, concatenation, random numbers, and similar transformations. Access output by key (e.g. `$setNode.keyName`). When connected to an agent as a canvas node tool, mapping values can be marked as agent-provided so the agent fills them at runtime. For calling other workflows use the [Execute](../nodes/execute-node.md) node instead.

See also [Variable](../nodes/variable-node.md), [Execute](../nodes/execute-node.md), and [Expression DSL](./expression-dsl.md).

#### [Converter](../nodes/converter-node.md)

The Converter node converts data between formats without writing code. Text conversions are `csvToJson` (CSV text into an array of row objects, or arrays when there is no header), `jsonToCsv` (an array of objects/rows into CSV text), `xmlToJson` (XML text into an object), and `jsonToXml` (an object into XML text). Configure the conversion direction and source expression; CSV conversions additionally use a delimiter and header handling, and `jsonToCsv` can pin an explicit column order. Quoting, embedded delimiters, and embedded newlines follow RFC 4180. XML attributes use `@` prefixes, text mixed with attributes uses `#text`, repeated elements become arrays, and XML entity expansion is disabled. The same node also works on stored files. `imageToText` and `pdfToText` run Tesseract OCR, reading a file from Heym Drive (`$Upload.file.id` from a File upload trigger, a Drive node result, or an agent's generated file), picking the language automatically from the detected script or using codes you name such as `tur` or `eng+tur`, and normalizing the text to UTF-8 by default with optional NFC normalization and narrower charsets like `cp1254`. `audioToText` is voice transcription: it turns the speech in an mp3, wav, ogg, opus (WhatsApp voice notes), or flac file from Heym Drive into text with a multilingual Whisper model that runs on the Heym instance, detects the spoken language on its own, and needs no credential. `textToAudio` is the other direction: it reads a text of up to 10,000 characters aloud into an mp3 or wav file on Heym Drive, with five female and five male voices in 31 languages, detects the language of the text, and runs offline on the Heym instance without a credential. `fileConvert` rewrites a stored file in another format, documents through pandoc and images through Pillow, and saves the result as a new Drive file without touching the original. The result is available as `$converterNode.result`, with `.language`, `.encoding`, `.page_count`, `.pages`, and `.file` alongside it for OCR runs, `.language`, `.duration_seconds`, `.segments`, and `.file` for `audioToText`, and `.id`, `.filename`, and `.download_url` for `fileConvert` and `textToAudio`.

See also [Set](../nodes/set-node.md), [DataTable](../nodes/datatable-node.md), and [Expression DSL](./expression-dsl.md).

#### [Code](../nodes/code-node.md)

The Code node runs Python you write, with its own `requirements.txt`, in a container that is created and destroyed for every execution. Your code defines a `main(params)` function and returns any JSON-serializable value, which becomes `$codeNode.result`; anything it prints is captured separately as `$codeNode.logs`, and `$codeNode.install` reports which tool installed the dependencies. Parameters are configured as a JSON object whose `$` expressions are resolved before the run, and the code reads them with dot notation such as `params.user.name` or `params.orders[0].id`. Dependencies are installed with `uv`, falling back to `pip` for packages `uv` cannot handle, with no caching between runs; leaving `requirements.txt` empty skips installation entirely and is much faster. The execution phase has no network unless `codeAllowNetwork` is turned on, while dependency installation always reaches PyPI. The sandbox runs non-root with all capabilities dropped, a read-only root filesystem, no Docker socket, and no access to backend secrets, capped at 512 MB of memory, one CPU, 256 processes, a 120-second install, and a 60-second execution. Docker is required and there is no fallback mode: without a reachable daemon the node fails rather than running your code in the backend process. Set **Files** (`codeFiles`) to mount Drive files read-only for the run, for example `$Upload.file.id`; the code opens them with `heym_files.path(...)`, pandas, openpyxl, pdfplumber, pypdf and python-docx are preinstalled, and files written to `heym_files.out_dir()` come back in `$codeNode.files`. See [File Analysis](./file-analysis.md).

#### [Variable](../nodes/variable-node.md)

The Variable node sets or updates a workflow-local variable (`$vars.variableName`) or a persistent [global variable](./global-variables.md) (`$global.variableName`). Use it for counters, accumulated lists, and shared state. Configure variable name, value expression, type coercion, and whether to store in the global store. Array variables support `$array()` and `.add()`.

Pairs with [Set](../nodes/set-node.md), [Loop](../nodes/loop-node.md), and [Global Variables](./global-variables.md).

#### [Execute](../nodes/execute-node.md)

The Execute node calls another workflow (sub-workflow) and passes input to it. Specify the target workflow by ID and provide input via a single expression or key-value mappings. Output includes workflow_id, status, and outputs; use it for reusable logic, not for data transformation (use Set for that).

See also [Canvas Features](./canvas-features.md) for Extract to Sub-Workflow, [Workflow Structure](./workflow-structure.md), and [Output](../nodes/output-node.md).

### Integrations

#### [HTTP](../nodes/http-node.md)

The HTTP node makes HTTP requests using cURL-style configuration. It can be a workflow starting point (no incoming edge) or receive input from upstream nodes. Response is available as status, headers, and body (parsed JSON when applicable). Use [Credentials](./credentials.md) for Bearer or custom header auth.

Pairs with [Webhooks](./webhooks.md), [Credentials](./credentials.md), and [Third-Party Integrations](./integrations.md).

#### [WebSocket Send](../nodes/websocket-send-node.md)

The WebSocket Send node opens an outbound client connection, sends one text/JSON/binary message, and closes it. Use it to publish workflow output to realtime systems without creating a Heym-hosted socket endpoint.

See also [WebSocket Trigger](../nodes/websocket-trigger-node.md), [SSE Streaming](./sse-streaming.md), and [Third-Party Integrations](./integrations.md).

#### [Telegram](../nodes/telegram-node.md)

The Telegram node sends a bot message to a chat, group, or channel. Configure a Telegram [credential](./credentials.md), set `chatId`, and compose the outgoing `message` with [Expression DSL](./expression-dsl.md) expressions. It pairs naturally with [Telegram Trigger](../nodes/telegram-trigger-node.md) for conversational workflows and with [Error Handler](../nodes/error-handler-node.md) for operator alerts.

See also [Third-Party Integrations](./integrations.md) and [Credentials](./credentials.md) for setup and credential patterns.

#### [Slack](../nodes/slack-node.md)

The Slack node posts to Slack and can wait for a person's answer there. A Slack Webhook [credential](./credentials.md) sends one message; a Slack Bot credential adds channel messages and DMs, thread replies, message updates, colored outcome cards, reactions, reading messages, person lookup, downloading a message's files into [Heym Drive](../tabs/drive-tab.md) with its text and sending Drive files to Slack, plus approvals, buttons and forms that pause the run until someone answers in Slack or in the [Human-in-the-Loop](./human-in-the-loop.md) inbox. Messages can go out with another name and logo than the app's (**Send as**). Posting steps output `channel`, `ts` and `threadTs`, so later steps continue in the same thread.

Pairs with [Slack Trigger](../nodes/slack-trigger-node.md), [Error Handler](../nodes/error-handler-node.md), and [Third-Party Integrations](./integrations.md).

#### [Discord](../nodes/discord-node.md)

The Discord node sends a message to a Discord channel via an Incoming Webhook. Configure a Discord [credential](./credentials.md), compose the outgoing message with [Expression DSL](./expression-dsl.md), and optionally set webhook username or avatar overrides.

Pairs with [Discord Trigger](../nodes/discord-trigger-node.md), [Output](../nodes/output-node.md), [Error Handler](../nodes/error-handler-node.md), and [Third-Party Integrations](./integrations.md).

#### [Send Email](../nodes/send-email-node.md)

The Send Email node sends emails via SMTP. Configure an SMTP [credential](./credentials.md) and [Expression DSL](./expression-dsl.md) expressions for recipient(s), subject, and body. The credential's optional **From** (`smtp_from`) sets the visible sender; when blank, mail is sent as the credential's username, which is always the account that signs in. Use it for notifications, alerts, and transactional emails. Output includes status, to, and subject.

#### [Gmail Send](../nodes/gmail-send-node.md)

The Gmail Send node sends an email from a Gmail or Google Workspace account through the Gmail API, with the same `gmail` credential as the Gmail Trigger and no App Password. It has every Send Email field (To, Cc, Bcc, Subject, an HTML or text Body with a plain-text alternative, and Drive attachments), plus an optional **From** that picks one of the account's Send mail as addresses; an address the account cannot send as fails the node instead of being replaced. The sent email lands in the account's Sent mail, and the output adds the sending address and Gmail's message and thread ids.

#### [Outlook Send](../nodes/outlook-send-node.md)

The Outlook Send node sends an email from an Outlook.com or Microsoft 365 mailbox through Microsoft Graph, with the same `outlook` credential as the Outlook Trigger. It has every Send Email field, plus an optional **From** for an alias or a shared mailbox the account may send as. Attachments of 3 MB and more are uploaded in parts, and the sent email lands in Sent Items. Sending needs the `Mail.Send` permission: an Outlook credential connected before this node must be reconnected once, and the node says so under the credential.

The [IMAP Trigger](../nodes/imap-trigger-node.md) complements Send Email by handling inbound mail. Together they let a workflow read incoming email from a shared inbox, summarize or classify it with AI nodes, and send a follow-up or escalation message. The [Telegram Trigger](../nodes/telegram-trigger-node.md) and [Telegram node](../nodes/telegram-node.md) provide the same inbound/outbound pattern for bot-driven chat workflows.

For two-way notification flows, it also pairs well with [LLM](../nodes/llm-node.md), [Agent Node](../nodes/agent-node.md), and [Third-Party Integrations](./integrations.md).

#### [Redis](../nodes/redis-node.md)

The Redis node performs Redis operations: set, get, hasKey, and deleteKey. Use it for caching, rate limiting, and key-value storage. Configure a [credential](./credentials.md), operation type, key expression, and for set operations value and optional TTL. Output varies by operation (value, success, exists, deleted).

Pairs with [Wait](../nodes/wait-node.md), [Variable](../nodes/variable-node.md), and [Parallel Execution](./parallel-execution.md) for caching, throttling, and coordination.

#### [Grist](../nodes/grist-node.md)

The Grist node reads, writes, and manages data in Grist spreadsheets. Operations include getRecord, getRecords, createRecord, updateRecord, deleteRecord, listTables, and listColumns. Provide document ID, table ID, and for create/update the record data using column IDs. Use it for CRUD, batch updates, and spreadsheet automation.

See also [Google Sheets](../nodes/google-sheets-node.md), [DataTable](../nodes/datatable-node.md), and [Third-Party Integrations](./integrations.md).

#### [Google Meet](../nodes/google-meet-node.md)

The [Google Meet node](../nodes/google-meet-node.md) reads available calendar intervals and creates, updates or deletes Calendar events with Meet links. Connect a **Google Meet (OAuth2)** credential with Google login. Reads default from now through the first day of next month; optional start/end dates support shorter windows or up to 60 calendar days. A calendar ID/email selects an accessible calendar. Title, description, times, time zone, location and attendee emails accept expressions and Agent autofill. Guest invitations, updates and cancellations are emailed through Google Calendar.

The read-only **Include Busy Event Details** option (`gmIncludeBusyDetails`) is off by default. Enable it to add `title` and `attendees` (guest emails, excluding rooms/resources) to `busy_slots` using visible Calendar event details. Overlapping events retain separate details; hidden details are `null`. The free-time calculation stays the same.

For **Book a calendar with me**, show the owner's availability, accept a selected range and visitor email as inputs, recheck the range and create the invitation with the owner's credential.

#### [Outlook Calendar](../nodes/outlook-calendar-node.md)

The [Outlook Calendar node](../nodes/outlook-calendar-node.md) does the same for Outlook.com and Microsoft 365 work or school calendars through Microsoft Graph: it reads available time and creates, updates or deletes events with Microsoft Teams links. Connect an **Outlook Calendar (OAuth2)** credential with Microsoft login; it is separate from Outlook Mail and can use the same Entra app. The calendar field takes `primary`, one of your calendar names or a calendar ID, and for reads another person's email address, which reads their free/busy the way Outlook's Scheduling Assistant does. Busy, Tentative and Away events block time; Free and Working elsewhere do not. Reads default from now through the first day of next month, up to 60 calendar days. Title, description, times, time zone, location and attendee emails accept expressions and Agent autofill. Outlook emails invitations, updates and cancellations.

**Add Teams meeting** (`ocTeamsMeeting`) is on by default for create and adds a Teams link when the account allows it; personal accounts get the event with `teams_status: "unavailable"`. **Include Busy Event Details** (`ocIncludeBusyDetails`) is off by default and adds `title` and `attendees` to `busy_slots`.

#### [Google Sheets](../nodes/google-sheets-node.md)

The Google Sheets node reads, writes, and manages spreadsheet data via OAuth2. Use it to read reports, append workflow results, update trackers, and clear or inspect sheet tabs from within a workflow. Like [BigQuery](../nodes/bigquery-node.md), it uses a Google-backed integration credential and fits well beside [Grist](../nodes/grist-node.md) when spreadsheet data is part of the flow.

Pairs with [Grist](../nodes/grist-node.md), [DataTable](../nodes/datatable-node.md), and [Third-Party Integrations](./integrations.md).

#### [BigQuery](../nodes/bigquery-node.md)

The BigQuery node runs SQL queries and inserts rows into Google BigQuery datasets via OAuth2. It is useful for analytics workflows, reporting pipelines, and writing structured event data from workflow runs. It often pairs with [Set](../nodes/set-node.md) for shaping rows and [Google Sheets](../nodes/google-sheets-node.md) for lighter spreadsheet-oriented reporting.

Pairs with [Set](../nodes/set-node.md), [LLM](../nodes/llm-node.md), [Google Sheets](../nodes/google-sheets-node.md), and [Third-Party Integrations](./integrations.md).

#### [Google Drive](../nodes/google-drive-node.md)

The Google Drive node lists, downloads, updates, and deletes Drive files and folders via OAuth2, and can copy a Drive file straight into [Heym Drive](../nodes/drive-node.md) with its `syncToHeymDrive` operation. Google Docs, Sheets, and Slides have no downloadable bytes, so the node exports them automatically — Docs to PDF, Sheets to XLSX, Slides to PPTX — with an override for the target format. Deletions move items to Drive trash unless "Delete permanently" is enabled, and the node refuses to delete a folder through the file operation or vice versa. Like [Google Sheets](../nodes/google-sheets-node.md), it uses a Google-backed OAuth2 credential; note that this one requests full Drive access, so review [Credential Sharing](./credentials-sharing.md) before sharing it.

Pairs with [Loop](../nodes/loop-node.md), [Drive](../nodes/drive-node.md), [LLM](../nodes/llm-node.md), and [Third-Party Integrations](./integrations.md).

#### [GitHub](../nodes/github-node.md)

The GitHub node provides 40 native GitHub REST actions covering repositories, organizations and users, issues, pull requests, reviews, releases, Actions workflows, traffic insights, and repository files. Use it for issue triage, review automation, workflow dispatch and completion waits, release automation, and repo file updates without hand-building HTTP requests. List operations return one page plus `has_more` and `next_cursor`, so a workflow can walk past the first page by feeding the cursor back in. It supports GitHub.com and optional GitHub Enterprise `base_url` on the credential.

Pairs with [Agent Node](../nodes/agent-node.md), [HTTP](../nodes/http-node.md), [Set](../nodes/set-node.md), and [Third-Party Integrations](./integrations.md).

#### [Jira](../nodes/jira-node.md)

The Jira node connects workflows to Jira Cloud or Jira Data Center / Server REST APIs for project, issue, comment, attachment, user, notification, and transition automation. It can list projects, search issues with JQL, create or update issues, inspect changelogs, notify stakeholders, manage comments and attachments, fetch or manage users, list available transitions, and move issues through a transition ID. Use a Jira credential with Atlassian email, API token, site base URL, and deployment mode.

Pairs with [LLM](../nodes/llm-node.md), [Agent Node](../nodes/agent-node.md), [Slack](../nodes/slack-node.md), and [Third-Party Integrations](./integrations.md) for support intake, bug triage, and release workflows.

#### [Linear](../nodes/linear-node.md)

The Linear node connects workflows to Linear's GraphQL API for workspace and issue automation. It can list teams, projects, issues, workflow states, team members, and comments; create, update, delete, and link issues; and create, update, resolve, unresolve, or delete comments. Use a Linear personal API key or OAuth2 credential, then discover team, project, state, and assignee UUIDs from list operations before creating or updating issues.

Pairs with [LLM](../nodes/llm-node.md), [Agent Node](../nodes/agent-node.md), [Slack](../nodes/slack-node.md), and [Third-Party Integrations](./integrations.md) for intake, triage, and engineering backlog workflows.

#### [Supabase](../nodes/supabase-node.md)

The Supabase node reads and mutates tables exposed through Supabase PostgREST. It works well for product backends, user/profile data, workflow state, and CRUD-style automations that want database access without custom HTTP request wiring.

Pairs with [Set](../nodes/set-node.md), [DataTable](../nodes/datatable-node.md), [HTTP](../nodes/http-node.md), and [Third-Party Integrations](./integrations.md).

#### [ClickHouse](../nodes/clickhouse-node.md)

The ClickHouse node runs CRUD, count, and raw SQL operations against an external ClickHouse database over its HTTP interface. It suits analytics pipelines, event logging, and reporting workflows: insert events as they happen, then aggregate or count them with `query`/`count`. It mirrors the [DataTable](../nodes/datatable-node.md) operation set (find, getAll, count, getById, insert, update, remove, upsert) plus a raw SQL escape hatch, with `update`/`remove` running as ClickHouse mutations.

Pairs with [Set](../nodes/set-node.md), [Cron](../nodes/cron-node.md) for scheduled reports, and [Third-Party Integrations](./integrations.md).

#### [Notion](../nodes/notion-node.md)

The Notion node manages Notion databases, data sources, pages, and blocks through the current Notion API (`2026-03-11`). It supports search, page CRUD, database and data source operations, block children, append/update/delete blocks, and trash/restore. Use an internal integration token or a Notion public integration OAuth credential. The editor can search and cursor-paginate accessible data sources and parent pages. Shared credentials work the same as owned credentials for workflow execution.

For custom REST calls, `$credentials.YourNotionCredential` resolves to the same bearer token. Pairs with [Set](../nodes/set-node.md), [HTTP](../nodes/http-node.md), [LLM](../nodes/llm-node.md), and [Third-Party Integrations](./integrations.md).

#### [Sentry](../nodes/sentry-node.md)

The Sentry node automates Sentry organizations, projects, teams, issues, events, and releases through the Sentry REST API. Use it for alert triage, issue status updates, release automation, event lookup, and project/team setup or cleanup. It supports Sentry SaaS and self-hosted Sentry via an optional credential base URL.

Pairs with [Error Handler](../nodes/error-handler-node.md), [Slack](../nodes/slack-node.md), [Linear](../nodes/linear-node.md), and [Third-Party Integrations](./integrations.md) for incident and release workflows.

#### [DataTable](../nodes/datatable-node.md)

The DataTable node reads, writes, and manages data in Heym DataTables (first-party structured storage). Operations include find, getAll, getById, insert, update, remove, and upsert. No external credentials required. Tables are managed from the [DataTable](../tabs/datatable-tab.md) dashboard tab and accessed directly by the workflow owner.

Pairs with [Set](../nodes/set-node.md), [Variable](../nodes/variable-node.md), and the [DataTable tab](../tabs/datatable-tab.md) for first-party structured storage.

#### [Drive](../nodes/drive-node.md)

The Drive node manages files generated by skills directly from within a workflow. Operations include delete, setPassword, setTtl, setMaxDownloads, shareWithMyTeams, and unshareWithMyTeams for read-only team access management; format conversion lives in the [Converter](../nodes/converter-node.md) node instead. Reference the file with `$agentLabel._generated_files[0].id`; outputs include status, file_id, updated download_url for link constraints, and shared_team_count for team sharing. This is especially useful with [Agent Node](../nodes/agent-node.md) workflows that use [File Generation](./file-generation.md) and the [Drive](./drive.md) reference model.

Common companions are [Agent Node](../nodes/agent-node.md), [File Generation](./file-generation.md), and [Drive](./drive.md).

#### [Amazon S3](../nodes/amazon-s3-node.md)

The Amazon S3 node runs object storage operations on Amazon S3 using an `s3` credential (access key, secret key, region, optional session token). Operations include putObject, getObject, deleteObject, listObjects, copyObject, createBucket, deleteBucket, createFolder, deleteFolder, getAllFolder, and listBuckets. Text upload and text or base64 download are supported, with bucket and key fields accepting [Expression DSL](./expression-dsl.md). Use it to store workflow outputs, archive files, and read objects back into a flow.

Pairs with [Set](../nodes/set-node.md), [HTTP](../nodes/http-node.md), [Credentials](./credentials.md), and [Third-Party Integrations](./integrations.md).

### Automation

#### [Crawler](../nodes/crawler-node.md)

The Crawler node scrapes web pages using FlareSolverr with optional HTML extraction via CSS selectors. Configure a FlareSolverr [credential](./credentials.md), URL expression, wait time, and optional selectors for extraction. Output is the raw HTML or extracted content. Use it for web scraping and content extraction.

Pairs with [HTTP](../nodes/http-node.md), [Playwright](../nodes/playwright-node.md), and [LLM](../nodes/llm-node.md) for scrape-and-analyze flows.

#### [Playwright](../nodes/playwright-node.md)

The Playwright node automates browser interactions with configurable steps (navigate, refresh, click, type, screenshot, extract, aiStep) or **Run Code** mode for custom Playwright Python (sandboxed; off by default via `HEYM_PLAYWRIGHT_CUSTOM_CODE_ENABLED`). It supports headless mode, an optional setting that reduces common Playwright automation signals, timeouts, optional network capture (responses, cookies, localStorage, sessionStorage), cookie/storageState auth bootstrap from [Global Variables](./global-variables.md) expressions such as `$global.authState`, fallback login steps when auth restore fails, and an AI step with Auto Heal when selectors fail. Use it for web scraping, form filling, and browser-based workflows.

See also [Crawler](../nodes/crawler-node.md), [HTTP](../nodes/http-node.md), and [Execution History](./execution-history.md) for browser automation and debugging.

### Utilities

#### [Output](../nodes/output-node.md)

The Output node is the workflow endpoint that returns the response to the caller. Set the message expression to reference the previous node by label (never use `$input` from the [Input](../nodes/input-node.md) node here). Optional async downstream allows nodes after the output to run in the background after the response is sent.

Common upstream sources are [Input](../nodes/input-node.md), [LLM](../nodes/llm-node.md), and [Execute](../nodes/execute-node.md); response shaping is easier to debug in [Expression Evaluation Dialog](./expression-evaluation-dialog.md).

#### [JSON output mapper](../nodes/json-output-mapper-node.md)

The JSON output mapper node builds a plain JSON object from [Set](../nodes/set-node.md)-style key-value mappings and returns it at the root of the workflow response. Use it when an API caller should receive a raw JSON body instead of the standard [Output](../nodes/output-node.md) node wrapper.

#### [HTML output mapper](../nodes/html-output-mapper-node.md)

The HTML output mapper node renders a single HTML template, interpolating `$nodeLabel.field` expressions into the page. When it is the workflow's only terminal node, the execute webhook responds with `text/html` and the node's configured status code instead of a JSON body, so a workflow can serve a page directly to a browser. Send `X-Simple-Response: false` to get the usual JSON envelope back for debugging.

Pairs with [Set](../nodes/set-node.md), [Output](../nodes/output-node.md), [Workflow Structure](./workflow-structure.md), and [Webhooks](./webhooks.md).

#### [Chart Output](../nodes/chart-output-node.md)

The Chart Output node is the terminal node of a [Dashboard](../tabs/dashboard-tab.md) widget workflow. It turns the rows produced by upstream nodes into a standardized chart payload that the dashboard renders. Choose a `chartType` (bar, line, area, pie, table, numeric, gauge, scatter, proportion, bar gauge, Gantt, entity relationships, text, HTML, or HITL), map `labelField`/`valueField` (or `series` for multi-series, `text` for a markdown message, or `html` for an HTML template), and place it last; it has no output edge. HTML fills in its template like the HTML output mapper and runs in a sandboxed frame without network access or the viewer's Heym session. Its Action branch reads who clicked as [`$actor`](../nodes/chart-output-node.md#who-acted-actor). Gantt reads task rows with ISO start/end dates, progress and dependency ids. Entity relationships reads a graph object with entities, fields, PK/FK keys and relations. Both also render on Heym Work pages and in its widget proposal previews. HITL ignores upstream rows and lists your pending human reviews. A table can render one column as colored status chips (`statusColumn`, with `statusTones` for values the defaults do not cover) and another as link buttons that open a URL in a new tab (`linkColumn`, with `linkLabel` for the button text), and on a dashboard detail page the workflow reads the page's record as `$page.record`.

See also [Dashboard](../tabs/dashboard-tab.md), [Set](../nodes/set-node.md), and [Output](../nodes/output-node.md).

#### [Wait](../nodes/wait-node.md)

The Wait node pauses workflow execution for a specified duration in milliseconds, up to 15 minutes. Use it for rate limiting, delayed actions, or polling intervals. It passes through input unchanged.

Pairs with [Cron](../nodes/cron-node.md), [Redis](../nodes/redis-node.md), and [Parallel Execution](./parallel-execution.md) for pacing and polling.

#### [Sticky Note](../nodes/sticky-note-node.md)

The Sticky Note node adds markdown notes to the canvas. It is not executed. Use it for documentation, instructions, or workflow notes alongside other [Canvas Features](./canvas-features.md). Double-click on the canvas to edit the note content.

See also [Canvas Features](./canvas-features.md), [Keyboard Shortcuts](./keyboard-shortcuts.md), and [Workflow Organization](./workflow-organization.md).

#### [Console Log](../nodes/console-log-node.md)

The Console Log node logs a value to the backend (server) console. Use it for debugging and inspection during development. The log message supports [Expression DSL](./expression-dsl.md) expressions; output passes through input.

Pairs with [Execution History](./execution-history.md), [Traces](../tabs/traces-tab.md), and [Expression Evaluation Dialog](./expression-evaluation-dialog.md) for debugging.

#### [Disable Node](../nodes/disable-node.md)

The Disable Node node permanently disables another node in the workflow by setting its `active` flag to false. Specify the target node by label. Use it for one-time operations such as stopping a [Cron](../nodes/cron-node.md) trigger after a condition is met.

See also [Canvas Features](./canvas-features.md), [Edit History](./edit-history.md), and [Cron](../nodes/cron-node.md) for workflow control patterns.

#### [Enable Node](../nodes/enable-node.md)

The Enable Node node turns another node back on by setting its `active` flag to true and saving the change. Specify the target node by label. Use it to re-arm a disabled [Cron](../nodes/cron-node.md) trigger from another entry point, or to switch a node on once a condition is met. A target that sits downstream of the Enable Node and has not run yet also runs in the current execution.

See also [Disable Node](../nodes/disable-node.md), [Canvas Features](./canvas-features.md), and [Cron](../nodes/cron-node.md) for workflow control patterns.

#### [Throw Error](../nodes/throw-error-node.md)

The Throw Error node stops workflow execution immediately and returns an error response with a custom HTTP status code. Set the error message expression and status code (e.g. 400, 401, 403, 404, 429, 500). Use it for validation failures, unauthorized access, or other error conditions, especially when paired with [Condition](../nodes/condition-node.md) and [Error Handler](../nodes/error-handler-node.md).

Pairs with [Condition](../nodes/condition-node.md), [Error Handler](../nodes/error-handler-node.md), and [Security](./security.md) for explicit failure paths.

---

## Reference

### [Node Types](./node-types.md)

Heym provides a variety of node types: triggers such as [Input](../nodes/input-node.md), [Cron](../nodes/cron-node.md), [Telegram Trigger](../nodes/telegram-trigger-node.md), [Discord Trigger](../nodes/discord-trigger-node.md), [IMAP Trigger](../nodes/imap-trigger-node.md), [Gmail Trigger](../nodes/gmail-trigger-node.md), [Outlook Trigger](../nodes/outlook-trigger-node.md), [Google Drive Trigger](../nodes/google-drive-trigger-node.md), [Google Sheets Trigger](../nodes/google-sheets-trigger-node.md), [Slack Trigger](../nodes/slack-trigger-node.md), [Heym Trigger](../nodes/heym-trigger-node.md), [RabbitMQ](../nodes/rabbitmq-node.md), and [Error Handler](../nodes/error-handler-node.md); AI nodes such as [LLM](../nodes/llm-node.md), [Decision](../nodes/decision-node.md), [Agent Node](../nodes/agent-node.md), [Codex](../nodes/codex-node.md), [OpenCode Go](../nodes/opencode-go-node.md), [Qdrant RAG](../nodes/rag-node.md), and [MCP Call](../nodes/mcp-call-node.md); logic nodes like [Condition](../nodes/condition-node.md), [Switch](../nodes/switch-node.md), [Merge](../nodes/merge-node.md), [Loop](../nodes/loop-node.md), and [Approval](../nodes/approval-node.md); data nodes like [Set](../nodes/set-node.md), [Converter](../nodes/converter-node.md), [Code](../nodes/code-node.md), [Variable](../nodes/variable-node.md), [Execute](../nodes/execute-node.md), and [Heym](../nodes/heym-node.md); integrations such as [HTTP](../nodes/http-node.md), [GitHub](../nodes/github-node.md), [Jira](../nodes/jira-node.md), [Linear](../nodes/linear-node.md), [Notion](../nodes/notion-node.md), [Sentry](../nodes/sentry-node.md), [Telegram](../nodes/telegram-node.md), [Slack](../nodes/slack-node.md), [Discord](../nodes/discord-node.md), [Send Email](../nodes/send-email-node.md), [Gmail Send](../nodes/gmail-send-node.md), [Outlook Send](../nodes/outlook-send-node.md), [Redis](../nodes/redis-node.md), [Grist](../nodes/grist-node.md), [Google Sheets](../nodes/google-sheets-node.md), [Google Drive](../nodes/google-drive-node.md), [Google Meet](../nodes/google-meet-node.md), [Outlook Calendar](../nodes/outlook-calendar-node.md), [BigQuery](../nodes/bigquery-node.md), [Supabase](../nodes/supabase-node.md), [ClickHouse](../nodes/clickhouse-node.md), [DataTable](../nodes/datatable-node.md), and [Drive](../nodes/drive-node.md); automation nodes like [Crawler](../nodes/crawler-node.md) and [Playwright](../nodes/playwright-node.md); and utilities such as [Wait](../nodes/wait-node.md), [Output](../nodes/output-node.md), [JSON output mapper](../nodes/json-output-mapper-node.md), [HTML output mapper](../nodes/html-output-mapper-node.md), [Console Log](../nodes/console-log-node.md), [Throw Error](../nodes/throw-error-node.md), [Disable Node](../nodes/disable-node.md), [Enable Node](../nodes/enable-node.md), and [Sticky Note](../nodes/sticky-note-node.md). Use expressions like `$input.text` and `$nodeLabel.field` in node configuration.

See also [Triggers](./triggers.md), [Third-Party Integrations](./integrations.md), and [Parallel Execution](./parallel-execution.md).

### [Expression DSL](./expression-dsl.md)

Heym uses a simple expression language to reference data from upstream nodes. Use `$input` for the [Input](../nodes/input-node.md) node, `$nodeLabel.field` for any upstream node, `$credentials.CredentialName` for [credentials](./credentials.md), and `$global.variableName` for [global variables](./global-variables.md). Built-in special variables include `$now`, `$UUID`, and workflow metadata: `$workflowName`, `$workflowDescription`, `$workflowPath`, `$workflowUrl`, and `$executionId` (the run's [Execution History](./execution-history.md) id — `/workflows/{id}/{executionId}` opens that run on the canvas; runtime-only, empty in the expression preview dialog), plus `$actor.userName` and `$actor.userEmail` for the signed-in person whose action started the run. Support includes literals, arithmetic, comparisons, [Loop](../nodes/loop-node.md) context, nested fields, and string/array helpers (including `$text.toJson()` to parse a JSON string). When the full value is a single `$expr`, the backend preserves arrays, objects, booleans, and numbers as native types.

See also [Expression Evaluation Dialog](./expression-evaluation-dialog.md), [Global Variables](./global-variables.md), and [Workflow Structure](./workflow-structure.md).

### [Global Variables](./global-variables.md)

The Global Variable Store holds persistent, user-scoped key-value data that survives across workflow executions. Create variables from the [Variables](../tabs/global-variables-tab.md) tab or from a [Variable](../nodes/variable-node.md) node with "Store in Global Variable Store" enabled. Access them with `$global.variableName` in expressions; they can be shared with other users or [teams](./teams.md).

Pairs with [Variable](../nodes/variable-node.md), [Teams](./teams.md), and [Credentials Sharing](./credentials-sharing.md) for shared workflow state.

### [Expression Evaluation Dialog](./expression-evaluation-dialog.md)

The Expression Evaluation Dialog is an expandable editor that appears when you click the expand button next to expression fields. It opens as a large centered modal, keeps autocomplete active, and refreshes backend preview output automatically after you pause typing. Object and array results can be browsed with the output path picker. The dialog accepts a full-line bare dot path (for example `myNode.output.field`) as if it were `$myNode.output.field`; see [Expression DSL](./expression-dsl.md) placement rules.

The **Build with AI** button in the toolbar lets you describe the expression you want in plain text. Select an LLM [credential](./credentials.md) and model, type a description such as *"Get the customer name from the API response"*, and click Generate. The backend sends the [Expression DSL](./expression-dsl.md) context and last-run node outputs to the model and returns a single expression string. The result is evaluated immediately so you can verify it before clicking Apply.

Pairs naturally with [Expression DSL](./expression-dsl.md), [Output](../nodes/output-node.md), and [JSON output mapper](../nodes/json-output-mapper-node.md).

### [Workflow Structure](./workflow-structure.md)

Workflows are stored as JSON with nodes and edges. The workflow object includes id, name, description, nodes, edges, and auth settings. Each node has id, type, position, and data (label and type-specific config). Edges connect source and target node IDs with optional handle IDs. Expression syntax in data fields follows the [Expression DSL](./expression-dsl.md), and this same shape is used by [Download & Import](./download-import.md).

See also [Node Types](./node-types.md), [Expression DSL](./expression-dsl.md), and [Download & Import](./download-import.md).

### [Canvas Features](./canvas-features.md)

Hover any non-sticky canvas node and click **Run** to execute up to that node. Required inputs open in the Run panel with the first field focused; paths without inputs start immediately. See [Run to Node](./canvas-features.md#run-to-node).

The workflow editor provides Data Pin (pin a node's last output for testing downstream without re-running), Execution Logs (real-time node results and agent progress that complement [Execution History](./execution-history.md)), Enable/Disable (skip nodes during execution), and Extract to Sub-Workflow (move a selection into a new workflow and replace it with an [Execute](../nodes/execute-node.md) node). A running production execution can be opened from History or a Board card; the editor restores its current snapshot, attaches to SSE, and keeps the canvas animation and Debug logs live. [Keyboard Shortcuts](./keyboard-shortcuts.md) support copy, paste, run, and inline node search.

See also [Keyboard Shortcuts](./keyboard-shortcuts.md), [Edit History](./edit-history.md), and [Execution History](./execution-history.md).

<video src="/features/showcase/editor.webm" controls playsinline muted preload="metadata" style="width:100%;border-radius:12px;margin:16px 0"></video>
<p class="github-video-link"><a href="../../../../public/features/showcase/editor.webm">▶ Watch Editor demo</a></p>

### [Canvas Collaboration](./canvas-collaboration.md)

Everyone who opens a workflow appears as an avatar at the top left of the canvas. Edits reach every open canvas live, each person's pointer shows in their color, clicking an avatar follows that person's view, dialogs and runs, and the microphone toggle lets people talk to each other directly from the browser.

See also [Canvas Features](./canvas-features.md) and [Edit History](./edit-history.md).

### [Keyboard Shortcuts](./keyboard-shortcuts.md)

Heym provides shortcuts across the editor: Command Palette (Ctrl+K), Run (Ctrl+Enter), Save (Ctrl+S), Undo/Redo, and Escape to dismiss. On the canvas: select all, multi-select, copy/cut/paste, delete, toggle node enabled (D), toggle pinned data (P), and inline node search by typing. Shortcuts are documented in the in-app reference and work closely with [Canvas Features](./canvas-features.md) such as Data Pin and node enable/disable.

See also [Canvas Features](./canvas-features.md), [Quick Drawer](./quick-drawer.md), and [Contextual Showcase](./contextual-showcase.md).

### [AI Assistant](./ai-assistant.md)

The AI Assistant is a chat panel opened from the Debug panel that lets you create or modify workflows with natural language. Select a [credential](./credentials.md) and model, then describe what you want; the AI streams a response and any valid [workflow JSON](./workflow-structure.md) in a code block is automatically parsed and applied to the canvas. Voice input is supported on compatible browsers.

Turn on **YOLO mode** (Agent mode, off by default) and the assistant tests what it builds. After each change it runs the workflow on the canvas, reads the result and fixes the workflow until it does what you asked, for up to 5 runs per message. It asks for test inputs before the first run, can run your other workflows when it needs their result, and shows each step as it works. See [AI Assistant › YOLO Mode](./ai-assistant.md#yolo-mode).

Attach files to a message with the paperclip, by dropping them on the panel or by pasting a screenshot: the assistant opens them in the file sandbox, reads scans and images with OCR, and builds with their real sheet, column and field names. See [AI Assistant › Attaching Files](./ai-assistant.md#attaching-files).

Click **AI** above any node on the canvas to change or fix just that node. The panel shows the node it is changing (with its last result once it has run) and offers **Change this node as ...**, **Fix error in this node ...** and **Other**. Only that node is updated; the rest of the workflow and the layout stay as they are. See [AI Assistant › Changing One Node](./ai-assistant.md#changing-one-node).

When a workflow stores records, the assistant asks which [data table](../tabs/datatable-tab.md) to use, or creates one with the columns the workflow needs. Chat and MCP `heym_chat` can also edit columns and rows directly using owner or write access, with confirmation before column removal or clearing all rows. See [AI Assistant › Data tables](./ai-assistant.md#data-tables).

Chat and MCP `heym_chat` also answer questions from your [vector stores](../tabs/vectorstores-tab.md): when a store's name or description fits a question, they search it before running a workflow and name the documents the answer came from. See [Vectorstores › From Chat and MCP](../tabs/vectorstores-tab.md#from-chat-and-mcp).

When the current workflow contains [Agent Node](../nodes/agent-node.md) skills, the assistant sends only each skill's `SKILL.md` into the workflow context. Attached `.py` files and binary skill assets are excluded before the request so large skill bundles do not overflow the model context window.

Pairs well with [Chat with Heym](./chat-with-heym.md), [Agent Architecture](./agent-architecture.md), and [Expression DSL](./expression-dsl.md).

### [Chat with Heym](./chat-with-heym.md)

Chat with Heym is a documentation-header assistant for product questions. It opens in a centered dialog, keeps credential and model selection visible at the top, injects the active docs page path as context, and clears message history when the dialog closes. It complements the broader [AI Assistant](./ai-assistant.md) and the lighter-weight [Contextual Showcase](./contextual-showcase.md).

See also [AI Assistant](./ai-assistant.md), [Contextual Showcase](./contextual-showcase.md), and [Node Types](./node-types.md).

### [Workflow Organization](./workflow-organization.md)

Instance administrators (`HEYM_ADMIN_EMAILS`) can access and edit every workflow, find an owner's workflows by email, inspect schedules and execution history, pause and resume automatic triggers, and delete workflows once runs settle. In the Workflows list, other people's workflows are grouped under Heym Users, one sub-folder per owner. See [Instance Administration](../tabs/workflows-tab.md#instance-administration) for the offboarding flow and the distinction between pausing automatic triggers and blocking all calls.

Workflows can be organized in folders and sub-folders in a tree structure. Folders have names and optional parent; workflows are assigned to folders. Workflows can be scheduled for deletion (moved to a trash area before permanent removal). The API supports create, update, delete, and moving workflows between folders, and the same organization model appears in the [Workflows](../tabs/workflows-tab.md) tab.

See also [Quick Drawer](./quick-drawer.md), [Download & Import](./download-import.md), and [Edit History](./edit-history.md).

### [Quick Drawer](./quick-drawer.md)

The Quick Drawer is a fixed right-side fast-run panel for internal non-canvas pages. It lets you search [workflows](../tabs/workflows-tab.md), pin favorites, select inputs, run immediately, and inspect progress or results without opening the editor. A workflow with a [File Upload Trigger](../nodes/file-upload-trigger-node.md) takes a dropped or picked file. Pin order and the last selected workflow are stored in the browser.

See also [Workflow Organization](./workflow-organization.md), [Keyboard Shortcuts](./keyboard-shortcuts.md), and [Execution History](./execution-history.md).

### [Contextual Showcase](./contextual-showcase.md)

The Contextual Showcase is a compact in-app guide rail for authenticated main surfaces such as dashboard tabs, [Evals](../tabs/evals-tab.md), Docs, and the workflow editor. It stays closed by default, gives a short page summary first, offers a little extra detail on demand, and links to the full docs article when you want deeper guidance.

Pairs with [Chat with Heym](./chat-with-heym.md), [Quick Drawer](./quick-drawer.md), and [AI Assistant](./ai-assistant.md) for in-app guidance flows.

### [Credentials](./credentials.md)

Credentials store API keys and secrets used by workflow nodes. Add them in the [Credentials](../tabs/credentials-tab.md) tab and reference them by name or ID in nodes such as [LLM](../nodes/llm-node.md), [Agent Node](../nodes/agent-node.md), [HTTP](../nodes/http-node.md), [Telegram](../nodes/telegram-node.md), [Send Email](../nodes/send-email-node.md), and [Redis](../nodes/redis-node.md). They are encrypted at rest, can be shared with users or [teams](./teams.md), and can also be referenced in [Expression DSL](./expression-dsl.md) via `$credentials.Name`.

See also [Credentials](../tabs/credentials-tab.md), [Credentials Sharing](./credentials-sharing.md), and [Third-Party Integrations](./integrations.md).

### [Credentials Sharing](./credentials-sharing.md)

Credentials can be shared with other users by email or with teams; all team members gain access when a credential is shared with a team. Shared credentials appear with an indicator in the [Credentials](../tabs/credentials-tab.md) tab. At runtime, the workflow owner's context merges owned, user-shared, and team-shared credentials. Use `$credentials.CredentialName` in expressions or set credentialId in node data.

See also [Credentials](./credentials.md), [Teams](./teams.md), and [Third-Party Integrations](./integrations.md).

### [Teams](./teams.md)

Teams let you share workflows, credentials, global variables, vector stores, and Drive files with a group of users at once. Create teams from the [Teams](../tabs/teams-tab.md) tab and add members by email. Share resources with a team from the relevant share dialogs; all members then have access. The creator can edit and delete the team; deleting a team removes all team shares.

Pairs with [Credentials Sharing](./credentials-sharing.md), [Global Variables](./global-variables.md), and [Enterprise](./enterprise.md).

### [Parallel Execution](./parallel-execution.md)

Heym runs nodes in parallel when they have no dependencies on each other. The executor builds a DAG and runs nodes in the same level concurrently with a thread pool; as soon as a node finishes, its downstream nodes are scheduled. Use the [Merge](../nodes/merge-node.md) node to combine parallel branches when needed. Multiple workflow runs execute concurrently; each run is isolated. [SSE Streaming](./sse-streaming.md) mode emits events as nodes complete.

See also [Merge](../nodes/merge-node.md), [Loop](../nodes/loop-node.md), and [Execution History](./execution-history.md).

### [Agent Architecture](./agent-architecture.md)

The [Agent Node](../nodes/agent-node.md) supports sub-agents (orchestrator calls other agent nodes via call_sub_agent), sub-workflows (agent calls other workflows via call_sub_workflow), skills (instruction content and Python tools from .zip or .md), and [MCP](../tabs/mcp-tab.md) client connections. The orchestrator tool executor routes sub-agent and sub-workflow calls; other tools go to Python, MCP, or skill executors. Max nesting depth for sub-agents and sub-workflows is 5. The tool-calling loop includes automatic context compression: before each iteration, token usage is estimated and if it exceeds 80% of the model's context window the middle messages are summarized using the same model, keeping the system prompt, first user message, and last user message intact.

See also [Agent Node](../nodes/agent-node.md), [Agent Persistent Memory](./agent-persistent-memory.md), [Human-in-the-Loop](./human-in-the-loop.md), and [MCP](../tabs/mcp-tab.md).

### [Agent Persistent Memory](./agent-persistent-memory.md)

Optional per-[Agent Node](../nodes/agent-node.md) knowledge graph stored in Postgres: entities, types, properties, and directed relationships. When `persistentMemoryEnabled` is true, the graph is summarized into the system prompt on each run; after successful completions, an [LLM](../nodes/llm-node.md) extracts structured updates in the background. REST CRUD lives under `/api/workflows/{workflow_id}/nodes/{canvas_node_id}/agent-memory/...`. The editor opens from the pink brain control on the node. [Chat](../tabs/chat-tab.md) and the MCP `heym_chat` tool can insert knowledge into an agent's graph on request, turning `persistentMemoryEnabled` on when it is off; when the request does not include the text, the user is asked for it, through a free-text MCP form elicitation when the client supports it and as a chat question otherwise.

See also [Agent Node](../nodes/agent-node.md), [Agent Architecture](./agent-architecture.md), and [Traces](../tabs/traces-tab.md).

### [Human-in-the-Loop](./human-in-the-loop.md)

Human-in-the-loop pauses a run until a person decides. An [Approval](../nodes/approval-node.md) node asks at a fixed point of the workflow; an [Agent Node](../nodes/agent-node.md) decides by itself when to ask; a [Slack](../nodes/slack-node.md) node asks in a message. Every question gets a public `/review/{token}` page where a reviewer approves the text, edits it, asks for changes, rejects it, or answers a choice or a form, without logging in. A node that names who decides accepts only these people's answers, signed in. A question nobody answers ends its run after seven days, or after the time set on the Approval node. HITL-enabled agents also expose a `review` output handle so you can notify [Slack](../nodes/slack-node.md), [Send Email](../nodes/send-email-node.md), or other channels while the run is pending. The node-level HITL text is used as approval guidelines, while the public-page summary is generated from the review request itself. Pending runs appear in [Execution History](./execution-history.md) immediately, can happen more than once in the same run, and resume from the exact stored workflow snapshot once each decision is submitted.

See also [Approval](../nodes/approval-node.md), [Agent Node](../nodes/agent-node.md), [Portal](./portal.md), [Execution History](./execution-history.md), and [Send Email](../nodes/send-email-node.md).

### [Webhooks](./webhooks.md)

Workflows can be triggered via [HTTP](../nodes/http-node.md) at `POST /api/workflows/{workflow_id}/execute`, or streamed incrementally from `POST /api/workflows/{workflow_id}/execute/stream`. The request body is passed as body to [Input](../nodes/input-node.md) nodes; headers and query params are available in [Expression DSL](./expression-dsl.md) expressions. Configure per-workflow auth: anonymous, JWT, or custom header. Optional response caching, rate limiting, and the editor's Run with cURL dialog all live on the workflow and apply to both modes. With a [concurrency limit](./webhooks.md#concurrency-limit-and-queued-runs), a call that has to wait gets `202 Accepted` with an execution id and a status URL instead.

See also [Input](../nodes/input-node.md), [Execution Tokens](./execution-tokens.md), [SSE Streaming](./sse-streaming.md), [HTTP](../nodes/http-node.md), and [Workflow Structure](./workflow-structure.md).

### [Execution Tokens](./execution-tokens.md)

Execution tokens are scoped JWTs that grant access to a single workflow's execute and stream endpoints. When a workflow uses JWT authentication, tokens let external scripts, CI pipelines, and integrations call the workflow without sharing a user session. Each token carries a `wid` claim that pins it to one workflow, a `jti` used for instant revocation, and a configurable TTL (60 seconds to 10 years). Create, select, and revoke tokens directly from the **Run with cURL** dialog — the selected token is embedded in the generated command automatically.

See also [Webhooks](./webhooks.md), [Security](./security.md), and [SSE Streaming](./sse-streaming.md).

### [SSE Streaming](./sse-streaming.md)

The cURL dialog can switch [webhook](./webhooks.md) execution into Server-Sent Events mode. This produces `execution_started`, `node_start`, `node_complete`, and `execution_complete` events in real time, adds `--no-buffer` to the generated cURL command, and lets you configure per-node start messages such as `[START] LLM` or custom text for external terminal consumers.

See also [Webhooks](./webhooks.md), [Execution History](./execution-history.md), and [LLM](../nodes/llm-node.md).

### [Triggers](./triggers.md)

Workflows are started by trigger nodes ([Input](../nodes/input-node.md), [Cron](../nodes/cron-node.md), [Telegram Trigger](../nodes/telegram-trigger-node.md), [Discord Trigger](../nodes/discord-trigger-node.md), [IMAP Trigger](../nodes/imap-trigger-node.md), [Gmail Trigger](../nodes/gmail-trigger-node.md), [Outlook Trigger](../nodes/outlook-trigger-node.md), [Google Drive Trigger](../nodes/google-drive-trigger-node.md), [Google Sheets Trigger](../nodes/google-sheets-trigger-node.md), [Heym Trigger](../nodes/heym-trigger-node.md), [RabbitMQ](../nodes/rabbitmq-node.md) receive) or entry points: [Webhook/API](./webhooks.md), [MCP](../tabs/mcp-tab.md), [Portal](./portal.md), Cron scheduler, Telegram webhook, Discord interaction webhook, IMAP trigger manager, Gmail trigger manager, Outlook trigger manager, Google trigger poller, RabbitMQ consumer, or Editor run. Each trigger has its own endpoint or background process; [Cron](../nodes/cron-node.md) runs every 60 seconds, [Telegram Trigger](../nodes/telegram-trigger-node.md) nodes receive bot webhooks, [Discord Trigger](../nodes/discord-trigger-node.md) nodes receive signed interaction webhooks, and [IMAP Trigger](../nodes/imap-trigger-node.md), [Gmail Trigger](../nodes/gmail-trigger-node.md) and [Outlook Trigger](../nodes/outlook-trigger-node.md) nodes run on their configured polling interval. [Input](../nodes/input-node.md) nodes receive body, headers, and query from webhook requests.

See also [Node Types](./node-types.md), [Webhooks](./webhooks.md), and [Parallel Execution](./parallel-execution.md).

### [Execution History](./execution-history.md)

Execution history records workflow runs: inputs, outputs, node results, status, and trigger source. Access it from the Editor toolbar, Docs view, Dashboard header, or [Evals](../tabs/evals-tab.md) view. Per-workflow history shows runs for the open workflow; all-history view shows runs across workflows and chat. Currently running executions appear at the top of both dialogs with **Open live** and **Cancel** actions. Open live attaches the editor to the existing execution over [SSE](./sse-streaming.md), restores completed nodes, pulses the current and pending nodes, and appends Debug logs without starting another run. Bring to Canvas loads a completed run's inputs and node outputs for re-run or debugging; the deep link `/workflows/{workflowId}/{executionId}` supports both live and completed executions. [Human-in-the-Loop](./human-in-the-loop.md)-paused runs are stored immediately as `pending`, including the public review URL and any notification nodes executed from the agent's `review` branch. If the server restarts mid-run, interrupted runs are recovered automatically: they are re-run from scratch with the same inputs and shown as completed (marked **Recovered**), controlled by a per-workflow **Auto-recover runs** toggle that can instead record them as `skipped`. A run a signed-in user started shows that user's avatar and name, and the workflow owner can delete a single run from either dialog; both are written to the [audit log](./audit.md).

See also [SSE Streaming](./sse-streaming.md), [Human-in-the-Loop](./human-in-the-loop.md), and [Traces](../tabs/traces-tab.md).

### [Run History Encryption](./run-history-encryption.md)

For production workflows whose runs must not be visible to anyone by default, the workflow owner and instance administrators included, the owner can switch on **Encrypt run history** in the workflow-level **Properties** panel. From that moment, every run of the workflow, editor test runs and sub-workflow runs included, stores its inputs, outputs and node results encrypted with AES-256-GCM under a per-owner key that no API ever returns. Both history dialogs show such runs with a lock icon and without their data; anyone with at least read access can click **Unlock**, confirm, and see the run, decrypted on the server for that request. Watching a still-running run of such a workflow on the canvas asks for the same confirmation first. Every unlock and every change of the setting is written to the [audit log](./audit.md). Chat and MCP run history tools, the [Heym node](../nodes/heym-node.md) and Evals sample inputs leave encrypted runs out and report how many they skipped, while counts, durations, analytics and alerts keep including them. A queued run's leftover queue row is sealed too, and its status URL returns outputs only with the run token its queued response returned. Turning the setting off affects new runs only. The [Workflow Analysis](./workflow-analysis.md) report suggests it for workflows that process personal data or are shared, and [Heym Work](./heym-work.md) unlocks runs through the same audited step.

### Execution Highlights

After a live run — or after **Bring to Canvas** — a dismissible **Execution Highlights** popup appears in the top-right of the Canvas, listing what each node produced in execution order. It's a quick way to inspect per-node output without opening each node; close it with the **✕**, and it reopens on the next run. Highlights are also shown on dashboard runs. See [Execution History](./execution-history.md) for details.

### [Edit History](./edit-history.md)

Edit History tracks saved versions of a workflow (each Save creates a version). View the list, open a version to see a diff against the current workflow ([nodes](./workflow-structure.md), edges, config), and Revert to restore a past version. Unlike [Execution History](./execution-history.md), Edit History tracks structure changes, not runs.

See also [Execution History](./execution-history.md), [Workflow Structure](./workflow-structure.md), and [Canvas Features](./canvas-features.md).

### Error Workflow

A workflow can designate another workflow to run when it fails. Configure it in the workflow-level **Properties** panel (shown when no node is selected) under **On error, run workflow**. Only the workflow owner can set, change, or clear it; see [Owner-only settings](./workflow-organization.md#owner-only-settings). When a top-level run ends with an unhandled failure, the selected error workflow runs and receives the failure context (failed workflow id and name, run id, error message, failed node label and type, and a timestamp). If the canvas already contains an [Error Handler](../nodes/error-handler-node.md) node, the local handler takes precedence and the error workflow is **not** called. The error workflow itself runs directly, so it never triggers its own error workflow.

It covers every non-test top-level run: both execute endpoints, the [Portal](./portal.md), and every trigger, including [cron](../nodes/cron-node.md), the chat platform triggers, email, queues, [MCP](../tabs/mcp-tab.md), and dashboard widgets. With [Load Distribution](./cluster.md) enabled this is unchanged, including runs a worker executed: the failing node travels back with the result, and the error workflow is then distributed like any other run, so a node inside it that has to run on the main instance still does. Two cases are deliberately left out, because the workflow's own outcome is not yet known: a run no instance ever executed, and a wait that timed out while the run may still be going. It is also **not** triggered by manual canvas test runs.

### Workflow Timeout

Each workflow can set a **workflow timeout** in seconds in the workflow-level **Properties** panel. `0` (the default) disables it. When set, a run that exceeds the limit is stopped at the next node boundary and recorded as a failed run with a "timed out" error. The timeout applies to manual, API, and triggered runs. Long [Wait](../nodes/wait-node.md) nodes are interrupted promptly rather than blocking for their full duration.

### Concurrency Limit

Each workflow can cap how many production runs execute at once with **Concurrency limit** in the workflow-level **Properties** panel; only the workflow owner can change it, and it is off by default. When the limit is reached, new runs from the [webhook](./webhooks.md#concurrency-limit-and-queued-runs) and [streaming](./sse-streaming.md) endpoints, the [Portal](./portal.md), the [Quick Drawer](./quick-drawer.md), [MCP](../tabs/mcp-tab.md) and every [trigger](./triggers.md) wait in a first-in, first-out queue, counted across all instances of a [cluster](./cluster.md). Editor test runs, sub-workflow calls, [Evals](../tabs/evals-tab.md) and review resumes are never queued, and [Board](../tabs/board-tab.md) card runs, File Upload runs, runs started by the AI assistant's run-workflow tool and alert notify workflows start without waiting for a slot. A webhook call that has to wait gets `202 Accepted` at once with an `execution_id`, a status URL that answers with the same credentials, and its position, the queue size and the running count; an MCP client gets the same and polls the `heym_execution_status` tool. Optional **Max queue size** turns extra calls away with `429`, and optional **Max wait** records a run that waited too long as `expired`. Waiting runs appear in [Execution History](./execution-history.md) as **Queued n/m** and can be cancelled there.

### Time Saved

Each workflow can record an **estimated time saved per run** (in minutes), set in the workflow-level **Properties** panel. The [Analytics](../tabs/analytics-tab.md) tab aggregates this across the selected range as a total **Time Saved** stat (sum of each workflow's estimate × its successful runs). Most Used also lists that sum per workflow; **Not Set** opens the estimate field when it is unset. The [Workflow Analysis](./workflow-analysis.md) report recommends setting an estimate when none is configured.

### [Settings](./user-settings.md)

The Settings dialog (opened from your avatar in the header) has four tabs: Profile (Gravatar picture, display name, User Rules), [Security](./security.md) (change password, two-factor authentication, sign out other sessions), Voice ([built-in or ElevenLabs TTS/STT](./chat-voice.md)), and Observability (read-only [OpenTelemetry](./opentelemetry.md) status). User Rules are custom instructions injected into every AI request, including the workflow builder and [Chat](../tabs/chat-tab.md), so you can set language, tone, coding style, or workflow conventions once. Password policy and [MCP](../tabs/mcp-tab.md) API key management are also available.

See also [Security](./security.md), [Chat Voice](./chat-voice.md), [OpenTelemetry Tracing](./opentelemetry.md), and [AI Assistant](./ai-assistant.md).

### [OpenTelemetry Tracing](./opentelemetry.md)

Heym can emit OpenTelemetry traces for every workflow run and node execution: a root `heym.workflow.execute` span per run and a child `heym.node.execute` span per node, with model and token usage attached to LLM and agent nodes. Spans export over OTLP/HTTP to any compatible backend (Jaeger, Grafana Tempo, Honeycomb, Datadog), and W3C trace context propagates across inbound webhooks, outbound HTTP, and sub-workflows. Tracing is disabled by default and configured with `HEYM_OTEL_*` [environment variables](https://github.com/heymrun/heym/blob/main/ENVIRONMENT-VARIABLES.md); the active status is shown in the [Settings](./user-settings.md) Observability tab.

See also [Execution History](./execution-history.md), [Traces](../tabs/traces-tab.md), and [Webhooks](./webhooks.md).

### [Download & Import](./download-import.md)

Export the current workflow as JSON from the Editor toolbar (Download button); the file includes nodes and edges. Import by dragging a JSON file onto the [Workflows](../tabs/workflows-tab.md) tab (creates a new workflow) or onto the canvas (replaces or merges). The JSON must include a nodes array; name and edges are optional. Use it for backup, sharing, or migrating between instances.

See also [Workflow Structure](./workflow-structure.md), [Workflows](../tabs/workflows-tab.md), and [Canvas Features](./canvas-features.md).

### [Portal](./portal.md)

The Portal exposes workflows as public chat UIs at `/chat/{slug}`. Configure portal_enabled, slug, optional auth (portal users), streaming, and file upload per workflow. End users interact via a chat interface without logging into Heym; image outputs can be displayed in the chat. Portal workflows can also hand off to [Human-in-the-Loop](./human-in-the-loop.md) review pages when an [Agent Node](../nodes/agent-node.md) requires approval, while the agent's `review` branch sends notifications to other channels. Use it for internal tools, customer-facing chatbots, and AI-powered forms.

See also [Human-in-the-Loop](./human-in-the-loop.md), [Agent Node](../nodes/agent-node.md), and [Drive](./drive.md).

### [File Generation](./file-generation.md)

Skills can generate files such as PDF, DOCX, CSV, JSON, and images during execution by writing into the `_OUTPUT_DIR` workspace. Heym captures those files automatically, stores them, and exposes download metadata under `_generated_files`, which can then be managed with the [Drive node](../nodes/drive-node.md) or reviewed in the [Drive](../tabs/drive-tab.md) tab.

See also [Agent Node](../nodes/agent-node.md), [Drive](./drive.md), and [Drive node](../nodes/drive-node.md).

### [Drive](./drive.md)

Drive is the shared storage and sharing layer for files generated by skills. It lets you browse files, create public or password-protected links, apply expiration and download limits, share files read-only with your teams, and manage those files programmatically with the [Drive node](../nodes/drive-node.md) or manually from the [Drive](../tabs/drive-tab.md) tab.

See also [Drive](../tabs/drive-tab.md), [File Generation](./file-generation.md), and [Portal](./portal.md).

### [Security](./security.md)

Heym enforces a password policy (length, uppercase, lowercase, digit), stores access tokens in HttpOnly cookies, and rotates refresh tokens on use. `HEYM_REQUIRE_MFA` turns on [two-factor sign-in](./security.md#two-factor-authentication) with an authenticator app for every password sign-in, with QR-code enrolment before first access and single-use recovery codes. Administrators [deactivate](./security.md#account-deactivation) accounts from **Settings → Users**, which ends their sessions, stops their keys, and pauses their workflows' triggers, and anyone can sign out every other session. Execution history and LLM traces follow a [retention window](./security.md#data-retention) (`HEYM_DATA_RETENTION_DAYS`, 90 days by default). Rate limiting applies to login, register, and [Portal](./portal.md) login. [Credentials](./credentials.md) are encrypted at rest with Fernet (AES-128-CBC with HMAC-SHA256), and the key can be [rotated](./security.md#rotating-the-key) without downtime. [MCP](../tabs/mcp-tab.md) API key is used for client auth; content safety is available via [Guardrails](./guardrails.md) on [LLM](../nodes/llm-node.md) and [Agent Node](../nodes/agent-node.md) nodes. [Execution Tokens](./execution-tokens.md) provide per-workflow scoped JWTs for external callers.

See also [Execution Tokens](./execution-tokens.md), [Guardrails](./guardrails.md), [Portal](./portal.md), and [Credentials](./credentials.md).

### [Single Sign-On](./sso.md)

Heym authenticates people against any external OpenID Connect provider - Keycloak, Okta, Entra ID, Auth0, Google - configured at runtime from **Settings → SSO** by an instance administrator listed in `HEYM_ADMIN_EMAILS`. Only an issuer URL and client credentials are entered; every endpoint comes from the provider's discovery document, so no provider is hardcoded. Sign-in uses Authorization Code with PKCE, and the ID token is verified against the provider's published keys. Accounts map by `(issuer, subject)` first and verified email second, with optional auto-provisioning limited to an email domain allowlist. Password sign-in stays available alongside SSO and can be switched off once a connection test passes, with `HEYM_ADMIN_EMAILS` accounts exempt so a misconfigured provider cannot lock the instance.

See also [Settings](./user-settings.md), [Security](./security.md), and [Audit Logging](./audit.md).

### [Load Distribution](./cluster.md)

Point a second Heym instance at the same database and it joins as a worker. Background runs - cron, webhooks, MCP tool calls, chat triggers - are shared between the instances by a percentage an instance administrator sets under **Settings → Instances**, with each instance's status, database latency and version in one table. The instances never talk to each other: Postgres carries the work, so a worker needs no open port and no route back to the main instance. Work that touches local files, a coding-agent workspace or an installed plugin always runs on the main instance, and the panel reports how much of the last 24 hours that was, so an operator can see when percentages cannot help. Every run in history names the instance that executed it, and both history dialogs can filter by it.

See also [Settings](./user-settings.md), [Traces](../tabs/traces-tab.md), and [Analytics](../tabs/analytics-tab.md).

### Operating Heym

The [Incident Playbook (L0)](./incident-playbook.md) gives on-call responders a first-five-minutes checklist, severity guidance, escalation paths, and a deployment handover inventory. The [Operations Runbook (L1)](./operations-runbook.md) provides diagnosis, mitigation, verification, and escalation procedures for PostgreSQL outages and active connections, controlled service restarts, resource-heavy workflows, queue backlogs, cluster checks, ingress failures, sandbox failures, and disaster recovery. Docker Compose and Kubernetes examples use the same procedures, with deployment-specific targets supplied by the operator.

See also [Running & Deployment](../getting-started/running-and-deployment.md), [Load Distribution](./cluster.md), [Analytics](../tabs/analytics-tab.md), and [Logs](../tabs/logs-tab.md).

### [Third-Party Integrations](./integrations.md)

Heym connects to external services through credentials stored in the [Credentials](../tabs/credentials-tab.md) tab (encrypted at rest). Supported types include OpenAI, Google, Decision Model for the [Decision node](../nodes/decision-node.md) and RAG reranking, Model Router for automatic model selection (see below), GitHub for the [GitHub node](../nodes/github-node.md) and MCP integrations, Jira for the [Jira node](../nodes/jira-node.md), Notion for the [Notion node](../nodes/notion-node.md), Custom LLM, Cohere, RAG: Qdrant + OpenAI, RAG: Psql + OpenAI, [Grist](../nodes/grist-node.md), SMTP for [Send Email](../nodes/send-email-node.md), [RabbitMQ](../nodes/rabbitmq-node.md), [Redis](../nodes/redis-node.md), [Telegram](../nodes/telegram-node.md), [Slack](../nodes/slack-node.md), Bearer, Header, and FlareSolverr for [Crawler](../nodes/crawler-node.md). Each type documents required fields; credentials can be shared with users or [teams](./teams.md) and referenced by name in nodes or as `$credentials.Name` in expressions.

### Model Router (Auto Model)

A **Model Router** credential picks the model per request instead of holding a key. It
stores a decision model credential plus a list of your existing OpenAI/Google/Custom
credentials, each with criteria saying when it should be used, and appears in every model
picker with a single model called **Auto**.

Traces, the canvas Execution Log and the Span View show both halves of the choice, for
example `Auto Model / GPT-5`, while cost stays attributed to the model that ran. Auto
Model cannot be combined with the Responses API, Batch mode, or image output. See
[Credentials](./credentials.md) for the full behaviour.

See also [Credentials](./credentials.md), [Credentials Sharing](./credentials-sharing.md), and [Teams](./teams.md).

### [Guardrails](./guardrails.md)

Guardrails block unsafe or unwanted user messages before they reach an [LLM](../nodes/llm-node.md) or [Agent Node](../nodes/agent-node.md). Enable them per node and select categories to block (e.g. violence, hate speech, sexual content, self-harm, harassment, illegal activity). Set sensitivity (low, medium, high). When triggered, the node throws an error you can catch with an [Error Handler](../nodes/error-handler-node.md). Detection uses the provider moderation API or LLM classification depending on credential type.

See also [Security](./security.md), [LLM](../nodes/llm-node.md), [Agent Node](../nodes/agent-node.md), and [Error Handler](../nodes/error-handler-node.md).

### [Enterprise](./enterprise.md)

Enterprise covers commercial licensing, professional support, and deployment services for teams running Heym in production. It includes workflow architecture help, onboarding, Kubernetes and scaling guidance, priority support, and custom development around advanced features such as [Agent Node](../nodes/agent-node.md), [Human-in-the-Loop](./human-in-the-loop.md), [Parallel Execution](./parallel-execution.md), and [Portal](./portal.md).

See also [Running & Deployment](../getting-started/running-and-deployment.md), [Security](./security.md), and [Teams](./teams.md).

### [Heym Work](./heym-work.md)

Heym Work is a second interface for business teams on top of Heym. People describe a job, answer a few questions and get a tested workflow, then work from pages, approvals and an Activity list where every run carries a name. Instance administrators connect it in **Settings → Heym Work** with its address and an integration key; it has its own license from the Heym team. Once connected, Heym's Chat, `heym_chat` over MCP and the A2A agent answer from Heym Work as the signed-in person: its world, flows, skills, Discover searches and documentation (see [Chat and MCP](./heym-work.md#chat-and-mcp)).

See also [Enterprise](./enterprise.md), [Single Sign-On](./sso.md), and [Human-in-the-Loop](./human-in-the-loop.md).

---

## Dashboard Tabs

### [Workflows](../tabs/workflows-tab.md)

The Workflows tab is the default dashboard view. A short animated tour introduces Heym here until you create your first workflow. The tab shows a two-pane listing: workflows and folders as dense rows on the left, and a preview of the selected workflow on the right with its trigger, last run, and steps, plus Open Workflow and Run Now. Every row carries a status chip (Running, Scheduled, Listening, Paused, API, SubWorker, Portal, Manual, Remove Scheduled) that the Status dropdown can filter on. A workflow with no trigger node is labelled by how its most recent run started - API for an HTTP call, SubWorker for a parent workflow, Portal for its public chat - and stays Manual until it has run. Folders and sub-folders handle [organization](./workflow-organization.md). Create workflows with New Workflow, drag and drop JSON to [import](./download-import.md), and edit or delete from the row actions. Workflows can be moved between folders; deletion is scheduled (trash) before permanent removal.

See also [Workflow Organization](./workflow-organization.md), [Download & Import](./download-import.md), and [Quick Drawer](./quick-drawer.md).

<video src="/features/showcase/workflows.webm" controls playsinline muted preload="metadata" style="width:100%;border-radius:12px;margin:16px 0"></video>
<p class="github-video-link"><a href="../../../../public/features/showcase/workflows.webm">▶ Watch Workflows demo</a></p>

### [Board](../tabs/board-tab.md)

An agentic kanban board where cards are persistent jobs. Configure each column with an ordered workflow chain; moving a card into the column runs the chain with the card's full context (content, comments, history, previous outputs). Results are written back to the card — green on success, red on failure, amber while running. Follow-up rounds re-run the current column's chain with everything accumulated so far, which powers iterative planning. Runs are recorded in [Execution History](./execution-history.md) with the `board` trigger source. A chain runs as the user who moved, ran or answered the card, with that user's credentials and global variables, and only runs workflows shared with them. While a card run is active, **Open live** opens that exact run on the animated canvas with incremental Debug logs. Cards also carry an assignee, a priority, a due date and labels, keep the order people drag them into, and refuse to overwrite another person's newer edit. A board can turn off **Advance cards automatically** to work as a plain team task board. Chat and MCP clients (through `heym_chat`) manage boards, columns and cards with the same permissions, and comment on cards as the user, and Heym Work pins the same boards to its menu and pages.

See also [Workflows](../tabs/workflows-tab.md), [Execution History](./execution-history.md), and [Human-in-the-Loop](./human-in-the-loop.md).

<video src="/features/showcase/board.webm" controls playsinline muted preload="metadata" style="width:100%;border-radius:12px;margin:16px 0"></video>
<p class="github-video-link"><a href="../../../../public/features/showcase/board.webm">▶ Watch Board demo</a></p>

### [Templates](../tabs/templates-tab.md)

The Templates tab lets you save and reuse workflow templates (full workflows) and node templates (single configured nodes). Create workflow templates from the editor (Share as Template) and node templates by right-clicking a node. Browse by visibility (Everyone or Specific users/[teams](./teams.md)), apply a template to create a new workflow or add a node to the canvas, and manage your shared templates.

See also [Workflows](../tabs/workflows-tab.md), [Teams](./teams.md), and [Canvas Features](./canvas-features.md).

<video src="/features/showcase/templates.webm" controls playsinline muted preload="metadata" style="width:100%;border-radius:12px;margin:16px 0"></video>
<p class="github-video-link"><a href="../../../../public/features/showcase/templates.webm">▶ Watch Templates demo</a></p>

### [Variables](../tabs/global-variables-tab.md)

The Variables tab manages the [Global Variable Store](./global-variables.md). Create, edit, and delete global variables; set name, value, and value type (Auto, String, Number, Boolean, Array, Object). Variables are user-scoped and persist across executions. Reference them in any workflow [expression](./expression-dsl.md) as `$global.variableName`. Variables can be shared with other users or [teams](./teams.md).

See also [Global Variables](./global-variables.md), [Variable](../nodes/variable-node.md), and [Expression DSL](./expression-dsl.md).

<video src="/features/showcase/globalvariables.webm" controls playsinline muted preload="metadata" style="width:100%;border-radius:12px;margin:16px 0"></video>
<p class="github-video-link"><a href="../../../../public/features/showcase/globalvariables.webm">▶ Watch Variables demo</a></p>

### [Chat](../tabs/chat-tab.md)

The Chat tab is Heym's long-running agent surface for operating the workspace from conversation. Select a [credential](./credentials.md) and model, then ask Chat to answer questions, inspect workflow definitions, run existing workflows, summarize executions and schedules, report the run history of a single workflow (run count, status breakdown, last run, and the details of one run on request), report which executions are running right now (with elapsed time, current node, and a link to each live run), resolve pending human reviews, create and revise workflows, test-run them with sample inputs and fix them until a run passes, create, edit and run prompt and agent eval suites, including an agent's baseline, create, rename, move and delete workflow folders and put workflows in them, list dashboards with the widgets on each, create or rename a dashboard and build several widgets on it at once, change several widgets in one message, add a new widget to a dashboard and build it, put a workflow on a dashboard as a widget, rename, delete or tidy widgets, or add cards to kanban boards with natural language. New cards always start in the selected board's first column; when several boards are available and none was named, Chat presents a board selection before creating the card.

Attach up to 10 files at once (PDF, spreadsheet, DOCX, CSV, JSON, images or any plain text file), or name one in Drive, and Chat opens them with [File Analysis](./file-analysis.md): each file goes to Drive, Chat inspects its structure in an isolated sandbox and reads only what the question needs, and a workflow built around the file uses its real sheet, column and page names. A picture without readable text is looked at by the model you picked, and an image model such as Gemini Nano Banana [draws and changes pictures](./file-analysis.md#making-pictures) in the chat. The conversation keeps its working folder for follow-ups until the conversation is deleted, cleared, or unused for 30 days. Chat also makes files on request with `create_file` (PDF, DOCX, XLSX, CSV, Markdown, HTML, text; photos alone become a PDF with one page each), saved to Drive with a link, and reads a web page you give it with `load_url`, a browser that returns the page's visible text and keeps the whole page for follow-ups such as "turn that page into a PDF". When a page has to be used, `browse_web` does the task in a browser you can watch: it clicks, scrolls, searches, fills in ordinary forms, finds the images of a page, and saves images, files and screenshots to Drive, with a pointer that shows every click and a full-screen view. Before it sends a form it pauses and shows you what it filled in: you approve it, ask for a change or decline, and it goes on in the same browser ([Approving a form](./file-analysis.md#approving-a-form)). For a website where you have an account, a [browser agent](./file-analysis.md#browser-agents) starts signed in with your session cookies, which no AI model sees and which are saved again after every run. Its [vault](./file-analysis.md#the-vault-of-a-browser-agent) holds encrypted passwords and other values that it fills in by itself on the websites you allow. Passwords, codes and card details are yours to type: the browser pauses, you enter them in a form, and they go straight into the page without any AI model seeing them ([Typing in a password or code](./file-analysis.md#typing-in-a-password-or-code)). It refuses private addresses, programs and installers.

Chat keeps running on the backend after the browser closes. While an answer is streaming, you can send more messages; Heym stores them in a database-backed queue, lets you edit or delete queued messages before they start, and runs them in order when the current response finishes. **Send now** beside a queued message stops the current reply and appends that message immediately, keeping the partial reply, its files and model, and the other queued messages. If the assistant needs planning details and returns clarification questions, the queue pauses until you answer those questions, then resumes after the planning response.

Responses stream with markdown, inline images, workflow preview cards, collapsible tool-call cards, context usage, and automatic context compression. **Regenerate** answers the latest message again and keeps every answer as a version you can switch between; actions a reply already took never run again, because its new answer gets read-only tools. When a reply finishes, the message field suggests a likely next message in grey: **Tab** takes it, **Esc** dismisses it, and nothing is sent until you press Enter. Select text in any message and click **Annotate** to add a note about that passage; the annotations collect above the message box and go with your next message. A conversation follows a streaming reply only while you are at its end, and a round arrow brings you back to the latest message. Chat supports attachments, voice input, read-aloud playback, copy actions, quick prompts, User Rules from [Settings](./user-settings.md), and [global variables](./global-variables.md) as context.

See also [AI Assistant](./ai-assistant.md), [Credentials](./credentials.md), and [Settings](./user-settings.md).

<video src="/features/showcase/chat.webm" controls playsinline muted preload="metadata" style="width:100%;border-radius:12px;margin:16px 0"></video>
<p class="github-video-link"><a href="../../../../public/features/showcase/chat.webm">▶ Watch Chat demo</a></p>

### [Credentials](../tabs/credentials-tab.md)

The Credentials tab manages API keys and secrets used by nodes. Add credentials by type (OpenAI, Google, Custom, Bearer, Header, [Telegram](../nodes/telegram-node.md), [Slack](../nodes/slack-node.md), SMTP, [Redis](../nodes/redis-node.md), RAG: Qdrant + OpenAI, RAG: Psql + OpenAI, Cohere, etc.), name them, and reference them in workflow nodes. Edit or delete from the card; share with users by email or with [teams](./teams.md). All values are encrypted at rest and masked in the UI.

See also [Credentials](./credentials.md), [Credentials Sharing](./credentials-sharing.md), and [Third-Party Integrations](./integrations.md).

<video src="/features/showcase/credentials.webm" controls playsinline muted preload="metadata" style="width:100%;border-radius:12px;margin:16px 0"></video>
<p class="github-video-link"><a href="../../../../public/features/showcase/credentials.webm">▶ Watch Credentials demo</a></p>

### [Vectorstores](../tabs/vectorstores-tab.md)

The Vectorstores tab manages vector stores used by [RAG](../nodes/rag-node.md) nodes. Create a store with a name and a vector store [credential](./credentials.md) — *RAG: Qdrant + OpenAI* (external Qdrant) or *RAG: Psql + OpenAI* (Heym's own Postgres via pgvector), which fixes the store's backend — optionally set a collection name, then upload documents (PDF, Word (DOCX), Excel (XLSX, one chunk per row), Markdown, text, CSV, JSON, images read with OCR, mp3/wav/ogg/opus/flac audio, including WhatsApp voice notes, transcribed on the instance, and any other UTF-8 text file; audio and scanned PDFs are read in the background). Manage content (view, delete sources), edit store details, and share stores with users and teams as **Read** (search and use in workflows) or **Write** (also add and delete documents). In a [RAG](../nodes/rag-node.md) node, pick the Database, select the vector store, and run insert, upsert, delete, or search operations. [Chat](../tabs/chat-tab.md) and MCP `heym_chat` treat these stores as knowledge bases: when a store's name or description fits a question, they search it before running a workflow, answer from the matching chunks with their source documents, and can list your stores and the documents in each. See [Vectorstores › From Chat and MCP](../tabs/vectorstores-tab.md#from-chat-and-mcp).

See also [Qdrant RAG](../nodes/rag-node.md), [Credentials](./credentials.md), and [Teams](./teams.md).

<video src="/features/showcase/vectorstores.webm" controls playsinline muted preload="metadata" style="width:100%;border-radius:12px;margin:16px 0"></video>
<p class="github-video-link"><a href="../../../../public/features/showcase/vectorstores.webm">▶ Watch Vectorstores demo</a></p>

### [MCP / A2A](../tabs/mcp-tab.md)

The MCP tab configures Model Context Protocol integration. Heym supports two modes:

**Default server** – A single endpoint at `/api/mcp` (or `/api/mcp/sse` for legacy clients) exposes all MCP-enabled workflows. View and regenerate your API key, copy ready-to-use client JSON, connect Cursor in one click, or follow the Claude setup flow with automatic OAuth registration.

**Named servers** – Create multiple isolated MCP endpoints, each with its own UUID-based URL (`/api/mcp/servers/{uuid}/mcp`, or `/api/mcp/servers/{uuid}/sse` for existing servers) and independent API key. Assign specific workflows to each server so different AI clients or teams see only the tools they need. Each named server supports the same auth methods (API key, Claude OAuth) and has its own Copy JSON and Add to Cursor shortcuts. Both endpoints support Streamable HTTP transport (POST), and `/sse` endpoints also support legacy SSE transport (GET). Toggling a workflow inside a named server moves it to the top of the assigned list so the changed row stays in view.

**Heym Agent**: either mode can also expose the [Chat](../tabs/chat-tab.md) engine as a single `heym_chat` tool, toggled per surface with its own LLM credential and model (prefilled from your preferred model in [Settings](./user-settings.md)). An MCP client sends one natural-language `message` and the engine does the rest: building workflows in build mode (save, test-run up to five times, fix, and verify), running workflows, analytics (including where workflows fail and why they are slow, by workflow and by node type), LLM calls, tokens and USD spend as the Traces page shows them, executions, live run status, schedules, boards and cards, workflow folders, dashboards and their widgets (including renaming a dashboard, building a new widget on one, placing a workflow there, renaming or deleting widgets and tidying the layout), teams, global variables, documentation search, prompt and agent eval suites, inserting knowledge into an agent's persistent memory (asking for the text through form elicitation when the request has none and the client supports it), human-in-the-loop decisions, and creating or updating credentials on a Heym page the user opens, so the value never passes through the MCP client (URL elicitation when the client supports it, a link otherwise). Capabilities added to Chat later are reachable through the same tool with no extra registration. Each call is stored in the Chat tab history as a plug-marked conversation and returns a `conversation_id` the client can pass back to continue the thread. With **Enable A2A** ticked, the same agent answers other agents over the Agent2Agent protocol (A2A 1.0): an Agent Card at `/.well-known/agent-card.json` (or per named server), `SendMessage` and `SendStreamingMessage` with streamed progress, `GetTask`, `ListTasks`, `CancelTask` and `SubscribeToTask`. Clarifying questions pause a task as input required and credential forms as auth required, and every task is a Chat conversation. See [A2A](./a2a.md).

See also [Agent Architecture](./agent-architecture.md), [Agent Node](../nodes/agent-node.md), and [SSE Streaming](./sse-streaming.md).

<video src="/features/showcase/mcp.webm" controls playsinline muted preload="metadata" style="width:100%;border-radius:12px;margin:16px 0"></video>
<p class="github-video-link"><a href="../../../../public/features/showcase/mcp.webm">▶ Watch MCP demo</a></p>

### [Traces](../tabs/traces-tab.md)

The Traces tab shows [LLM](../nodes/llm-node.md) execution traces. A stats header above the list summarizes the selected time range with KPI cards (Calls, Tokens, Cost, Avg Latency, Error %) and four charts in a 2×2 grid: Tokens by Model, Cost by Model, Calls Over Time (stacked success vs error), and Tokens/sec by Model (output tokens per second of waiting on the model, first-token wait included). A single **Time range** selector (1h / 3h / 6h / 24h / 7d / 30d / All; default 7 days) filters both the charts and the list together. Cost is computed from the per-user [LLM Cost Table](../tabs/datatable-tab.md#llm-cost-table-system-table); models without pricing surface as an inline warning that links to it. Open any trace to see request and response payloads, timing breakdown (llm_ms, tools_ms, mcp_list_ms), tool calls (name, arguments, result), and skills included. Expanded events display JSON—including MCP and JSON-RPC payloads—as a collapsible tree with the first level open by default; **Tree / Raw** switches back to the original text and malformed JSON remains readable. Use traces to debug [Agent Node](../nodes/agent-node.md) and [LLM](../nodes/llm-node.md) behavior and to copy or export payloads.

See also [Execution History](./execution-history.md), [Agent Node](../nodes/agent-node.md), and [LLM](../nodes/llm-node.md).

<video src="/features/showcase/traces.webm" controls playsinline muted preload="metadata" style="width:100%;border-radius:12px;margin:16px 0"></video>
<p class="github-video-link"><a href="../../../../public/features/showcase/traces.webm">▶ Watch Traces demo</a></p>

### [Alerts](../tabs/alerts-tab.md)

The Alerts tab defines threshold conditions over a time window and tells you when they are crossed. Four alert types cover the questions operators actually ask: **error threshold** (did this fail more than N times in the window), **workflow duration** (did runs get slower, measured as max, average, or p95), **token / USD cost** (did spend cross a budget, resolved through the same pricing table as [Traces](../tabs/traces-tab.md)), and **execution count** (did this run far more often than it should have). Every type is judged over a window you choose, never on a single event, because one failed run is noise and a burst is an incident. Alerts watch one workflow or every workflow you can access.

A five-step wizard walks through type, scope, condition, response, and review. The Review step **backtests** the condition first, reporting how often it would have fired over the last 24 hours to 7 days, so a threshold that is far too low is caught before it is saved rather than after it pages someone. Describe what you want in plain language and AI fills in every step it can, marking its guesses; a partial request still moves the wizard forward, opening on the first step that still needs a decision rather than making you start over. By default an alert fires once and stays quiet until the metric recovers; you can instead have it repeat on an interval.

On the response step an alert can create and assign a new workflow to run when it fires, use one you already have, or do nothing. The firing payload carries the observed value, threshold, window, and the workflows that contributed to the number, which is how alerts reach Slack, email, or Telegram using nodes you already have. Firing history records what was true at the moment each alert fired and is kept for 90 days; acknowledging a firing changes the badge from Firing to Acknowledged without pretending the condition has cleared. The [Chat](../tabs/chat-tab.md) tab can answer what alerts exist and why or when one triggered. Alerts can be shared with users and [teams](../tabs/teams-tab.md).

See also [Analytics](../tabs/analytics-tab.md), [Traces](../tabs/traces-tab.md), and [Execution History](./execution-history.md).

<video src="/features/showcase/alerts.webm" controls playsinline muted preload="metadata" style="width:100%;border-radius:12px;margin:16px 0"></video>
<p class="github-video-link"><a href="../../../../public/features/showcase/alerts.webm">▶ Watch Alerts demo</a></p>

### [Analytics](../tabs/analytics-tab.md)

The Analytics tab shows execution metrics and trends. Summary stats include total executions, success rate, error rate, latency breakdowns, and total **Time Saved** (the sum of each workflow's estimated minutes saved per run × its successful runs). Most Used lists that same sum per workflow. A **Node Types** section charts the 10 node types with the most total time (as average duration per call), the most errors, and the most calls over time. Select a base time range (24h, 7d, 30d, or all), optionally filter by workflow, then drag across any chart to drill into a selected date range. Charts and workflow tables refresh to the selection, and auto refresh keeps metrics updated. It complements [Execution History](./execution-history.md) and the [Scheduled](../tabs/scheduled-tab.md) view when you need both past results and upcoming runs.

See also [Execution History](./execution-history.md), [Scheduled](../tabs/scheduled-tab.md), and [Evals](../tabs/evals-tab.md).

<video src="/features/showcase/analytics.webm" controls playsinline muted preload="metadata" style="width:100%;border-radius:12px;margin:16px 0"></video>
<p class="github-video-link"><a href="../../../../public/features/showcase/analytics.webm">▶ Watch Analytics demo</a></p>

### [Dashboard](../tabs/dashboard-tab.md)

The Dashboard tab is a Grafana-style space where you build grids of chart widgets, each rendered from its own hidden Heym workflow. Keep as many dashboards as you need and share each one with users or teams, read-only or editable; widgets always run with the owner's credentials, so everyone sees the same data. Describe a metric in plain language and the AI generates the widget, or add one manually and pick a chart type, previewed with sample data: bar, line, area, pie, table, numeric, gauge, scatter, proportion, bar gauge, Gantt, entity relationships, text, HTML, or HITL. An HTML widget shows your own HTML, CSS and JavaScript in a sandboxed frame. HITL is a carousel of your pending human reviews. The header shows `1/n pending`. The workflow name opens that run on the canvas. **Approve**, **Request changes**, and **Reject** resolve it, and the history icon beside the widget title opens that run in the history dialog on the same page. Its Settings can narrow it to one workflow's reviews, or to one agent or Slack approval step in it; such a widget shows them to everyone who can open that workflow and is hidden from anyone who cannot. Widgets cache their results, can be fine-tuned with AI (each change is saved to [Edit History](./edit-history.md)), cloned together with their complete workflow, rearranged with Tidy up, and dragged or resized in edit mode. Tables can show status chips and link their rows to a detail dashboard that reads the clicked row's record as `$page.record`, and a Run widget runs a workflow from the dashboard: on a dropped file, with its input fields, or with a Run button. Because each widget is a workflow, any data you can fetch — an [HTTP](../nodes/http-node.md) call, a [BigQuery](../nodes/bigquery-node.md) query, a [RAG](../nodes/rag-node.md) lookup, or [LLM](../nodes/llm-node.md) output — can become a chart. [Chat](../tabs/chat-tab.md) and the MCP `heym_chat` tool list your dashboards with their widgets, say which dashboard a workflow is on, create a dashboard and build several widgets on it in parallel (each one's data checked and an empty one fixed once), change several widgets at once as Fine-tune with AI does, add a new widget (an empty widget first, whose workflow Chat then builds and tests), put an existing workflow on a dashboard as a widget, rename or delete widgets, and tidy the layout as the Tidy up button does.

See also [Chart Output node](../nodes/chart-output-node.md), [Analytics](../tabs/analytics-tab.md), and [Execution History](./execution-history.md).

<video src="/features/showcase/dashboard.webm" controls playsinline muted preload="metadata" style="width:100%;border-radius:12px;margin:16px 0"></video>
<p class="github-video-link"><a href="../../../../public/features/showcase/dashboard.webm">▶ Watch Dashboard demo</a></p>

### [Evals](../tabs/evals-tab.md)

The Evals tab (at `/evals`) lets you create evaluation suites, add or generate test cases, optimize the suite prompt, and run evaluations against [Agent Node](../nodes/agent-node.md) workflows. Select one or more models, choose a scoring method (Exact Match, Contains, or LLM-as-Judge), optionally let a separate model or a [Decision Model](../nodes/decision-node.md) judge LLM-as-Judge answers, set runs per test (plus temperature and reasoning effort for Exact Match and Contains), then compare pass/fail and per-model outputs. Review run history for past evaluations, including the judge each run used, re-run one with the same judge, export it as JSON, and cross-check the underlying behavior in [Traces](../tabs/traces-tab.md). An **agent suite** checks one agent node instead: it shows the agent's baseline latency, USD cost, tokens and tool calls from its real runs, lets you mark each tool, MCP tool, sub-agent, sub-workflow or skill as one the agent must or must not call, sets upper bounds 20% above the baseline, runs the workflow a chosen number of times with the last run's inputs or AI-written ones, and scores every run with the reason it failed. The suite picker lists both kinds with their type and is searchable, and the [Workflow Analysis](./workflow-analysis.md) report suggests a suite for workflows with agent or LLM nodes.

See also [Agent Node](../nodes/agent-node.md), [Traces](../tabs/traces-tab.md), and [Execution History](./execution-history.md).

<video src="/features/showcase/evals.webm" controls playsinline muted preload="metadata" style="width:100%;border-radius:12px;margin:16px 0"></video>
<p class="github-video-link"><a href="../../../../public/features/showcase/evals.webm">▶ Watch Evals demo</a></p>

### [Teams](../tabs/teams-tab.md)

The Teams tab lets you create and manage teams. Create a team, add members by email, and remove members (creator cannot be removed). Share [workflows](../tabs/workflows-tab.md), [templates](../tabs/templates-tab.md), [credentials](../tabs/credentials-tab.md), [variables](../tabs/global-variables-tab.md), [vector stores](../tabs/vectorstores-tab.md), and [Drive files](../tabs/drive-tab.md) with teams from their respective share dialogs; all team members gain access. Edit team name and description or delete the team (removes all team shares).

See also [Teams](./teams.md), [Credentials Sharing](./credentials-sharing.md), and [Workflow Organization](./workflow-organization.md).

<video src="/features/showcase/teams.webm" controls playsinline muted preload="metadata" style="width:100%;border-radius:12px;margin:16px 0"></video>
<p class="github-video-link"><a href="../../../../public/features/showcase/teams.webm">▶ Watch Teams demo</a></p>

### [Scheduled](../tabs/scheduled-tab.md)

The Scheduled tab shows all active [Cron](../nodes/cron-node.md) workflows on a visual calendar. Switch between day, week, and month views to see when your automations are scheduled to run, then jump back to the related [workflow](../tabs/workflows-tab.md) when you need to edit the schedule.

See also [Cron](../nodes/cron-node.md), [Analytics](../tabs/analytics-tab.md), and [Execution History](./execution-history.md).

<video src="/features/showcase/scheduled.webm" controls playsinline muted preload="metadata" style="width:100%;border-radius:12px;margin:16px 0"></video>
<p class="github-video-link"><a href="../../../../public/features/showcase/scheduled.webm">▶ Watch Scheduled demo</a></p>

### [Logs](../tabs/logs-tab.md)

The Logs tab shows Docker container logs for the Heym stack (backend, frontend, PostgreSQL). Select container(s), filter by log level (All, INFO, WARNING, ERROR, DEBUG), and search within logs. Use it for debugging and troubleshooting. For workflow execution logs (node results, outputs), use [Execution History](./execution-history.md), [Traces](../tabs/traces-tab.md), or the Debug panel in the editor instead.

See also [Execution History](./execution-history.md), [Traces](../tabs/traces-tab.md), and [Canvas Features](./canvas-features.md).

<video src="/features/showcase/logs.mp4" controls playsinline muted preload="metadata" style="width:100%;border-radius:12px;margin:16px 0"></video>
<p class="github-video-link"><a href="../../../../public/features/showcase/logs.mp4">▶ Watch Logs demo</a></p>

### [DataTable](../tabs/datatable-tab.md)

The DataTable tab lets you create and manage structured data tables within Heym. Define typed columns (string, number, boolean, date, JSON), manage rows with inline double-click editing, import/export CSV, and share tables with users or [teams](./teams.md) with read/write permissions. Use the [DataTable node](../nodes/datatable-node.md) to access tables programmatically in workflows. A pinned **System tables** section at the top hosts the **LLM Cost Table**: a fixed-schema view of per-model prices and context windows synced from [models.dev](https://models.dev) in the background (every 24 hours, manual Refresh), where each user can override prices and contexts or add custom rows for models that models.dev does not list. These pricing rules drive the cost KPI and the per-model cost chart on the [Traces](../tabs/traces-tab.md) tab.

See also [DataTable node](../nodes/datatable-node.md), [Traces](../tabs/traces-tab.md), [Workflow Structure](./workflow-structure.md), and [Teams](./teams.md).

<video src="/features/showcase/datatable.webm" controls playsinline muted preload="metadata" style="width:100%;border-radius:12px;margin:16px 0"></video>
<p class="github-video-link"><a href="../../../../public/features/showcase/datatable.webm">▶ Watch DataTable demo</a></p>

### [Drive](../tabs/drive-tab.md)

The Drive tab shows all files generated by skills across your workflows. It lists each file with name, type, size, source node, creation date, and team-sharing state, and provides search, authenticated download, share, delete, and pagination controls. It is the dashboard companion to [File Generation](./file-generation.md), the [Drive](./drive.md) reference, and the [Drive node](../nodes/drive-node.md).

See also [Drive](./drive.md), [File Generation](./file-generation.md), and [Drive node](../nodes/drive-node.md).

<video src="/features/showcase/drive.webm" controls playsinline muted preload="metadata" style="width:100%;border-radius:12px;margin:16px 0"></video>
<p class="github-video-link"><a href="../../../../public/features/showcase/drive.webm">▶ Watch Drive demo</a></p>
