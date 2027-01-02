# Execution History

Execution history records workflow runs: inputs, outputs, node results, status, and trigger
source. Use it to watch an active production run, inspect past runs, debug failures, or re-run
with the same inputs via **Bring to Canvas**.

## Overview

Each execution stores:

| Field | Description |
|-------|-------------|
| **Inputs** | Request body or run inputs (e.g. `text` for Input node) |
| **Outputs** | Workflow-level outputs |
| **Node results** | Per-node outputs, status, and execution time |
| **Status** | `success`, `error`, `pending`, `skipped`, or `failed` (see [Crash Recovery](#crash-recovery)) |
| **trigger_source** | How the run was triggered (see [Triggers](./triggers.md)) |
| **Started by** | The signed-in user who started the run, shown as an avatar and name in the run list (see [Who started a run](#who-started-a-run)) |

## Who started a run

Both history dialogs show the user's **avatar and name** (their Gravatar, or their initial) next to the trigger tag of a run that a signed-in user started: from the editor, through the API with a session, API key or [execution token](./execution-tokens.md), from [MCP](../tabs/mcp-tab.md) tools, from a [Board](../tabs/board-tab.md) card, or from Chat. Runs started by a trigger with no user (a schedule, a webhook without a session, Slack, Telegram and other messaging triggers) show only their tag. Chat and assistant runs in All History show your own name.

Nothing is backfilled: runs recorded before this was added show no name. Deleting a user removes the name from their runs and keeps the runs.

## Accessing History

| Location | Scope |
|----------|-------|
| **Editor** toolbar | Current workflow only |
| **Docs** view header | Current workflow only |
| **Dashboard** header (Chat tab) | All workflows + chat/assistant runs |
| **Evals** view header | All workflows + chat/assistant runs |

Click the **History** button (clock icon) to open the dialog.

## Per-workflow vs All History

- **Per-workflow** (Editor, Docs): Shows runs for the workflow you have open. Use **Clear history** to remove runs for that workflow only.
- **All History** (Dashboard, Evals): Shows runs across all workflows and chat/assistant sessions. Coverage matches workflow access: workflows you own, workflows shared with you directly, and workflows shared with a team you belong to. Use **Clear all history** to remove all records you own. History for shared workflows will be retained.

## Bring to Canvas

**Bring to Canvas** loads a selected run's inputs and node outputs into the current workflow.

### What it loads

- **Inputs** → Run input panel (e.g. `text` for Input node, or custom fields)
- **Node results** → Execution result panel shows past outputs per node
- **Execution result** → Status, outputs, and timing from the run

### Behavior by context

- **In Editor** (per-workflow history): Applies immediately to the open workflow and closes the dialog.
- **From All History** (Dashboard/Evals): Navigates to the workflow editor, then applies the data when the editor loads. Only available for workflow runs, not for chat, assistant or one-time runs.

### One-time runs

A [one-time job in Chat](../tabs/chat-tab.md#doing-something-once) runs in a temporary workflow that is deleted afterwards. Its run stays in All History with the tag **One-time**, its inputs, its outputs and the result of every step. Only you see it. There is no workflow left to open, so it has no **Bring to Canvas**, **Ask AI** or timeline.

### Execution deep link

Opening a workflow at `/workflows/{workflowId}/{executionId}` automatically brings that execution onto the canvas — the same as selecting the run and choosing **Bring to Canvas**. This makes a specific past run shareable as a URL. If the execution can't be found (wrong or deleted id), the editor falls back to loading the plain workflow.

Ctrl/Cmd+click a run in either history list to open that deep link in a new browser tab. The current tab and the open dialog stay as they are. Chat, assistant and one-time runs have no workflow to open, so the shortcut only selects them, like a plain click.

### Canvas Re-run bar

After **Bring to Canvas** (or opening an execution deep link), a dismissible action bar appears at the **bottom-center** of the canvas with two quick actions:

- **Re-run** (orange) – Re-executes the workflow using the inputs from the brought history run.
- **Re-run with Data** – Runs the workflow with the brought run's recorded node outputs **ephemerally pinned for that run only** (without modifying saved pins on the workflow or adding Edit History entries). Nodes you edited after bringing the run execute fresh so your changes are tested against pinned upstream data.
  - When the brought run includes failed nodes (`error`), clicking **Re-run with Data** opens a menu so you can choose **Re-run failed nodes** (pin successful outputs and re-execute failed nodes) or **Don't re-run failed nodes** (pin all recorded outputs).

### Use cases

- Re-run a workflow with the same inputs
- Debug a failed run by inspecting inputs and node outputs
- Compare outputs across runs

## Ask AI

Both history dialogs have an **Ask AI** button (sparkle icon) next to their title. It opens the [Chat tab](../tabs/chat-tab.md#asking-about-a-run) in a new conversation with the workflow and the selected run attached as removable chips. Ask why the run was slow, what failed, or have Chat fix the workflow. Chat reads that exact run, including its per-node trace and errors.

In the All History dialog, **Ask AI** appears only while a workflow run is selected; chat and assistant runs do not show it.

## Run timeline

In the run detail, the **Timeline** button (timer icon) next to **Expand All** swaps the **Steps** list for a span timeline. While the timeline shows, the same button reads **Logs**; click it to return to the list. In All History the button appears for workflow runs only. The timeline draws one bar per node at the time it started, so you can see which node took how long and which ones ran in parallel. Hover a bar for its duration; click it to open the same details inspector as the editor's [execution timeline](#execution-timeline-details). The view you pick stays while the dialog is open.

Runs recorded before node start times were stored are laid out one after another by duration.

## Execution Highlights

After a live run — or after **Bring to Canvas** — a dismissible **Execution Highlights** popup appears in the **top-right of the Canvas**. It's a quick way to see *what each node produced*, listed top-to-bottom in execution order. Close it with the **✕**; it reopens on the next run.

### What's shown

| Record | Source | Auto? |
|--------|--------|-------|
| **Input** | The run's input parameters (input/trigger node) | Yes |
| **Output** | The output node's result — or, if there is none, the last node's message | Yes |
| **Agent / LLM** | Each agent or LLM node's output | Yes |
| **Output** | Any other node with **Highlight Node Output** enabled | Opt-in |

Nodes that are already auto-highlighted (input / output / last / agent / llm) never appear twice, even if you also enable the toggle.

### Each record

- Shows `Node — message…` with the first **250 characters**; click a row to expand it and render the **full message as Markdown**, with a **Copy** button.
- A node that ran multiple times (e.g. inside a loop) shows `Node (N)` with a `‹ i / N ›` selector — pick which run to view; each node's selector is independent.

### Highlight Node Output

Every node **except Agent and LLM** has a **Highlight Node Output** checkbox in its properties panel (default off). Enable it to add that node's output to the popup. A small ✦ badge appears on highlighted nodes on the canvas. In the [workflow DSL](./expression-dsl.md) this is the node-data field `"highlight": true` (defaults to `false`).

### On dashboards

Dashboard widget cards that ran a workflow show a ✦ **Execution highlights** button in the card header; click it to open the same popup for that widget's run, with the widget's drawn output as the prominent record.

## Running Executions

Both history dialogs show **currently running executions** at the top of the list, before past runs.

- A spinning indicator and **Running** label appear with the start time
- Click **Open live** to attach the editor to that exact run without restarting it
- The canvas first restores nodes that have already completed, then receives
  `node_start`, `node_complete`, and final execution events over SSE
- The current node pulses on the canvas, downstream nodes keep their pending animation, and
  the Debug panel adds each result as it arrives—just like a run started from the editor
- Click **Cancel** to stop the execution immediately
- Cancelling from any dialog (Editor or Dashboard) also closes the active SSE stream in any open canvas tab for that workflow, so the editor state resets cleanly
- After cancellation, the running entry disappears on the next refresh; press **Refresh** to update the list manually
- If you cancel a run that has already finished, the request is a no-op

Runs waiting for a [concurrency slot](./webhooks.md#concurrency-limit-and-queued-runs) are listed in the same section with a **Queued 2/5** label, their place in line and the queue size. They have no **Open live** button because nothing is running yet; **Cancel** takes a waiting run out of the queue and records it as `cancelled`. A run that waited longer than the workflow's max wait is recorded as `expired`, and a run turned away by a full queue as `queue_full`; both have their own badge in the run list.

The live URL is `/workflows/{workflowId}/{executionId}`. The observer is read-only: leaving
the editor only disconnects that browser tab and never stops the workflow. Active snapshots
are shared through PostgreSQL, so opening a run still works when the trigger and the editor
request land on different backend workers.

## Crash Recovery

If the server restarts (deploy, container restart, or crash) while a workflow is running, that run's worker stops mid-execution. Heym automatically recovers these interrupted runs instead of leaving them stuck as **Running**.

- On the next startup, the elected leader process detects orphaned runs — instantly for a graceful restart, or within ~60 seconds for a hard crash (once heartbeats clearly stop).
- Recovered runs are **re-run from scratch with the same inputs** (not resumed from where they stopped), using the current workflow definition. On completion they record a normal terminal entry (e.g. `success`), so history shows the run as completed.
- A run is retried **once**. If the recovery attempt is also interrupted — or the workflow has since been deleted — the entry is recorded as `failed`.
- This works the same across a single container and multi-worker deployments; only the leader performs recovery, so a run is never recovered twice by different workers.

### Auto-recover toggle

The editor **Execution Log** (run) panel has an **Auto-recover** checkbox, **on by default** per workflow.

- **On**: interrupted runs of this workflow are re-run as described above.
- **Off**: interrupted runs are not re-run and are recorded with status `skipped`.

> Sub-workflow runs are not recovered independently — they are re-driven by their recovered parent run. Triggers with their own redelivery (RabbitMQ, scheduled/cron, IMAP) may also redeliver on restart, so a recovered run can occasionally execute twice.

## Pending Human Review

Runs that pause for [Human-in-the-Loop](./human-in-the-loop.md) approval are written to history immediately with status `pending`.

- The pending agent node stores a review payload including `reviewUrl`, `draftText`, and `expiresAt`
- Any nodes connected to the agent's `review` handle can also run before the human responds, and their node results are stored in the same pending history entry
- History dialogs show the review link so owners can copy or open it
- History dialogs and the editor Debug panel show every human decision after the run resumes: approvals, corrections, change requests with their note, the answer picked and the fields filled in
- When a reviewer decides, the same history entry is updated with the final execution result
- A run whose question nobody answered ends as `cancelled`, with "Nobody answered within 7 days" as its reason
- If the same run pauses for HITL more than once, the history entry stays the same while each checkpoint gets its own one-time review link

This is especially useful for portal runs and long-lived workflows that may wait hours or days before continuing.

## Copy

Use **Copy** next to Inputs or Outputs to copy the JSON to the clipboard.

## Encrypted runs

When a workflow has **Encrypt run history** on, its runs show a lock icon and open as **Encrypted run** without inputs, outputs or node results. Click **Unlock** and confirm to decrypt the run on the server; the unlock is written to the audit log. A locked run cannot be brought to the canvas, and **Open live** on a running one asks for the same confirmation. See [Run History Encryption](./run-history-encryption.md).

## Delete a run

Hover a run in either list and click the trash icon that appears to delete that run only. A confirmation asks first, and deleting cannot be undone.

- Only the workflow owner can delete a workflow run, as with **Clear history**. Runs of a workflow shared with you show no trash icon.
- In All History you can also delete your own chat, assistant and one-time runs.
- An [encrypted run](./run-history-encryption.md) can be deleted without unlocking it.
- Sub-workflow runs of that run are entries in their own workflows' histories and stay.
- Each deletion is written to the [audit log](./audit.md) as `workflow.history_delete`, and a refused attempt as `outcome=denied`.

## Clear History

- **Per-workflow**: In the Editor history dialog, click **Clear history** to remove runs for the current workflow.
- **All History**: In the Dashboard/Evals history dialog, click **Clear all history** to remove all execution records you own. Runs from shared workflows are retained. This action cannot be undone.

## Execution timeline details

When the editor's **Execution Log** is open, click the timer button to show the execution timeline. Select a span to open an inline details inspector that takes over the rows area. It shows the selected step's status, duration, attempt count, retry information, errors, trace ID, and a compact output preview. Object and array outputs use the same `JsonTree` viewer as the rest of the Debug panel; scalar values use a text preview. When a step's output holds images anywhere in it (Playwright screenshots, generated images, image files, or base64 images in a request body), they appear as thumbnails above the output, and the JSON shows a short placeholder in place of the raw base64. Click a thumbnail to open it in a lightbox; the arrow buttons or ←/→ keys step through every image in the run, with a counter such as `2 / 5`. Use **Open trace** for LLM and Agent spans when a trace ID is available.

## Mobile node detail

On a phone, the editor displays a full-screen workflow tree instead of the freeform canvas. Tap a tree node with a recorded result to open its execution as a full-screen detail. The view provides separate **Input Data**, **Output Data**, and **Errors** tabs. The output tab displays the recorded result and offers **Copy Output**; the input tab shows the selected node's configuration, and the errors tab shows the recorded error when the node failed. Use **Back to workflow** or the close button to return to the tree.

The canvas and dashboard history dialogs keep their run controls on one row and place the available tag and instance filters in a responsive grid. Their filter menus use the same in-app selector, so the selected checkmark has a consistent gutter and baseline with every option label.

## Related

- [Operations Runbook (L1): Queue backlog](./operations-runbook.md#queue-backlog-or-apparently-stuck-runs) - Distinguish queued, held, interrupted, and recovered executions before replay
- [Triggers](./triggers.md) – How workflows are started; history records `trigger_source` (including `board` for runs started by [Board](../tabs/board-tab.md) card moves and follow-ups)
- [Human-in-the-Loop](./human-in-the-loop.md) – Pending review URLs and resume behavior
- [Run History Encryption](./run-history-encryption.md): Encrypt a workflow's runs and unlock them with an audit trail
- [Edit History](./edit-history.md) – Version control for workflow saves (revert, diff)
- [Quick Start](../getting-started/quick-start.md) – Build and run your first workflow
- [Workflows Tab](../tabs/workflows-tab.md) – Create and manage workflows
