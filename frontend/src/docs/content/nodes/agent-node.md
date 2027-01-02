# Agent Node

The **AI Agent** node is an LLM node with tool calling. It can run Python tools, call connected canvas nodes as tools, connect to MCP servers, use skills, optionally act as an orchestrator that delegates to other agent nodes, call other workflows as tools, and pause for [human review](../reference/human-in-the-loop.md).

## Overview

| Property | Value |
|----------|-------|
| Inputs | 1 |
| Outputs | 1, plus optional `review` when HITL is enabled |
| Output | `$nodeLabel.text`, `$nodeLabel.fieldName` (when JSON output enabled), or a pending HITL payload while waiting for review |

## Core Parameters

### Credential & Model

| Parameter | Type | Description |
|-----------|------|-------------|
| `credentialId` | UUID | LLM credential (API key) from Settings |
| `model` | string | Model name (e.g. `gpt-4o`, `gemini-2.5-flash-lite`) |
| `fallbackCredentialId` | UUID (optional) | Fallback credential when primary fails |
| `fallbackModel` | string (optional) | Fallback model when primary fails |

Add credentials in the [Credentials](../tabs/credentials-tab.md) tab. The model list is loaded from the selected credential. If the primary credential or model returns an error, the node automatically retries with the fallback credential and model before failing. When the error comes after the agent has already called tools, the fallback model continues from that point with the same conversation, so those tools are not run again. A fallback that uses a different API format (for example Chat Completions and the Responses API) starts from the prompt instead.

With a Google credential for [Agent Platform (Vertex AI)](../reference/credentials.md#gemini-ai-studio-or-google-cloud), the model list depends on the location of the credential. To use a Gemini model that is not listed, type its ID in the model field and pick **Use "..."**.

### Prompts

| Parameter | Type | Description |
|-----------|------|-------------|
| `systemInstruction` | string | System prompt for the AI. Supports [expressions](../reference/expression-dsl.md). |
| `userMessage` | string | User message/prompt. Default: `$input.text` |
| `jsonOutputEnabled` | boolean | Structured JSON output |
| `jsonOutputSchema` | string | JSON Schema for structured output |
| `extraBodyEnabled` | boolean | Send provider-specific request parameters (default: `false`) |
| `extraBody` | string | JSON object merged into every API request the agent makes |

Use `$input.text`, `$nodeName.field`, and other [Expression DSL](../reference/expression-dsl.md) syntax.

### Reasoning models (o1, o3)

| Parameter | Type | Description |
|-----------|------|-------------|
| `temperature` | number | 0.0–2.0 (default: 0.7), for standard models |
| `reasoningEffort` | `"low"` \| `"medium"` \| `"high"` \| `"xhigh"` \| `"max"` | Reasoning depth for reasoning models. `xhigh` and `max` work only on models that accept them, such as GPT 5.6 and GPT 6; other models answer with a 400 |

When using a reasoning model (e.g. o1, o3), the UI shows **Reasoning Effort** instead of Temperature. For standard models, **Temperature** controls creativity.

Gemini models on [Agent Platform](../reference/credentials.md#reasoning-and-temperature) take a reasoning effort and a temperature together, so the node shows both.

**JSON output example:** When you need structured data from the agent (e.g. classification, extraction), enable JSON output and provide a schema. The agent returns JSON matching the schema; access fields by name on the node output:

```json
{
  "jsonOutputEnabled": true,
  "jsonOutputSchema": "{ \"type\": \"object\", \"properties\": { \"status\": { \"type\": \"string\", \"enum\": [\"APPROPRIATE\", \"INAPPROPRIATE\"] }, \"reason\": { \"type\": \"string\" } }, \"required\": [\"status\", \"reason\"] }"
}
```

Downstream nodes can use `$agentLabel.status`, `$agentLabel.reason`, etc. Same behavior as the [LLM node](../nodes/llm-node.md) JSON output, including the repair turns for a reply that is not the JSON the schema asked for. The agent repairs only its final answer, so its tool calls are not run again. On a custom or OpenAI-compatible credential the JSON response format is not sent with the tool turns, because several open-weight models stop calling tools when it is; the schema in the prompt guides the answer, and the repair turn then asks for the format with tools switched off.

## Human Review (HITL)

Use HITL when an agent may need approval at specific moments before important actions.

| Parameter | Type | Description |
|-----------|------|-------------|
| `hitlEnabled` | boolean | Adds human-review checkpoints to the agent |
| `hitlSummary` | string | Approval guidelines that tell the agent when human review is needed |
| `hitlDeciders` | expression | **Who decides**: email addresses of Heym users, comma separated. Left empty, everyone who can open the workflow or has the review link can answer. |

When HITL is enabled, the agent receives a `request_human_review` tool. Use the system prompt and
this guidelines field to explain which tool calls, sub-agents, sub-workflows, MCP actions, skills,
or side effects require approval. The agent can call that tool only when needed, including multiple
times in one run.

The reviewer-facing summary on the public page is generated from the agent's review request at
runtime. If the agent does not provide a summary explicitly, Heym derives one from the Markdown
review body.

For MCP tools, Heym asks the model to interpret your written HITL instructions as one of three
scopes: `always`, `once`, or `never`. That means freeform wording such as "for each call", "only
one time", or "never ask" is normalized before runtime gating is applied.

Each HITL checkpoint creates a one-time public review link at `/review/{token}`. A reviewer can:

- **Approve** the Markdown review text
- **Request changes** with a note: the agent revises its text and asks again
- **Edit** the text and approve their own version
- **Reject** it, and the workflow continues with `text: ""`

With `hitlDeciders`, the link asks for a sign-in and only the named people can answer.

When HITL is enabled, the node also exposes a `review` output handle on the canvas. Connect that branch to Slack, email, or other notification nodes if you want to broadcast the review URL and summary as soon as the run pauses.

The execution moves to `pending` until a reviewer responds. The review text is a single Markdown body, and the pending payload also includes shareable link text for external handoff. Nodes on the `review` branch run immediately when the pause is created; the normal output path continues only after approval. After approval, Heym resumes from the stored execution snapshot and the agent continues with the approved context. If a later step also needs approval, the agent can create another HITL checkpoint. To ask at a fixed point of the workflow instead, put an [Approval](./approval-node.md) node there. See [Human-in-the-Loop](../reference/human-in-the-loop.md) for payload shape, review URL behavior, and resume semantics.

HITL is available for text-mode agent output only. In v1 it cannot be combined with `jsonOutputEnabled`.


## Orchestrator Mode

When enabled, the agent can delegate tasks to other agent nodes in the workflow. If **Orchestrator mode is disabled**, the agent **cannot create agent→agent connections** in the canvas.

| Parameter | Type | Description |
|-----------|------|-------------|
| `isOrchestrator` | boolean | When `true`, agent gets a `call_sub_agent` tool |
| `subAgentLabels` | string[] | Labels of agent nodes this orchestrator can call |

**Sub-agents** must use `$input.text` in their User Message so they receive the orchestrator's prompt.

When the orchestrator calls multiple sub-agents in a single turn, they execute in parallel. See [Agent Architecture](../reference/agent-architecture.md) for details.

## Sub-Workflows

When configured, the agent receives a `call_sub_workflow` tool to execute other workflows.

| Parameter | Type | Description |
|-----------|------|-------------|
| `subWorkflowIds` | string[] | IDs of workflows this agent can call as tools |

Select workflows in the Sub-Workflows section of the agent config. The agent will call them with `workflow_id` and `inputs` (object matching the target workflow's input fields). Max depth: 5 nested sub-workflow calls.

## Canvas Node Tools

You can connect a supported workflow node to an agent's **tools** handle so the agent can call that node at runtime. This turns existing canvas actions and transforms into callable tools without writing Python.

Use canvas node tools when you want the agent to decide when to run a configured node, while still keeping credentials, static fields, and workflow-specific settings in the node UI.

### Agent-provided fields

Fields on a connected tool node can be marked with the bot icon. Marked fields become required tool parameters that the agent must provide when it calls the node. Unmarked fields stay fixed and are read from the node configuration.

For example:

- Connect a Slack node to an agent as a tool
- Keep the credential fixed in the Slack node
- Mark `message` as agent-provided
- The agent receives a Slack tool where it supplies only the message at runtime

What the agent supplies is always text. A `$` [expression](../reference/expression-dsl.md) in it, such as `$now` or `$global.note`, is not evaluated and arrives as written. Expressions in the agent's own prompts and in the tool fields you fill in yourself resolve as usual. A call whose text repeats an expression you use in the same node is not run, and the agent is told to try again without it.

If the node is not connected to an agent as a tool, the bot icon is hidden and the node behaves like a normal workflow step.

### Runtime behavior

When the agent calls a canvas node tool, Heym temporarily merges the agent-provided arguments into that node's data, executes the node, returns the node output to the agent, then restores the original node configuration. Tool nodes do not run as regular workflow steps through normal scheduling; they run only when the agent calls them.

Canvas node tools are useful with integration nodes such as Slack, Telegram, HTTP, Send Email, and data-shaping nodes such as [Set](./set-node.md). Trigger nodes, control-flow nodes, and terminal output mappers ([JSON output mapper](./json-output-mapper-node.md), [HTML output mapper](./html-output-mapper-node.md)) cannot be used as agent tools.

## Python Tools

Define custom tools the agent can call. Each tool has:

| Field | Type | Description |
|-------|------|-------------|
| `name` | string | Tool name (e.g. `count_characters`) |
| `description` | string | Description for the LLM |
| `parameters` | JSON Schema | OpenAI function-calling schema (object format) |
| `code` | string | Python function code |

**Parameters** must be a JSON object, not a string:

```json
{
  "type": "object",
  "properties": {
    "text": { "type": "string", "description": "Text to count" }
  },
  "required": ["text"]
}
```

**Example tool:**

```python
def count_characters(text: str) -> int:
    return len(text)
```

> **Sandbox.** Python tools run as untrusted code in a hardened, isolated sandbox by default (a Docker container, or a restricted pod on Kubernetes) (no network, no Docker socket, read-only filesystem, non-root). Imports are limited to an allowlist of safe standard-library modules. See [Security → Python Tool Sandbox](../reference/security.md#python-tool-sandbox) for configuration (`HEYM_PYTHON_TOOL_SANDBOX`).

| Parameter | Type | Description |
|-----------|------|-------------|
| `toolTimeoutSeconds` | number | Max seconds per tool execution (default: 30) |
| `requestTimeoutSeconds` | number | Max seconds to wait for each model response before timing out (default: 60). Raise it for slow or self-hosted providers (LiteLLM, vLLM, local models) and long multi-step runs. |

## MCP Connections

Connect to [Model Context Protocol](https://modelcontextprotocol.io/) servers to expose their tools to the agent.

| Parameter | Type | Description |
|-----------|------|-------------|
| `transport` | `"stdio"` \| `"sse"` \| `"streamable_http"` | Connection type |
| `timeoutSeconds` | number | Timeout for this connection (default: 30) |
| `label` | string | Optional display name |

**stdio** (local process):

| Field | Description |
|-------|-------------|
| `command` | Command to run (e.g. `npx`) |
| `args` | JSON array (e.g. `["-y", "@modelcontextprotocol/server-filesystem", "--path", "/tmp"]`) |
| `env` | JSON object of environment variables injected into the process (e.g. `{"GITHUB_PERSONAL_ACCESS_TOKEN": "ghp_..."}`) |

Most API-keyed stdio servers authenticate via environment variables rather than command arguments. Set `env` per-connection so each agent node can use a different credential without touching the host environment.

`env` values support [Expression DSL](../reference/expression-dsl.md), so you can pass workflow inputs as credentials instead of hardcoding secrets:

```json
{
  "command": "npx",
  "args": ["-y", "@modelcontextprotocol/server-github"],
  "env": { "GITHUB_PERSONAL_ACCESS_TOKEN": "$userInput.pat" }
}
```

The expression `$userInput.pat` is resolved at runtime against the workflow's input data before the MCP process starts. This lets you accept tokens from a trigger or input node rather than embedding them in the workflow definition.

Example — GitHub MCP with hardcoded token:

```json
{
  "command": "npx",
  "args": ["-y", "@modelcontextprotocol/server-github"],
  "env": { "GITHUB_PERSONAL_ACCESS_TOKEN": "ghp_xxxxxxxxxxxx" }
}
```

Example — GitHub MCP with dynamic token from workflow input:

```json
{
  "command": "npx",
  "args": ["-y", "@modelcontextprotocol/server-github"],
  "env": { "GITHUB_PERSONAL_ACCESS_TOKEN": "$userInput.pat" }
}
```

Example — GitHub MCP with a Heym GitHub credential:

```json
{
  "command": "npx",
  "args": ["-y", "@modelcontextprotocol/server-github"],
  "env": { "GITHUB_PERSONAL_ACCESS_TOKEN": "$credentials.MyGitHubToken" }
}
```

The built-in GitHub credential currently targets PAT-based auth. If you need organization access, use a PAT with the required org/repository permissions.

Example — Slack MCP:

```json
{
  "command": "npx",
  "args": ["-y", "@modelcontextprotocol/server-slack"],
  "env": { "SLACK_BOT_TOKEN": "xoxb-...", "SLACK_TEAM_ID": "T0123456" }
}
```

**SSE** (remote server):

| Field | Description |
|-------|-------------|
| `url` | SSE endpoint URL. Supports expressions (e.g. `$userInput.serverUrl`). |
| `headers` | JSON object for auth/custom headers. Values support expressions. |
| OAuth Login | For a concrete `http` or `https` URL, **OAuth Login** next to **Fetch tools** signs you in. Heym stores the token as a credential named `{agent name} - {MCP name}`. The workflow keeps only the credential id. |

**Streamable HTTP** (remote server):

| Field | Description |
|-------|-------------|
| `url` | MCP endpoint URL (e.g. `https://example.com/mcp`). Supports expressions. |
| `headers` | JSON object for auth/custom headers. Values support expressions. |
| OAuth Login | Same **OAuth Login** button as SSE. The saved credential can be shared with another user or a team. |

## Skills

Skills are SKILL.md instructions plus optional Python files and bundled assets. They extend the agent's system context and can add Python tools.

| Parameter | Type | Description |
|-----------|------|-------------|
| `name` | string | Skill name |
| `content` | string | SKILL.md content (instructions) |
| `timeoutSeconds` | number | Timeout for skill Python execution (default: 30) |
| `driveFilesEnabled` | boolean | Enables the runtime `heym_drive` helper for this skill (default: false) |
| `files` | array | Optional `{ path, content, encoding, mimeType }` entries (e.g. `.py` scripts or binary assets stored as base64) |

Skills can be added by dropping a `.zip` or `.md` file onto the Skills area.
After expanding a skill card, drop any file onto that skill to attach or replace a bundled file, including binary assets such as PDFs and images.
Use the download button on a skill card to export that skill as a `.zip` archive for backup or reuse in another workflow.

A skill with Python files gives the agent one tool, `skill_<name>`. The agent calls it with `script` (any `.py` file of the skill, by its path), `args` (command-line arguments, as separate strings) and `input` (the script's standard input). Without `script` the tool runs `main.py` or `run.py`, else the first Python file. The sandbox has no shell, Node.js, npm or LibreOffice, so a skill written for a shell (`python scripts/fill.py form.pdf out/`) runs through the tool instead: the agent passes that script and those arguments. Files the script writes to the folder named by the `_OUTPUT_DIR` environment variable, or to `{output_dir}` used in `args`, are saved to Drive, as in [File Generation](../reference/file-generation.md). Calls of a skill in one agent run share a workspace: a file an earlier call wrote stays in `{output_dir}` for later calls, so a skill can make a document and then check or convert it, and only new or changed files are saved again. The workspace is removed when the agent node ends. A script that exits with a non-zero code is reported to the agent as an error, with the end of its stderr.

Enable **Drive files** on a skill only when its Python code needs to read files from Heym Drive. Enabled skills receive a generated `heym_drive.py` helper at runtime and can call `list_drive_files`, `get_drive_file`, `get_drive_file_path`, `read_drive_file`, `read_drive_text`, or `read_drive_base64` with a Drive file id or exact filename. Filename lookup uses the newest accessible match. Disabled skills do not receive the helper.

Each skill card has four actions on the row below the title:

| Button | Description |
|--------|-------------|
| **Edit with AI** | Open Skill Builder to revise the skill from a chat prompt |
| **Download** | Export the skill as a `.zip` archive |
| **Remove** | Delete the skill from this agent node |
| **History** | Open skill history derived from [Edit History](../reference/edit-history.md) |

### Skill history

Skill history is **not** stored separately. It is derived from workflow Edit History snapshots: each saved workflow version includes the full agent node `skills` array.

From the History dialog you can:

- **Preview** a past snapshot (SKILL.md and file list)
- **Edit** — load a snapshot into the skill editor without reverting the whole workflow
- **AI Fine-tune** — open Skill Builder with that snapshot as the starting point
- **Revert** — restore only this skill from a past version (other nodes stay as they are)

History follows the same 7-day retention as workflow Edit History; a workflow version with a [comment](../reference/edit-history.md#comments) is kept longer. Saving the workflow after skill edits creates new history entries.

The Skills section also includes **AI Build**:

- Click **AI Build** to create a new skill from a chat prompt
- Click the sparkle button on an existing skill to revise it with AI
- Drop files into the prompt composer to attach them to the fine-tune comment; those files are also saved as bundled skill assets
- The modal streams assistant text while showing live `SKILL.md` and `.py` file previews
- **Download ZIP** exports the current preview without adding it to the node
- **Save & Add** saves the generated files back through the same ZIP parsing flow used by manual uploads

When editing with AI, Heym only sends text `.md` and `.py` skill files to the builder. Binary and other non-editable attachments are preserved and shared with the builder as path metadata so generated Python code can keep relative file references correct.
Select an attached file in the right panel and enable **Include this file in AI context** when the AI needs to inspect a bundled template. Text, PDF, and DOCX files are extracted into prompt context when possible; Heym does not apply a separate Skill Builder attachment-size cap beyond the platform request body limit.

## Extra Body

Some providers accept request parameters that the standard OpenAI-compatible fields do not
cover, such as disabling a model's thinking mode. Tick **Send extra request body** in the node
properties and enter a JSON object.

```json
{
  "extraBodyEnabled": true,
  "extraBody": "{ \"thinking\": { \"type\": \"disabled\" } }"
}
```

- **Disabled by default.** With the checkbox off, nothing extra is sent.
- Applied to **every** request in the tool-calling loop, not just the first turn, plus the
  fallback model attempt. Not applied to guardrail checks, which use a separate model.
- Must be a JSON **object**. An array, a scalar, or malformed text fails the node with
  `Invalid extra body JSON` rather than being silently dropped.
- `$` expressions are resolved before parsing. Because this is textual substitution, a resolved
  value containing a double quote or a newline produces invalid JSON and fails the node.

Same field and behavior as the [LLM node](./llm-node.md) extra body.

## Guardrails

Enable **Guardrails** in the node properties to block unsafe messages before the agent runs and an unsafe final answer after its tool calls. Single tool calls are not checked. See [Guardrails](../reference/guardrails.md) for the full reference.

## Persistent memory (graph)

Optional **per-agent-node** knowledge graph stored in the database. When enabled, Heym appends a Markdown summary of remembered entities and relationships to the **system instruction** before each run (only if the graph is non-empty). After a **successful** agent completion, a background job extracts new durable facts from the conversation and merges them into the graph.

| Parameter | Type | Description |
|-----------|------|-------------|
| `persistentMemoryEnabled` | boolean | Enable load + background extraction for this canvas node |

**Sub-agents** keep their **own** graph (keyed by their node id), separate from the orchestrator.

Use the pink **brain** control on the node (when memory is on or the model row is shown) to open the graph editor and optional **memory sharing** (other workflows/agents). Full behavior, REST paths, and JSON export details: [Agent Persistent Memory](../reference/agent-persistent-memory.md).

## File analysis

File analysis turns on by itself. When the agent's input or its resolved message carries a file of the run (a PDF, spreadsheet, CSV, DOCX, JSON or text file uploaded through the workflow's File Upload trigger or written by one of its nodes), the agent opens it in an isolated Python sandbox with no network. It gets `list_files`, `inspect_file` and `run_python` for those files in that run: it inspects the file first and then reads only what the task needs, instead of receiving the whole file. Files it writes to `heym_files.out_dir()` are saved to Drive and listed in the agent's `_generated_files`.

Pass the file in the message, for example `Summarize the risks in $Upload.file.id`. The agent opens only the files its input carried; other Drive files stay closed to it, whatever id a message contains. See [File Analysis](../reference/file-analysis.md) for the tools, limits and security model.

## Responses API and reasoning continuity

A **Use Responses API** checkbox routes the agent's model calls through the
[Responses API](https://platform.openai.com/docs/api-reference/responses) instead of Chat
Completions. It is off by default.

It matters most on a reasoning model such as `gpt-5` or the `o` series. The Responses API returns
the model's reasoning alongside each tool call, and the agent feeds those reasoning items back on
the next turn, so the model keeps its chain of thought across a multi-step tool loop instead of
re-deriving it after every tool result. The whole loop runs on the same path, including
[human review](#human-review-hitl) pause and resume, [context compression](#context-compression),
and the final answer.

The conversation itself stays in Heym. Heym sends the full input on every turn and carries the
reasoning as an encrypted blob, so nothing is retained on the provider's side between calls.
Reasoning items inside a span that context compression summarises are dropped along with it, since
an encrypted blob cannot be summarised.

It works with an OpenAI credential, and with a custom credential whose gateway supports the
endpoint. With a Google credential it stays disabled.

## Context Compression

When an agent runs many tool iterations with large results (web scraping, document reads, sub-workflow outputs), the accumulated message history can approach the model's context window limit. Heym automatically compresses the conversation history mid-run to prevent context overflow.

**How it works:**

1. Before each tool iteration, Heym estimates the current token count (~4 characters per token for text, and a flat 1,600 tokens per attached image).
2. If the estimate exceeds **80%** of the model's context window, compression is triggered. While the window still has room, Heym waits until there is at least 5% of it to summarize, so a long system prompt alone does not cause a summary on every iteration.
3. The message history is split into preserved and compressed sections:
   - **Preserved**: system prompt, first user message, most recent user message
   - **Compressed**: everything in between (assistant reasoning turns, tool calls, tool results)
4. The middle section is summarized using the **same model and credential** — no extra configuration needed.
5. The compressed summary replaces the middle as a single assistant message.

**Observability:**

Compression events appear as `Context compressed (N messages → summary)` entries in:
- The **Debug panel** tool call list during live execution
- The **Execution history** run detail view
- The **Traces tab** as a `context.compression` trace entry

Compression is automatic and always active for Agent nodes. It does **not** apply to LLM nodes, the Chat tab, or AI Assistant sessions.

## Related

- [Why Heym](../getting-started/why-heym.md) – How agents run and stay governed in production
- [Agent Persistent Memory](../reference/agent-persistent-memory.md) – Knowledge graph per agent node, optional sharing, API, editor
- [Agent Architecture](../reference/agent-architecture.md) – Sub-agents, orchestrator, skills, MCP, tool calling
- [Human-in-the-Loop](../reference/human-in-the-loop.md) – Public review pages, pending executions, approve/edit/refuse flow
- [Guardrails](../reference/guardrails.md) – Block unsafe content categories
- [Node Types](../reference/node-types.md) – Overview of all node types
- [AI Assistant](../reference/ai-assistant.md) – Chat UI for building workflows with natural language (distinct from the Agent node)
- [Expression DSL](../reference/expression-dsl.md) – Referencing data in prompts
- [Workflow Structure](../reference/workflow-structure.md) – Nodes, edges, and DSL format
- [Quick Start](../getting-started/quick-start.md) – Basic workflow with LLM and expressions
- [Credentials Tab](../tabs/credentials-tab.md) – Add API keys for the agent
- [MCP Tab](../tabs/mcp-tab.md) – Configure MCP for workflow tools
