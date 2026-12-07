# SSE Streaming

Workflows can stream execution events in real time with Server-Sent Events (SSE).

## Endpoint

`POST /api/workflows/{workflow_id}/execute/stream`

This endpoint uses the same workflow-level authentication, rate limiting, and response caching rules as the standard execute endpoint documented in [Webhooks](./webhooks.md).

## Enabling SSE in the cURL Dialog

Open the **Run with cURL** dialog in the editor and enable **SSE Streaming**.

When enabled, Heym:

- switches the generated command from `/execute` to `/execute/stream`
- adds `--no-buffer` so streamed events appear immediately in terminal output
- adds `Accept: text/event-stream`
- lets you configure per-node `node_start` messages directly in the dialog

## Event Protocol

Each SSE frame is newline-delimited JSON prefixed with `data: `.

| Event type | When it is emitted | Key fields |
|------------|--------------------|------------|
| `queued` | The workflow is at its [concurrency limit](./webhooks.md#concurrency-limit-and-queued-runs); sent again whenever the run's place changes | `execution_id`, `position`, `size`, `running`, `limit` |
| `execution_started` | Immediately after the request is accepted, or when a queued run starts | `execution_id`, `server_now_ms` |
| `node_start` | Right before a node begins execution | `node_id`, `node_label`, `started_at_ms`, optional `message` |
| `node_retry` | When a node retries | `node_id`, `attempt`, `max_attempts` |
| `node_complete` | After a node finishes | `node_id`, `node_label`, `status`, `output`, `execution_time_ms` |
| `final_output` | When an Output node returns early | `node_label`, `output` |
| `execution_complete` | After the workflow ends | `status`, `outputs`, `execution_time_ms` |

### Queued Runs

When the workflow is at its concurrency limit, the stream stays open and sends `queued` events while the run waits. A queued run executes in the background worker, possibly in another process, so its stream carries `execution_started` when the run starts and `execution_complete` when it ends, but no `node_start`, `node_complete` or token events in between. Its `execution_complete` has an empty `node_results`; open the run in [Execution History](./execution-history.md) for node detail. Closing the connection does not cancel a queued run. When the queue is full, the request is answered `429` before the stream opens.

## Per-Node Start Messages

The cURL dialog stores SSE settings on the workflow itself:

- **Send start** controls whether a `node_start` event includes a `message`
- **Start message** defaults to `[START] {nodeLabel}`
- clearing a custom message falls back to the default text
- `node_complete` is always emitted and always includes the node output

Example stored config:

```json
{
  "node-uuid-llm": {
    "send_start": true,
    "start_message": "[START] Draft reply"
  },
  "node-uuid-http": {
    "send_start": false,
    "start_message": null
  }
}
```

## cURL Example

```bash
curl -X POST --no-buffer \
  -H "Content-Type: application/json" \
  -H "Accept: text/event-stream" \
  -H "Authorization: Bearer <your-access-token>" \
  "https://app.heym.ai/api/workflows/{workflow_id}/execute/stream" \
  -d '{"message":"Hello"}'
```

Sample event stream:

```text
data: {"type":"execution_started","execution_id":"...","server_now_ms":1735660800000}

data: {"type":"node_start","node_id":"...","node_label":"LLM","started_at_ms":1735660800000,"message":"[START] LLM"}

data: {"type":"node_complete","node_id":"...","node_label":"LLM","status":"success","output":{"text":"Hello world"},"execution_time_ms":312}

data: {"type":"execution_complete","status":"success","outputs":{"LLM":{"text":"Hello world"}},"execution_time_ms":315}
```

## Security Notes

- `anonymous`, `jwt`, and `header_auth` workflows behave the same as the regular webhook endpoint
- response caching still applies when `cache_ttl_seconds` is configured
- workflow rate limits still apply when `rate_limit_requests` and `rate_limit_window_seconds` are configured
- the editor's own test runs bypass both cache and rate limiting, the same way they do for `/execute`; `test_run=true` from any other caller runs as a normal call

## Related

- [Webhooks](./webhooks.md) – Standard execute endpoint and cURL dialog
- [Parallel Execution](./parallel-execution.md) – How streaming fits into Heym's DAG scheduler
- [Canvas Features](./canvas-features.md) – Editor controls including Run with cURL
- [Security](./security.md) – Authentication and secret handling

## File uploads and run widgets

`POST /api/file-intake/u/{token}` (multipart) and
`POST /api/dashboards/widgets/{widget_id}/run` (JSON inputs) accept
`Accept: text/event-stream`. They send an immediate SSE comment and a heartbeat every
15 seconds while the workflow runs, followed by one JSON event:

```text
data: {"type":"result","result":{"run_id":"...","status":"success","output":{}}}
```

A failure after streaming starts sends `{"type":"error","status":500,"detail":"..."}`.
Validation and access refusals before streaming keep their HTTP status. Without that
Accept header, these endpoints keep their existing JSON response. A disconnected
listener does not cancel a run that has already started; check execution history
before submitting it again. File runs and run widgets appear in active executions
while running and retain the same execution ID in history.

## Long AI requests

A model can take minutes to answer, longer than a proxy such as Cloudflare waits for a silent
connection. These endpoints accept `Accept: text/event-stream` and then answer the same way
as run widgets: an SSE comment at once, a heartbeat every 15 seconds while the model works,
and one final `result` or `error` event carrying the JSON body the endpoint returns without
the header.

| Endpoint | What it does |
|----------|--------------|
| `POST /api/workflows/{workflow_id}/nodes/{node_id}/agent-memory/ai-insert` | Adds a text to an agent's memory graph |
| `POST /api/chats/instructions/draft` | Writes a team conversation's (a Heym Work Space's) instructions |
| `POST /api/dashboards/ai-plan` | Proposes the widgets of a page |
| `POST /api/dashboards/{dashboard_id}/widgets/ai-generate` | Builds a widget |
| `POST /api/dashboards/widgets/{widget_id}/ai-refine` | Changes a widget |
| `POST /api/data-tables/generate-schema` | Proposes a table or new columns |
| `POST /api/expressions/generate` | Writes an expression |
| `POST /api/decisions/generate-questions` | Drafts a Decision node's questions |
| `POST /api/alerts/ai-draft` | Drafts an alert |
| `POST /api/evals/suites/{suite_id}/optimize-prompt` | Rewrites a suite's prompt |
| `POST /api/evals/suites/{suite_id}/generate-test-data` | Adds generated test cases |

The work runs on its own once it starts: a closed connection does not stop it, and what it
saves is committed before the final event is sent. Refusals found after the stream starts,
such as a missing credential or a workflow you cannot edit, arrive as
`{"type":"error","status":404,"detail":"..."}` with the status and message the JSON answer
would have had.

Send an `Idempotency-Key` header (8 to 128 letters, digits or `_.:-`) to make a retry safe.
Heym runs a key once per user. Sending the same request again with the same key, for
example after the connection dropped, waits for the first run and returns its answer, or
returns the stored answer if it has finished, so a widget or a memory insert is never made
twice. The same key with a different body is refused with `409`. Answers are kept for an hour.
If the process running the request stopped before it finished, a retry gets
`{"type":"error","status":503,...}`; send it again with a new key.

Heym's editor and Heym Work send these requests with a key and reconnect on their own after a
dropped connection. Without the `Accept` header, every endpoint answers JSON as before.
