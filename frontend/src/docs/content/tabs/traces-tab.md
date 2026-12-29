# Traces Tab

The **Traces** tab shows LLM execution traces. Inspect request/response payloads, timing, tool calls, and debug [Agent](../nodes/agent-node.md) and [LLM](../reference/node-types.md) node behavior, plus aggregate metrics (calls, tokens, cost, latency, error rate) across any time window.

<video src="/features/showcase/traces.webm" controls playsinline muted preload="metadata" style="width:100%;border-radius:12px;margin:16px 0"></video>
<p class="github-video-link"><a href="../../../../public/features/showcase/traces.webm">▶ Watch Traces demo</a></p>

## Stats Header

The page opens with a stats summary above the trace list, computed across the selected time range and other active filters:

- **KPI cards** – Total Calls, Total Tokens, Total Cost (USD), Avg Latency, Error %
- **Tokens by Model** – Donut chart of token volume per model
- **Cost by Model** – Donut chart of USD spend per model. Models without pricing show a "Configure pricing" link to the [LLM Cost Table](./datatable-tab.md#llm-cost-table-system-table)
- **Calls Over Time** – Stacked area chart of successful vs failed calls per bucket (5 min / 15 min / 30 min / 1 h / 6 h / 1 day, chosen automatically per range)
- **Tokens/sec by Model**: Output speed per model as the caller experiences it: completion tokens divided by the time spent waiting on the model, network and first-token wait included. Only successful calls with output count; for Dashboard Chat turns, time spent running tools is left out. Models are sorted fastest first
- **Unpriced models notice** – Appears below the charts when some traced models have no pricing row, linking to the LLM Cost Table

## Time Range

A single **Time range** selector at the top of the filter bar drives both the stats header and the trace list. Choices: Last 1 hour, Last 3 hours, Last 6 hours, Last 24 hours, Last 7 days (default), Last 30 days, All time. Changing the range resets pagination and reloads charts and list together.

## Asking Chat

[Chat](./chat-tab.md#asking-about-llm-spend) and `heym_chat` over MCP answer questions about these numbers, for example "how much did we spend in the last 24 hours, by model?". They read the same stats with the same time ranges and filters, so the answer matches this page.

## Trace List

- Paginated list of recent traces within the selected time range
- Each trace shows: workflow, node, credential, timestamp, duration
- [Playwright](../nodes/playwright-node.md) AI step and Auto Heal calls appear under the workflow and Playwright node that made them
- Click a trace to open the detail view
- Use **Prev / Next** inside the detail dialog to move between traces without closing it

## Filtering

- **Time range** – 1h / 3h / 6h / 24h / 7d / 30d / All; filters charts and list together
- **Credential** – Filter by credential (API key) used
- **Source** – Filter by workflow or execution source
- **Search** – Search by model, workflow, credential, or node label
- **Refresh** – Reload the current page of traces

## Trace Detail

When you open a trace:

- **Steps** – A top-to-bottom timeline that reads the trace as an ordered chain: System → User → Assistant → Tool → Answer. Each step is collapsible; expanding one shows a readable detail (message text, or a tool's arguments and result) followed by that step's JSON. JSON content in every event type—including MCP calls and JSON-RPC payloads—opens in an expandable tree by default, with the first level expanded. Use **Tree / Raw** to switch between the formatted structure and the original text. Malformed JSON remains visible as plain text. Tool steps display their duration and an MCP/Skill badge where applicable, plus pending / timeout / cancelled badges when the tool-call status is set. The Answer step can show aggregate `tool_metrics` badges (call counts by status and total tool duration). When a trace records each model call, as a Dashboard Chat message and a routed agent do, an **LLM** step sits before the tools that call requested, and the **Duration Breakdown** lays every model call, tool, and routing decision out on one timeline; hover the invocation row, a model call row, or a routing decision row to see its prompt and completion tokens; the invocation row also lists what each model call used. A tool between two model calls shows an estimate (`~N tok`) of how much its output added to the next call's prompt, in the Steps timeline and on hover in the Duration Breakdown; tools asked for by the same call split that growth by result size. A Dashboard Chat message is a single trace, however many tool rounds it took. Traces without a message chain (for example image generation) show a minimal Request → Response timeline.
- **Request** – Full request payload sent to the LLM, with **Tree / Raw** JSON views
- **Response** – Model response, including tool calls if any, with **Tree / Raw** JSON views
- **Tool metrics** – When present on the response, a compact summary of tool call counts (`success` / `error` / `pending` / `timeout` / `cancelled`) and total tool duration
- **Timing breakdown** – `llm_ms`, `tools_ms`, `mcp_list_ms` for performance analysis
- **Tool calls** – Tool name, arguments, result, status, and elapsed time
- **Skills included** – Skills passed to the model in the request
- **Go to Workflow** – Jump directly to the related workflow from the trace detail dialog

## Copy and Export

- Copy request or response JSON to clipboard; copying always uses the complete raw payload regardless of the active view
- Use for debugging or sharing with support

## Maintenance

- **Clear All** – Delete all saved traces after confirmation
- Pagination controls show the current visible range (for example `1-25 of 240`)

## Related

- [Why Heym](../getting-started/why-heym.md) – LLM observability across the agent lifecycle
- [Agent Node](../nodes/agent-node.md) – Agent node with tool calling
- [Node Types](../reference/node-types.md) – LLM and Agent nodes
- [Credentials Tab](./credentials-tab.md) – Credentials used in traces
- [OpenTelemetry Tracing](../reference/opentelemetry.md) – Opt-in OTel export for workflow, node, and Agent tool spans
- [DataTable Tab](./datatable-tab.md) – Hosts the LLM Cost Table used by the cost chart
- [Contextual Showcase](../reference/contextual-showcase.md) – Compact page guide for dashboard surfaces
