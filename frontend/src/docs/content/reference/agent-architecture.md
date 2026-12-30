# Agent Architecture

The [Agent Node](../nodes/agent-node.md) supports sub-agents, sub-workflows, canvas node tools, an orchestrator pattern, skills, MCP connections, tool calling, optional [persistent memory](./agent-persistent-memory.md) (per canvas node, with optional sharing to other agents), and optional [human review](./human-in-the-loop.md). This page describes the architecture.

## Sub-Agents

Sub-agents are agent nodes that an orchestrator can call via the `call_sub_agent` tool.

- **Orchestrator**: `isOrchestrator: true`, `subAgentLabels: ["researchAgent", "summarizerAgent"]`
- **Sub-agents**: Must use `$input.text` in their User Message so they receive the orchestrator's prompt
- **Tool**: `call_sub_agent` with `sub_agent_label` (enum) and `prompt`
- **Depth limit**: Max 5 nested sub-agent calls

### Execution Flow

1. Orchestrator decides to call a sub-agent
2. `_execute_sub_agent_tool` finds the target agent by label
3. Builds `synthetic_inputs = {"input": {"text": prompt}}`
4. Runs `_execute_agent_node` for the sub-agent
5. Result is returned to the orchestrator

### Parallel Sub-Agent Execution

When the orchestrator returns multiple `call_sub_agent` tool calls in a single turn, they are executed **in parallel**. For example, if the user asks about "Paris" and the orchestrator calls both `distanceAgent` and `foodAgent`, both run concurrently instead of sequentially.

- **Benefit**: Total time is roughly the slowest sub-agent, not the sum of all.
- **Hint**: Encourage the orchestrator to call multiple sub-agents in one turn when the task requires it.

## Sub-Workflows

When `subWorkflowIds` is configured, the agent can call other workflows via the `call_sub_workflow` tool.

- **Config**: `subWorkflowIds: ["workflow-uuid-1", "workflow-uuid-2"]`
- **Tool**: `call_sub_workflow` with `workflow_id` (enum) and `inputs` (object)
- **Depth limit**: Max 5 nested sub-workflow calls

### Execution Flow

1. Agent decides to call a sub-workflow
2. `_execute_sub_workflow_tool` fetches the workflow from `workflow_cache`
3. Builds `enriched_inputs = {"headers": {}, "query": {}, "body": inputs}`
4. Runs `WorkflowExecutor.execute()` for the sub-workflow
5. Result is returned to the agent

Sub-workflows cannot pause for HITL in v1. If a nested sub-workflow tries to enter a pending review state, the execution fails instead of suspending inside the nested call.

## Canvas Node Tools

Canvas node tools are workflow nodes connected to an agent through the `tool-input` handle. During agent setup, `_build_node_tool_schemas` scans those edges and adds one OpenAI-compatible tool schema per connected node.

- **Tool source**: `_source: "node_tool"`
- **Tool name**: derived from the connected node label, with suffixes added for duplicates
- **Tool parameters**: built from the node's `agentProvidedFields`
- **Fixed fields**: all node fields not listed in `agentProvidedFields` stay in the node configuration

### Execution Flow

1. Agent decides to call a connected node tool
2. `_execute_node_tool` copies the node data
3. Agent-provided arguments are merged into the configured node fields as text; only the expressions in the node's saved fields are evaluated
4. `execute_node` runs that node once with branch scheduling disabled
5. The original node data is restored
6. The node output is returned to the agent as the tool result

Tool nodes are excluded from normal workflow scheduling so they do not run twice. They execute only through the agent tool call path.

## Human-in-the-Loop

When `hitlEnabled` is set on an agent, the agent receives a `request_human_review` tool that it can call at specific approval checkpoints.

1. The system prompt and node HITL guidelines tell the agent which actions require approval
2. When the agent reaches one of those steps, it calls `request_human_review`
3. Heym stores a workflow execution snapshot and creates a public review request
4. The node result is marked `pending` with a review URL
5. The agent's `review` output handle is scheduled immediately so notification branches can run with the pending payload
6. Main execution scheduling stops until the reviewer responds
7. On `accept`, `changes`, `edit`, or `refuse`, the executor is rebuilt from the stored snapshot
8. The paused agent continues with the approved review context, revises its text and asks again on `changes`, or exits immediately on `refuse`
9. Downstream nodes continue after the resumed agent finishes. The `review` branch runs again only for a revised text
10. If a later action also requires approval, the agent can create another HITL checkpoint in the same run

The reviewer-facing summary is generated from the review request itself, so the node field can stay focused on approval policy and timing.

This lets agent workflows wait for external approval while preserving conversation history, completed node outputs, loop state, and other runtime context.

## Orchestrator Tool Executor

The custom tool executor routes:

- **Sub-agent calls** (`_source == "sub_agent"`) → `_execute_sub_agent_tool`
- **Sub-workflow calls** (`_source == "sub_workflow"`) → `_execute_sub_workflow_tool`
- **Canvas node tools** (`_source == "node_tool"`) → `_execute_node_tool`
- **Human review** (`_source == "hitl"`) → creates a pending HITL checkpoint
- **Other tools** → `_unified_tool_executor` (Python, MCP, skill tools)

It is used when HITL is enabled, when `isOrchestrator` with `subAgentLabels` is set, or when `subWorkflowIds` is configured.

## Skills

Skills extend the agent's system context and can add Python tools.

- **Shape**: `AgentSkill` = `{ id, name, content, files?, timeoutSeconds? }`
- **Content**: Prepended to the system instruction (joined with `---`)
- **Python tools**: For each skill with `.py` files, a `skill_{skill_name}` tool is added
- **Execution**: `skill_python_executor.py` runs the skill in the sandbox. The tool takes `script` (one of the skill's own `.py` files; default `main.py`, `run.py` or the first one), `args` (argv, never through a shell; `{output_dir}` is the folder whose files reach Drive) and `input` (stdin). A call with only `input` keeps the old shape: the input, or the arguments as JSON, on stdin. The result is the script's stdout, read as JSON when it is JSON

Skills can be added by dropping a `.zip` or `.md` file onto the Skills area in the [Agent Node](../nodes/agent-node.md) config.

## MCP Client

The MCP (Model Context Protocol) client connects to external tool servers.

- **Transports**: `stdio` (command + args) or `sse` (url + headers)
- **List tools**: `list_mcp_tools` → `ClientSession.list_tools()` → converted to OpenAI function format with `_source: "mcp"`
- **Execute**: `execute_mcp_tool` → `ClientSession.call_tool()` → result via `_extract_tool_result`

Configure MCP connections in the [MCP Tab](../tabs/mcp-tab.md) or on the agent node's `mcpConnections`.

## Tool Calling

The LLM service runs an `execute_with_tools` loop:

1. **Context compression check** — before each iteration, estimate token usage and compress if needed (see below)
2. Call the model with `tools` and `tool_choice: "auto"`
3. If `tool_calls` exist: for each call, run `tool_executor(tool_def, name, args, timeout)`
4. Append tool result to messages, repeat
5. Stop when no more tool calls or `max_tool_iterations` reached

### Tool Dispatch

`_unified_tool_executor` routes by `_source`:

| Source | Handler |
|--------|---------|
| `mcp` | `execute_mcp_tool` |
| `skill` | `execute_skill_python` |
| (default) | `execute_tool` (Python code tools) |

Tools use OpenAI function-calling format: `name`, `description`, `parameters` (JSON schema).

## Context Compression

To prevent context overflow on long-running agents, Heym automatically compresses the accumulated `messages` list before each tool iteration.

### Algorithm

1. **Estimate tokens**: `total_chars / 4` for text across all messages, plus a flat 1,600 tokens per attached image (fast, no tokenizer needed)
2. **Threshold check**: if `estimated_tokens < context_limit × 0.80`, skip compression
3. **Context limit**: the context you entered for the model in the [LLM Cost Table](../tabs/datatable-tab.md#llm-cost-table-system-table); then the synced size in that table; then a built-in table of model families (`gpt-4o` → 128K, `claude-3-5-sonnet` → 200K, `gemini-2.0-flash` → 1M, etc.); then `client.models.retrieve(model).context_window`; default 200K
4. **Anchor preservation**: always keep
   - First `system` message (agent identity and instructions)
   - First `user` message (original task)
   - Last `user` message (most recent instruction)
5. **Summarize middle**: everything between first and last user message is serialized and sent to the same model with a summarization prompt
6. **Rebuild**: `[system, first_user, assistant(summary), last_user]`

Compression is skipped if there are fewer than 2 distinct user messages (no middle to summarize) or if the LLM summarization call fails (safe fallback: return original messages).

### Observability

Each compression event is recorded as:
- A `_context_compression` entry in `tool_calls_collected` → visible in Execution History run detail
- An `on_tool_call` event with `phase: "compression"` → rendered in the Debug panel as `Context compressed (N messages → summary)`
- A `context.compression` LLM trace entry → visible in the Traces tab with before/after token estimates

Agent tool calls also emit richer observability:

- Per-call lifecycle fields on `tool_calls`: `tool_call_id`, `status` (`success` / `error` / `pending` / `timeout` / `cancelled`), `started_at`, `finished_at`, `elapsed_ms`
- Aggregate `tool_metrics` on the agent result (counts by status plus total/max duration); `_context_compression` entries are excluded from those counts
- Opt-in OpenTelemetry child spans named `heym.agent.tool.execute` (see [OpenTelemetry Tracing](./opentelemetry.md))
- Persisted LLM trace / execution-history `tool_calls` payloads are redacted and size-bounded; live HITL resume state keeps originals for matching

## Related

- [Why Heym](../getting-started/why-heym.md) – Multi-agent orchestration across the agent lifecycle
- [Agent Node](../nodes/agent-node.md) – Configuration and parameters
- [Agent Persistent Memory](./agent-persistent-memory.md) – Knowledge graph per agent node and peer sharing
- [Human-in-the-Loop](./human-in-the-loop.md) – Review links, pending payloads, and resume behavior
- [OpenTelemetry Tracing](./opentelemetry.md) – Workflow, node, and Agent tool spans
- [Node Types](./node-types.md) – Agent and related nodes
- [Parallel Execution](./parallel-execution.md) – DAG-based and sub-agent parallel execution
- [MCP Tab](../tabs/mcp-tab.md) – Configure MCP connections
- [Expression DSL](./expression-dsl.md) – `$input.text` for sub-agents
