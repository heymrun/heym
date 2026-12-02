# Canvas Bulk Pin Shortcut & Execution History Re-run Bar

Date: 2026-12-02
Status: design approved in chat, spec under review

## Goal

Speed up debugging and re-testing workflows from the canvas without building a heavy synthetic dry-run simulator:

1. Extend the canvas `p` shortcut so pressing `p` with no node selected (empty canvas) toggles pin data across all nodes that have output data, and pressing `p` with multiple nodes selected toggles pin data across the selection.
2. When a past run is brought onto the canvas from Execution History (**Bring to Canvas** or `/workflows/:id/:executionId`), show a dismissible bottom-center action bar with:
   - An orange **Re-run** button that re-executes the workflow using the brought run's inputs.
   - A **Re-run with Data** button right next to it that runs the workflow with the brought run's node outputs **ephemerally pinned for that run only** — without mutating stored pins or creating extra Edit History revisions.
   - When the brought run contains failed (`status === "error"`) nodes, clicking **Re-run with Data** opens a small dropdown letting the user choose whether failed nodes should re-run or be skipped with their recorded output.

## Decisions

| Question | Decision |
|----------|----------|
| `p` with no node selected | Bulk toggle pin across all eligible nodes on the canvas (unpin all if any node is currently pinned; otherwise pin all nodes with successful output). Falls through to canvas node search only when no node is pinned and no node has successful output. |
| `p` with multiple nodes selected | Bulk toggle pin across the selected nodes using the same rule, matching `d` (`toggleSelectedNodesActive`). |
| Action bar placement | Floating pill at the **bottom-center** of the canvas (between bottom-left `Controls` and bottom-right `MiniMap`, above `DebugPanel`). Avoids colliding with top-right `HighlightPopup`. |
| **Re-run with Data** pin lifetime | **Ephemeral for that run only** — never persisted to `Workflow.nodes`, zero Edit History churn, safe on tab close, and works on read-only workflows. |
| **Re-run with Data** when failed nodes exist | Clicking **Re-run with Data** opens a 2-option dropdown: **Re-run failed nodes** (recommended: pin only `status === "success"` nodes so failed nodes and their downstream re-execute) vs **Don't re-run failed nodes** (pin both successful and failed nodes that have outputs). When no failed nodes exist, clicking **Re-run with Data** runs immediately with no dropdown. |
| Edited nodes after Bring to Canvas | Nodes whose `data` was modified after bringing the history run are excluded from the ephemeral pin map so the user's edits actually execute against pinned upstream outputs. Explicit manual `node.data.pinnedData` always takes precedence over ephemeral pins. |

---

## Feature 1: Canvas `p` Shortcut — Bulk Pin / Unpin

### Behavior

In `frontend/src/components/Canvas/WorkflowCanvas.vue`, the `p` / `P` keydown branch (active when `!workflowStore.nodeSearchQuery` and not typing in an input) handles three selection states:

1. **Single node selected** (`selectedNodeIds.size <= 1 && selectedNodeId`):
   - Preserves existing behavior: if `canTogglePin(selectedNodeId)`, call `togglePinnedData(selectedNodeId)` and return.
   - Disabled in read-only mode (`workflowStore.isReadOnly`).
2. **Multiple nodes selected** (`selectedNodeIds.size > 1`):
   - Calls `workflowStore.toggleSelectedNodesPinnedData()`.
   - If the helper returns `{ changed: true, ... }`, returns early (does not start canvas search).
3. **No node selected** (`!selectedNodeId && selectedNodeIds.size === 0`):
   - Calls `workflowStore.toggleAllPinnedData()`.
   - If the helper returns `{ changed: true, ... }`, returns early (does not trigger type-to-search with `"p"`).
   - If no node is currently pinned and no node has a successful execution result, returns `{ changed: false }` and falls through to existing canvas type-to-search behavior.

### Bulk Toggle Rule (`frontend/src/stores/workflow.ts`)

Both `toggleAllPinnedData()` and `toggleSelectedNodesPinnedData()` delegate to one shared private helper `togglePinnedDataForNodes(targetNodes: WorkflowNode[])`:

- **Read-only guard**: If `isReadOnly.value`, return `{ changed: false, action: "noop", count: 0 }`.
- **Currently pinned set**: `targetNodes.filter((n) => n.data.pinnedData != null)`.
- **Pinnable-from-output set**: `targetNodes.filter((n) => n.type !== "sticky")` whose latest `NodeResult` in `nodeResults.value` (via `getLatestNodeResultForNode`) has `status === "success"` and `output !== undefined`.
- **Decision**:
  - If `currentlyPinned.length > 0`: clear `pinnedData: null` on every node in `currentlyPinned`.
  - Else if `pinnableFromOutput.length > 0`: set `pinnedData: clone(latestResult.output)` on every node in `pinnableFromOutput`.
  - Else: return `{ changed: false, action: "noop", count: 0 }`.
- **Undo/redo & dirty state**: Call `saveToHistory()` **once** before mutating all affected nodes so `Ctrl+Z` reverts the entire bulk pin/unpin in one step; set `hasUnsavedChanges.value = true`.
- **User feedback**: Show a brief toast (`showToast`) — e.g. `"Pinned 4 nodes"` / `"Unpinned 4 nodes"` (singular `"1 node"` when count is 1).

Why unpin-when-any-pinned? It supports the most common debugging loop cleanly: press `p` on empty canvas to pin everything → click one node and press `p` to unpin just that node and test it → press `p` on empty canvas to clear all remaining pins in one stroke.

---

## Feature 2 & 3: Bottom-Center Execution History Re-run Bar

### Store State (`frontend/src/stores/workflow.ts`)

Add focused state tracking the currently brought history run:

- `broughtHistoryExecutionId: Ref<string | null>` — set when a completed/failed history run is brought to the canvas via `loadHistoryInputs` / `applyExecutionHistoryEntry`.
- `broughtHistoryNodeResults: Ref<NodeResult[]>` — snapshot of the brought run's `node_results` used to build the ephemeral pin map.
- `dirtyNodeIdsSinceHistoryBring: Ref<Set<string>>` — node IDs whose configuration (`updateNode` / `updateNodeData`) changed after `broughtHistoryExecutionId` was set, excluding pure `pinnedData` updates.
- `broughtHistoryHasFailedNodes: ComputedRef<boolean>` — `true` when any node currently on the canvas has a latest `broughtHistoryNodeResults` entry with `status === "error"`.
- `dismissBroughtHistoryBar(): void` — clears `broughtHistoryExecutionId`, `broughtHistoryNodeResults`, and `dirtyNodeIdsSinceHistoryBring`.

**Lifecycle transitions:**
- **Set**: Inside `loadHistoryInputs(...)` when `historicalExecutionResult` or `historicalNodeResults` is provided from a history entry (both `ExecutionHistoryDialog.bringToCanvas`, `ExecutionHistoryAllDialog.bringToCanvas`, and deep-link `/workflows/:id/:executionId` converge on `loadHistoryInputs`). Only set when `historicalExecutionResult?.execution_history_id` (or explicit `historyId` arg) is present and status is not `"running"` / `"pending"`.
- **Cleared**:
  - When user clicks the dismiss (`×`) button on the bar.
  - When a different workflow is loaded (`loadWorkflow`), a new workflow is created, or `clearCanvas()` is called.
  - When a new execution finishes (or starts, transitioning the canvas to live execution state — once the re-run begins, the bar disappears so the canvas reflects the new run).

### Component (`frontend/src/components/Canvas/HistoryRerunBar.vue`)

Mounted inside `WorkflowCanvas.vue` (hidden when `isRunbookPlaying` is true, when `isDashboardWidget` is true, or when `broughtHistoryExecutionId` is null).

- **Positioning**: `absolute bottom-4 left-1/2 -translate-x-1/2 z-30` inside the canvas container so it sits cleanly between bottom-left `Controls` and bottom-right `MiniMap` (above `DebugPanel`), responsive on narrow screens (`max-w-[calc(100%-2rem)]`).
- **Visual design**:
  - Elevated pill surface (`bg-card/95 backdrop-blur-sm border shadow-lg rounded-full px-2 py-1.5 flex items-center gap-1.5`).
  - Subtle context indicator (`History` icon + `"History run"` label on `sm+`).
  - **Orange `Re-run` button**:
    - Distinct orange styling (`bg-orange-500 hover:bg-orange-600 text-white` in light and dark modes, accessible contrast) with `RotateCcw` / `Play` icon.
    - Clicking calls `handleHistoryRerun()` — validates workflow inputs/targets using the same pre-run path as the editor Run button, then calls `workflowStore.executeWorkflow(body)` with the inputs loaded from history.
  - **`Re-run with Data` button** (adjacent):
    - Secondary/outline styling with `Pin` icon; shows a `ChevronDown` indicator when `broughtHistoryHasFailedNodes` is true.
    - **When `broughtHistoryHasFailedNodes` is `false`**: clicking immediately calls `handleHistoryRerunWithData({ rerunFailedNodes: true })`.
    - **When `broughtHistoryHasFailedNodes` is `true`**: clicking toggles an upward-opening dropdown menu (positioned `bottom-full mb-2`, closes on outside click or `Escape`) with two options:
      1. **Re-run failed nodes** *(Recommended)* — subtitle: `"Pin successful outputs; re-execute failed nodes"` → calls `handleHistoryRerunWithData({ rerunFailedNodes: true })`.
      2. **Don't re-run failed nodes** — subtitle: `"Pin all recorded outputs, including failed nodes"` → calls `handleHistoryRerunWithData({ rerunFailedNodes: false })`. Failed nodes are sent as ephemeral error replay envelopes (`__ephemeral_pin_error__: true`) so they replay with `status: "error"` and their recorded error/output without re-executing their handler (and still trigger any Error Handler flow).
    - If the resulting ephemeral pin map is empty (for instance, every node failed and the user chose **Re-run failed nodes**, or every node was edited), `executeWorkflow` omits `pinnedOutputs` and runs normally.
  - **Dismiss button (`×`)**: icon-only button with `aria-label="Dismiss history re-run bar"`, calls `workflowStore.dismissBroughtHistoryBar()`.
  - Buttons disable while `workflowStore.isExecuting` is true.

### Building the Ephemeral Pin Map (`buildEphemeralPinnedOutputs`)

Pure helper in `frontend/src/lib/historyRerunPins.ts` (unit-tested directly):

```ts
export function buildEphemeralPinnedOutputs(params: {
  nodes: WorkflowNode[];
  historyNodeResults: NodeResult[];
  dirtyNodeIds: ReadonlySet<string>;
  rerunFailedNodes: boolean;
}): Record<string, unknown>
```

Rules:
- Iterate over `nodes` currently on the canvas (excluding `sticky` nodes).
- Skip any `node.id` present in `dirtyNodeIds` (user edited that node after bringing history — let their edit execute).
- Skip any node that already has explicit manual `node.data.pinnedData != null` (manual pins already apply on the backend and take precedence).
- Look up the latest result for `node.id` in `historyNodeResults` (via `getLatestNodeResultForNode`).
- Skip if there is no result, or `result.status === "skipped"`, or `result.output === undefined`.
- If `result.status === "error"`:
  - When `rerunFailedNodes === true`: **skip** (do not pin, so this node and downstream nodes re-execute).
  - When `rerunFailedNodes === false`: **include** `result.output` in the map.
- If `result.status === "success"`: **include** `result.output` in the map.

---

## Backend Architecture: Ephemeral Pinned Outputs

### Request Transport (Preserves Both `legacy` and `generic` Webhook Body Modes)

In `frontend/src/services/api.ts`:
- Extend `WorkflowExecuteOptions` with optional `pinnedOutputs?: Record<string, unknown>`.
- In `buildWorkflowExecuteRequest(body, options)`:
  - When `options?.pinnedOutputs` is provided and non-empty (always paired with `testRun: true`):
    - Send JSON payload `{ inputs: body === undefined ? {} : body, test_run: true, pinned_outputs: options.pinnedOutputs }`.
    - Return an extra header `X-Heym-Execute-Envelope: "1"` so `executeStream` attaches it on the fetch request.
  - Because the envelope header explicitly tells the backend that the outer JSON object wraps `inputs` + `pinned_outputs`, **`generic` raw JSON webhook body mode works identically** without ever leaking `pinned_outputs` into `$input.body`.
  - When `options?.pinnedOutputs` is not set, request format is 100% unchanged.

### Backend Parsing & Authorization (`backend/app/api/workflows.py`)

- Add a `ParsedExecuteRequest` dataclass (`raw_body`, `test_run`, `trigger_source`, `simple_response`, `pinned_outputs`) parsed by `parse_execute_request(request: Request) -> ParsedExecuteRequest`, keeping `parse_execute_body` as a thin backwards-compatible wrapper returning the 4-tuple for existing callers/tests:
  - Read `envelope_header = request.headers.get("x-heym-execute-envelope") == "1"`.
  - When `raw_body` is a JSON dict and (`"inputs" in raw_body` or `envelope_header`):
    - Extract `raw_pinned = raw_body.get("pinned_outputs")`.
    - Accept it only if `isinstance(raw_pinned, dict)` and all keys are strings.
    - Unwrap `raw_body = raw_body.get("inputs", {})`.
- **Security boundary (`_editor_test_run`)**:
  - In `execute_workflow_stream`:
    - `ephemeral_pinned_outputs = parsed.pinned_outputs if test_run else None`
    - Because `test_run` is already downgraded to `False` by `await _editor_test_run(db, workflow, session_user, test_run)` unless the caller is an authenticated session user with workflow access, **external webhook/API callers and execution tokens can never inject `pinned_outputs`**.
  - Pass `ephemeral_pinned_outputs=ephemeral_pinned_outputs` into `execute_workflow_streaming(...)` → `WorkflowExecutor(..., ephemeral_pinned_outputs=ephemeral_pinned_outputs)`.

### Executor Seam (`backend/app/services/workflow_executor.py`)

- `WorkflowExecutor.__init__`: accept `ephemeral_pinned_outputs: dict[str, Any] | None = None` and store `self.ephemeral_pinned_outputs: dict[str, Any] = dict(ephemeral_pinned_outputs) if ephemeral_pinned_outputs else {}`.
- In `WorkflowExecutor._execute_node_logic`:
  - Replace `if self.test_mode and node_data.get("pinnedData") is not None:` with:
    ```python
    pinned_output = node_data.get("pinnedData")
    if (
        pinned_output is None
        and self.ephemeral_pinned_outputs
        and node_id in self.ephemeral_pinned_outputs
    ):
        pinned_output = self.ephemeral_pinned_outputs[node_id]
    if self.test_mode and pinned_output is not None:
        ...
    ```
  - Existing branch-skip handling for pinned `condition` and `switch` nodes automatically applies to ephemeral pins too.
  - Stored `Workflow.nodes` is never modified; Edit History is never touched.

### Stale-Save & Read-Only Handling

- `workflowStore.executeWorkflow(body, targetNodeId, options?)`:
  - Accepts optional `options?: { pinnedOutputs?: Record<string, unknown> }`.
  - Carries `pinnedOutputs` through `pendingStaleSaveRun` so if a stale-save confirmation dialog interrupts the run and the user clicks "Override and Run" or "Reload and Run", `pinnedOutputs` is preserved.
  - On `isReadOnly` workflows, `executeWorkflow` skips `saveWorkflow()` and still sends `pinnedOutputs` in the ephemeral envelope — so viewers can use **Bring to Canvas → Re-run / Re-run with Data** seamlessly.

---

## Edge Cases

| Edge Case | Behavior |
|-----------|----------|
| Encrypted execution history run | Bring to Canvas already requires audited unlock first; once unlocked in the browser session, `broughtHistoryNodeResults` has the decrypted outputs and both **Re-run** and **Re-run with Data** work normally without extra unlock prompts. |
| Workflow with validation errors (e.g. missing required fields or missing sub-workflow target) | **Re-run** and **Re-run with Data** run the same validation checks as the editor Run button and surface the existing validation dialog if invalid. |
| Run-until target (`runUntilNodeId`) set before clicking **Re-run** | Both **Re-run** and **Re-run with Data** run the full workflow (`targetNodeId = undefined`) so the brought run replays end-to-end. |
| Loop nodes in brought history | `getLatestNodeResultForNode` returns the final/latest iteration output for a node. Pinning a `loop` node replays its final loop result cleanly. |
| Mobile viewport | `HistoryRerunBar` is hidden on `isMobile` (where `MobileWorkflowTree` replaces the canvas) or kept desktop-canvas scoped alongside `WorkflowCanvas.vue`. |
| Collaborator spectating | `executeWorkflow` already guards `collabHooks?.isSpectating()`; buttons are disabled while spectating or executing. |

---

## Testing Plan

### Backend (`backend/tests/`)
Add `backend/tests/test_ephemeral_pinned_outputs.py`:
1. `WorkflowExecutor` with `test_mode=True` and `ephemeral_pinned_outputs` returns the ephemeral output without executing the node handler, and preserves `condition`/`switch` branch skipping.
2. Explicit `node_data["pinnedData"]` takes precedence over `ephemeral_pinned_outputs`.
3. `ephemeral_pinned_outputs` is ignored when `test_mode=False`.
4. `parse_execute_body` with `X-Heym-Execute-Envelope: 1` unwraps `inputs` and `pinned_outputs` cleanly for both `legacy` and `generic` raw JSON body payloads (including arrays or arbitrary dicts without `inputs` keys).
5. `/execute/stream` ignores `pinned_outputs` for unauthenticated / non-editor callers (`_editor_test_run == False`), and honors it for authenticated users with workflow access without mutating `Workflow.nodes`.

### Frontend Unit Tests (Vitest)
1. `frontend/src/lib/historyRerunPins.test.ts`:
   - Pins successful nodes, skips `sticky` and `skipped` nodes.
   - `rerunFailedNodes: true` excludes `status === "error"` nodes; `rerunFailedNodes: false` includes them.
   - Excludes `dirtyNodeIds` and nodes that already have manual `pinnedData`.
2. `frontend/src/stores/workflow.test.ts`:
   - `toggleAllPinnedData`: pins all successful nodes when none pinned; unpins all when any pinned (including mixed state); returns `changed: false` when nothing pinnable or pinned; batches into one `saveToHistory()` undo step; no-op when `isReadOnly`.
   - `toggleSelectedNodesPinnedData`: toggles only selected nodes.
   - `loadHistoryInputs` sets `broughtHistoryExecutionId` / `broughtHistoryNodeResults`; `updateNode` marks node dirty; `dismissBroughtHistoryBar` / `clearCanvas` clears bar state.
3. `frontend/src/services/api.test.ts` (or `buildWorkflowExecuteRequest` spec):
   - Sends `X-Heym-Execute-Envelope: 1` + `{ inputs, test_run: true, pinned_outputs }` in both `legacy` and `generic` body modes when `pinnedOutputs` is provided; unchanged when omitted.

### Frontend E2E Tests (Playwright)
Add a focused spec under `frontend/e2e/` covering:
1. Running a multi-node workflow, clicking empty canvas, pressing `p` to pin all nodes (badges appear), pressing `p` again to unpin all nodes.
2. Opening Execution History → **Bring to Canvas** → bottom-center bar appears with orange **Re-run** and **Re-run with Data** → clicking **Re-run** re-executes with history inputs.
3. Bringing a failed run from Execution History → clicking **Re-run with Data** opens the error-node dropdown → choosing **Re-run failed nodes** replays successful nodes from ephemeral pins without leaving `pinnedData` persisted on the workflow.

---

## Documentation & Release Tour

- Update `frontend/src/docs/content/reference/canvas-features.md` (Data Pin section: document `p` shortcut for single node, multi-selection, and empty-canvas bulk pin/unpin).
- Update `frontend/src/docs/content/reference/execution-history.md` (Bring to Canvas section: document the bottom-center **Re-run** and **Re-run with Data** bar and the failed-node dropdown).
- Add a release tour section in `frontend/src/features/release-tour/releaseRegistry.ts` + matching animated mock visual in `frontend/src/features/release-tour/components/visuals/` registered in `tourVisuals.ts` (keeping `releaseTourMapper.test.ts` passing).
