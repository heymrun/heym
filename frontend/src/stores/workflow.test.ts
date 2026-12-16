import { beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";

import type { ExecutionResult, ServerExecutionHistory, Workflow } from "@/types/workflow";

vi.mock("@/services/api", () => ({
  EncryptedRunLockedError: class EncryptedRunLockedError extends Error {},
  lastWrittenWorkflowRevision: vi.fn(() => null),
  workflowApi: {
    get: vi.fn(),
    update: vi.fn(),
    executeStream: vi.fn(),
    getWorkflowHistoryEntry: vi.fn(),
    streamActiveExecution: vi.fn(),
    clearHistory: vi.fn(),
  },
}));

import { StreamHttpError } from "@/lib/streamErrors";
import { workflowApi } from "@/services/api";
import { useWorkflowStore } from "@/stores/workflow";

function makeWorkflow(id: string): Workflow {
  return {
    id,
    name: `Workflow ${id}`,
    description: null,
    nodes: [
      {
        id: `${id}-node`,
        type: "textInput",
        position: { x: 0, y: 0 },
        data: { label: `${id} node` },
      },
    ],
    edges: [],
    auth_type: "jwt",
    auth_header_key: null,
    auth_header_value: null,
    auth_header_value_set: false,
    webhook_body_mode: "legacy",
    allow_anonymous: false,
    owner_id: "owner-id",
    cache_ttl_seconds: null,
    rate_limit_requests: null,
    rate_limit_window_seconds: null,
    sse_enabled: false,
    sse_node_config: {},
    auto_recover_runs: false,
    error_workflow_id: null,
    minutes_saved_per_run: null,
    workflow_timeout_seconds: null,
    created_at: "2026-08-11T00:00:00.000Z",
    updated_at: "2026-08-11T00:00:00.000Z",
  };
}

describe("workflow execution state", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    vi.clearAllMocks();
  });

  it("does not apply an old workflow's completed stream to a newly opened workflow", async () => {
    const workflowA = makeWorkflow("workflow-a");
    const workflowB = makeWorkflow("workflow-b");
    const getWorkflow = vi.mocked(workflowApi.get);
    const executeStream = vi.mocked(workflowApi.executeStream);
    const stream = {
      started: null as ((data: { execution_id: string }) => void) | null,
      complete: null as ((result: ExecutionResult) => void) | null,
      signal: undefined as AbortSignal | undefined,
    };

    getWorkflow.mockImplementation(async (id: string): Promise<Workflow> => {
      return id === workflowA.id ? workflowA : workflowB;
    });
    executeStream.mockImplementation(
      (
        _id,
        _body,
        onExecutionStarted,
        _onNodeStart,
        _onNodeComplete,
        onComplete,
        _onError,
        _testRun,
        signal,
      ): void => {
        stream.started = onExecutionStarted;
        stream.complete = onComplete;
        stream.signal = signal;
      },
    );

    const store = useWorkflowStore();
    await store.loadWorkflow(workflowA.id);

    const execution = store.executeWorkflow({});
    await vi.waitFor(() => expect(executeStream).toHaveBeenCalledOnce());

    stream.started?.({ execution_id: "execution-a" });
    store.clearWorkflow();
    await store.loadWorkflow(workflowB.id);
    expect(stream.signal?.aborted).toBe(true);

    stream.complete?.({
      workflow_id: workflowA.id,
      status: "success",
      outputs: { leaked: true },
      execution_time_ms: 42,
      node_results: [
        {
          node_id: `${workflowA.id}-node`,
          node_label: "A node",
          node_type: "textInput",
          status: "success",
          output: { leaked: true },
          execution_time_ms: 42,
          error: null,
        },
      ],
      highlight: { records: [] },
    });
    await execution;

    expect(store.currentWorkflow?.id).toBe(workflowB.id);
    expect(store.executionResult).toBeNull();
    expect(store.nodeResults).toEqual([]);
    expect(store.nodes[0]?.data.status).toBeUndefined();
    expect(store.isExecuting).toBe(false);
  });

  it("does not resume a canvas execution after leaving and reopening the same workflow", async () => {
    const workflow = makeWorkflow("workflow-a");
    const getWorkflow = vi.mocked(workflowApi.get);
    const executeStream = vi.mocked(workflowApi.executeStream);
    const stream = {
      started: null as ((data: { execution_id: string }) => void) | null,
      complete: null as ((result: ExecutionResult) => void) | null,
      signal: undefined as AbortSignal | undefined,
    };

    getWorkflow.mockResolvedValue(workflow);
    executeStream.mockImplementation(
      (
        _id,
        _body,
        onExecutionStarted,
        _onNodeStart,
        _onNodeComplete,
        onComplete,
        _onError,
        _testRun,
        signal,
      ): void => {
        stream.started = onExecutionStarted;
        stream.complete = onComplete;
        stream.signal = signal;
      },
    );

    const store = useWorkflowStore();
    await store.loadWorkflow(workflow.id);

    const execution = store.executeWorkflow({});
    await vi.waitFor(() => expect(executeStream).toHaveBeenCalledOnce());
    stream.started?.({ execution_id: "execution-a" });

    store.clearWorkflow();
    await store.loadWorkflow(workflow.id);
    expect(stream.signal?.aborted).toBe(true);

    stream.complete?.({
      workflow_id: workflow.id,
      status: "success",
      outputs: { shouldNotAppear: true },
      execution_time_ms: 42,
      node_results: [],
      highlight: { records: [] },
    });
    await execution;

    expect(store.currentWorkflow?.id).toBe(workflow.id);
    expect(store.executionResult).toBeNull();
    expect(store.nodeResults).toEqual([]);
    expect(store.nodes[0]?.data.status).toBeUndefined();
    expect(store.isExecuting).toBe(false);
  });

  it("uses the streamed start timestamp for a running canvas node", async () => {
    const workflow = makeWorkflow("workflow-a");
    const getWorkflow = vi.mocked(workflowApi.get);
    const executeStream = vi.mocked(workflowApi.executeStream);
    const stream = {
      started: null as ((data: { execution_id: string; server_now_ms?: number }) => void) | null,
      nodeStart: null as ((data: { node_id: string; started_at_ms: number }) => void) | null,
      complete: null as ((result: ExecutionResult) => void) | null,
    };

    getWorkflow.mockResolvedValue(workflow);
    executeStream.mockImplementation(
      (
        _id,
        _body,
        onExecutionStarted,
        onNodeStart,
        _onNodeComplete,
        onComplete,
      ): void => {
        stream.started = onExecutionStarted as unknown as typeof stream.started;
        stream.nodeStart = onNodeStart as unknown as typeof stream.nodeStart;
        stream.complete = onComplete;
      },
    );

    const store = useWorkflowStore();
    await store.loadWorkflow(workflow.id);

    const execution = store.executeWorkflow({});
    await vi.waitFor(() => expect(executeStream).toHaveBeenCalledOnce());
    vi.spyOn(Date, "now").mockReturnValue(3_601_000);
    stream.started?.({
      execution_id: "execution-a",
      server_now_ms: 1_000,
    });
    expect(store.serverClockOffsetMs).toBe(-3_600_000);
    stream.nodeStart?.({
      node_id: `${workflow.id}-node`,
      started_at_ms: 1_000,
    });

    expect(store.nodeResults).toMatchObject([
      {
        node_id: `${workflow.id}-node`,
        status: "running",
        metadata: {
          started_at_ms: 1_000,
          ended_at_ms: 1_000,
        },
      },
    ]);

    stream.complete?.({
      workflow_id: workflow.id,
      status: "success",
      outputs: {},
      execution_time_ms: 0,
      node_results: [],
      highlight: { records: [] },
    });
    await execution;
  });

  it("applies the completion of a live execution opened in another tab", async () => {
    const workflow = makeWorkflow("workflow-a");
    const getWorkflow = vi.mocked(workflowApi.get);
    const getWorkflowHistoryEntry = vi.mocked(workflowApi.getWorkflowHistoryEntry);
    const streamActiveExecution = vi.mocked(workflowApi.streamActiveExecution);
    const stream = {
      started: null as ((data: { execution_id: string; inputs: Record<string, unknown> }) => void) | null,
      nodeStart: null as ((data: { node_id: string; started_at_ms: number }) => void) | null,
      complete: null as ((result: ExecutionResult) => void) | null,
    };

    getWorkflow.mockResolvedValue(workflow);
    getWorkflowHistoryEntry.mockResolvedValue({
      id: "execution-a",
      workflow_id: workflow.id,
      inputs: {},
      outputs: { completed: true },
      node_results: [],
      status: "success",
      execution_time_ms: 42,
      started_at: "2026-08-11T00:00:00.000Z",
      highlight: { records: [] },
    } satisfies ServerExecutionHistory);
    streamActiveExecution.mockImplementation(
      (
        _workflowId,
        _executionId,
        onExecutionStarted,
        onNodeStart,
        _onNodeComplete,
        onComplete,
      ): void => {
        stream.started = onExecutionStarted;
        stream.nodeStart = onNodeStart as unknown as typeof stream.nodeStart;
        stream.complete = onComplete;
      },
    );

    const store = useWorkflowStore();
    await store.loadWorkflow(workflow.id);

    const observation = store.observeExecution("execution-a");
    await vi.waitFor(() => expect(streamActiveExecution).toHaveBeenCalledOnce());
    stream.started?.({ execution_id: "execution-a", inputs: {} });
    stream.nodeStart?.({
      node_id: `${workflow.id}-node`,
      started_at_ms: 1_000,
    });
    expect(store.nodeResults[0]?.metadata).toMatchObject({
      started_at_ms: 1_000,
      ended_at_ms: 1_000,
    });
    await stream.complete?.({
      workflow_id: workflow.id,
      status: "success",
      outputs: { completed: true },
      execution_time_ms: 42,
      node_results: [],
      execution_history_id: "execution-a",
      highlight: { records: [] },
    });
    await observation;

    expect(store.executionResult?.outputs).toEqual({ completed: true });
    expect(store.executionResult?.highlight).toEqual({ records: [] });
    expect(store.isExecuting).toBe(false);
  });

  it("clears local execution history on successful deletion", async () => {
    const workflow = makeWorkflow("workflow-a");
    const getWorkflow = vi.mocked(workflowApi.get);
    const clearHistory = vi.mocked(workflowApi.clearHistory);
    getWorkflow.mockResolvedValue(workflow);
    clearHistory.mockResolvedValue(undefined);

    const store = useWorkflowStore();
    await store.loadWorkflow(workflow.id);

    // Seed some history
    store.executionHistoryList = [
      { id: "run-1", workflow_id: workflow.id, workflow_name: "A", status: "success", started_at: "2026-08-11T00:00:00Z", execution_time_ms: 10, run_type: "workflow", trigger_source: null }
    ];
    store.executionHistoryTotal = 1;
    store.executionHistoryDetails.set("run-1", { id: "run-1", started_at: "", inputs: {}, status: "success", recovered: false, result: { workflow_id: workflow.id, status: "success", outputs: {}, execution_time_ms: 10, node_results: [], execution_history_id: "run-1", highlight: null } });

    await store.clearExecutionHistory();

    expect(clearHistory).toHaveBeenCalledWith(workflow.id);
    expect(store.executionHistoryList).toEqual([]);
    expect(store.executionHistoryTotal).toBe(0);
    expect(store.executionHistoryDetails.size).toBe(0);
  });

  it("preserves local execution history on forbidden error from clearHistory", async () => {
    const workflow = makeWorkflow("workflow-a");
    const getWorkflow = vi.mocked(workflowApi.get);
    const clearHistory = vi.mocked(workflowApi.clearHistory);
    getWorkflow.mockResolvedValue(workflow);
    const error403 = Object.assign(new Error("Forbidden"), {
      isAxiosError: true,
      response: { status: 403 }
    });
    clearHistory.mockRejectedValue(error403);

    const store = useWorkflowStore();
    await store.loadWorkflow(workflow.id);

    // Seed some history
    store.executionHistoryList = [
      { id: "run-1", workflow_id: workflow.id, workflow_name: "A", status: "success", started_at: "2026-08-11T00:00:00Z", execution_time_ms: 10, run_type: "workflow", trigger_source: null }
    ];
    store.executionHistoryTotal = 1;
    store.executionHistoryDetails.set("run-1", { id: "run-1", started_at: "", inputs: {}, status: "success", recovered: false, result: { workflow_id: workflow.id, status: "success", outputs: {}, execution_time_ms: 10, node_results: [], execution_history_id: "run-1", highlight: null } });

    await expect(store.clearExecutionHistory()).rejects.toThrow("Forbidden");

    expect(clearHistory).toHaveBeenCalledWith(workflow.id);
    expect(store.executionHistoryTotal).toBe(1);
    expect(store.executionHistoryList.length).toBe(1);
    expect(store.executionHistoryDetails.size).toBe(1);
  });
});

describe("read-only workflow access", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    vi.clearAllMocks();
  });

  it("is not read-only for the owner or a write share", async () => {
    const store = useWorkflowStore();

    vi.mocked(workflowApi.get).mockResolvedValue(makeWorkflow("owned"));
    await store.loadWorkflow("owned");
    expect(store.isReadOnly).toBe(false);

    vi.mocked(workflowApi.get).mockResolvedValue({ ...makeWorkflow("shared"), permission: "write" });
    await store.loadWorkflow("shared");
    expect(store.isReadOnly).toBe(false);
  });

  it("is read-only for a read share", async () => {
    vi.mocked(workflowApi.get).mockResolvedValue({ ...makeWorkflow("shared"), permission: "read" });
    const store = useWorkflowStore();
    await store.loadWorkflow("shared");

    expect(store.isReadOnly).toBe(true);
  });

  it("never sends a save for a read share", async () => {
    vi.mocked(workflowApi.get).mockResolvedValue({ ...makeWorkflow("shared"), permission: "read" });
    const store = useWorkflowStore();
    await store.loadWorkflow("shared");
    store.hasUnsavedChanges = true;

    const saved = await store.saveWorkflow();

    expect(saved).toBe(false);
    expect(workflowApi.update).not.toHaveBeenCalled();
  });
});


describe("canvas run targets", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    vi.clearAllMocks();
  });

  function scopedWorkflow(): Workflow {
    const workflow = makeWorkflow("partial");
    workflow.nodes = [
      { id: "input", type: "textInput", position: { x: 0, y: 0 }, data: { label: "input", inputFields: [{ key: "text" }, { key: "extra" }] } },
      { id: "target", type: "set", position: { x: 200, y: 0 }, data: { label: "target", mappings: [{ key: "text", value: "$input.text" }] } },
      { id: "later", type: "llm", position: { x: 400, y: 0 }, data: { label: "later" } },
      { id: "other", type: "textInput", position: { x: 0, y: 200 }, data: { label: "other", inputFields: [{ key: "unrelated" }] } },
      { id: "note", type: "sticky", position: { x: 0, y: 400 }, data: { label: "note" } },
    ];
    workflow.edges = [{ id: "a", source: "input", target: "target" }, { id: "b", source: "target", target: "later" }];
    return workflow;
  }

  it("requests only upstream inputs and validates only the run scope", async () => {
    vi.mocked(workflowApi.get).mockResolvedValue(scopedWorkflow());
    const store = useWorkflowStore();
    await store.loadWorkflow("partial");
    expect(store.prepareNodeRun("target")).toBe(false);
    expect(store.runInputFocusRequest).toBe(1);
    expect(store.propertiesPanelTab).toBe("config");
    expect(store.runInputFields.map((field) => field.key)).toEqual(["text", "extra"]);
    expect(store.validateWorkflow("target").isValid).toBe(true);
    expect(store.validateWorkflow().isValid).toBe(false);
    store.runInputValues.text = "hello";
    expect(store.buildExecutionRequestBody("target")).toEqual({ text: "hello", extra: "" });
    expect(store.prepareNodeRun("note")).toBe(false);
    expect(store.runUntilNodeId).toBe("target");
  });

  it("runs without opening inputs when the only upstream input is pinned", async () => {
    const workflow = scopedWorkflow();
    workflow.nodes[0].data.pinnedData = { text: "cached" };
    vi.mocked(workflowApi.get).mockResolvedValue(workflow);
    const store = useWorkflowStore();
    await store.loadWorkflow("partial");
    expect(store.prepareNodeRun("target")).toBe(true);
    expect(store.runInputFocusRequest).toBe(0);
    expect(store.runInputFields).toEqual([]);
  });

  it("preserves the target through a stale-save reload", async () => {
    const workflow = scopedWorkflow();
    vi.mocked(workflowApi.get).mockResolvedValue(workflow);
    const store = useWorkflowStore();
    await store.loadWorkflow("partial");
    vi.mocked(workflowApi.get).mockResolvedValue({ ...workflow, updated_at: "2026-10-06T12:00:00Z" });
    await store.executeWorkflow({ text: "hello" }, "target");
    expect(store.staleSaveDialogOpen).toBe(true);
    expect(workflowApi.executeStream).not.toHaveBeenCalled();
    vi.mocked(workflowApi.executeStream).mockImplementation((_id, _body, _start, _nodeStart, _nodeComplete, complete) => {
      complete({ workflow_id: "partial", status: "success", outputs: {}, node_results: [], execution_time_ms: 1 });
    });
    await store.reloadStaleWorkflowAndRun();
    const call = vi.mocked(workflowApi.executeStream).mock.calls[0];
    expect(call.at(-1)).toMatchObject({ runUntilNodeId: "target" });
    expect(store.nodes.find((node) => node.id === "later")?.data.status).toBeUndefined();
  });
});

describe("bulk pin toggle and brought history re-run state", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    vi.clearAllMocks();
  });

  function multiNodeWorkflow(permission?: "read" | "write"): Workflow {
    const workflow = makeWorkflow("bulk-pin");
    workflow.permission = permission;
    workflow.nodes = [
      { id: "n1", type: "set", position: { x: 0, y: 0 }, data: { label: "step1" } },
      { id: "n2", type: "set", position: { x: 200, y: 0 }, data: { label: "step2" } },
      { id: "n3", type: "output", position: { x: 400, y: 0 }, data: { label: "out" } },
      { id: "s1", type: "sticky", position: { x: 0, y: 200 }, data: { label: "note" } },
    ];
    workflow.edges = [
      { id: "e1", source: "n1", target: "n2" },
      { id: "e2", source: "n2", target: "n3" },
    ];
    return workflow;
  }

  it("pins all successful nodes and unpins all in one undo step when any node is pinned", async () => {
    vi.mocked(workflowApi.get).mockResolvedValue(multiNodeWorkflow());
    const store = useWorkflowStore();
    await store.loadWorkflow("bulk-pin");

    // Nothing pinnable yet -> noop
    expect(store.toggleAllPinnedData()).toEqual({ changed: false, action: "noop", count: 0 });

    store.nodeResults = [
      { node_id: "n1", node_label: "step1", node_type: "set", status: "success", output: { a: 1 }, execution_time_ms: 5, error: null },
      { node_id: "n2", node_label: "step2", node_type: "set", status: "error", output: { error: "fail" }, execution_time_ms: 5, error: "fail" },
      { node_id: "n3", node_label: "out", node_type: "output", status: "success", output: { result: "ok" }, execution_time_ms: 5, error: null },
    ];

    const pinned = store.toggleAllPinnedData();
    expect(pinned).toEqual({ changed: true, action: "pinned", count: 2 });
    expect(store.nodes.find((n) => n.id === "n1")?.data.pinnedData).toEqual({ a: 1 });
    expect(store.nodes.find((n) => n.id === "n2")?.data.pinnedData).toBeUndefined();
    expect(store.nodes.find((n) => n.id === "n3")?.data.pinnedData).toEqual({ result: "ok" });

    // Unpin one node (mixed state) -> next bulk toggle clears remaining pins
    store.togglePinnedData("n3");
    expect(store.nodes.find((n) => n.id === "n3")?.data.pinnedData).toBeNull();

    const unpinned = store.toggleAllPinnedData();
    expect(unpinned).toEqual({ changed: true, action: "unpinned", count: 1 });
    expect(store.nodes.find((n) => n.id === "n1")?.data.pinnedData).toBeNull();

    // Single undo restores the pre-unpin state
    store.undo();
    expect(store.nodes.find((n) => n.id === "n1")?.data.pinnedData).toEqual({ a: 1 });
  });

  it("toggles only selected nodes and blocks bulk pin on read-only workflows", async () => {
    vi.mocked(workflowApi.get).mockResolvedValue(multiNodeWorkflow());
    const store = useWorkflowStore();
    await store.loadWorkflow("bulk-pin");
    store.nodeResults = [
      { node_id: "n1", node_label: "step1", node_type: "set", status: "success", output: { a: 1 }, execution_time_ms: 5, error: null },
      { node_id: "n3", node_label: "out", node_type: "output", status: "success", output: { result: "ok" }, execution_time_ms: 5, error: null },
    ];
    store.selectNodes(["n1"]);
    const res = store.toggleSelectedNodesPinnedData();
    expect(res).toEqual({ changed: true, action: "pinned", count: 1 });
    expect(store.nodes.find((n) => n.id === "n1")?.data.pinnedData).toEqual({ a: 1 });
    expect(store.nodes.find((n) => n.id === "n3")?.data.pinnedData).toBeUndefined();

    // Read-only guard
    vi.mocked(workflowApi.get).mockResolvedValue(multiNodeWorkflow("read"));
    await store.loadWorkflow("bulk-pin");
    store.nodeResults = [
      { node_id: "n1", node_label: "step1", node_type: "set", status: "success", output: { a: 1 }, execution_time_ms: 5, error: null },
    ];
    expect(store.toggleAllPinnedData()).toEqual({ changed: false, action: "noop", count: 0 });
    expect(store.canTogglePin("n1")).toBe(false);
  });

  it("tracks brought history state, failed nodes, dirty edits, and passes ephemeral pinnedOutputs", async () => {
    const workflow = multiNodeWorkflow();
    vi.mocked(workflowApi.get).mockResolvedValue(workflow);
    const store = useWorkflowStore();
    await store.loadWorkflow("bulk-pin");

    const historyResults = [
      { node_id: "n1", node_label: "step1", node_type: "set", status: "success" as const, output: { a: 1 }, execution_time_ms: 5, error: null },
      { node_id: "n2", node_label: "step2", node_type: "set", status: "error" as const, output: { error: "boom" }, execution_time_ms: 5, error: "boom" },
    ];
    store.loadHistoryInputs({ body: { text: "hello" } }, historyResults, {
      workflow_id: "bulk-pin",
      status: "error",
      outputs: {},
      execution_time_ms: 10,
      node_results: historyResults,
      execution_history_id: "hist-1",
    });

    expect(store.broughtHistoryExecutionId).toBe("hist-1");
    expect(store.broughtHistoryHasFailedNodes).toBe(true);
    expect(store.dirtyNodeIdsSinceHistoryBring.size).toBe(0);

    // Pure pin update does not mark dirty; config edit does
    store.updateNode("n1", { pinnedData: { a: 1 } });
    expect(store.dirtyNodeIdsSinceHistoryBring.has("n1")).toBe(false);
    store.updateNode("n2", { label: "step2-edited" });
    expect(store.dirtyNodeIdsSinceHistoryBring.has("n2")).toBe(true);

    // Executing forwards ephemeral pinnedOutputs and clears broughtHistory bar
    vi.mocked(workflowApi.update).mockResolvedValue({ ...workflow, updated_at: "2026-10-06T12:00:00Z" });
    vi.mocked(workflowApi.executeStream).mockImplementation((_id, _body, _start, _nodeStart, _nodeComplete, complete) => {
      complete({ workflow_id: "bulk-pin", status: "success", outputs: {}, node_results: [], execution_time_ms: 1 });
    });

    await store.executeWorkflow({ text: "hello" }, undefined, {
      pinnedOutputs: { n1: { a: 1 } },
      triggerSource: "RERUN",
    });
    expect(store.broughtHistoryExecutionId).toBeNull();
    const call = vi.mocked(workflowApi.executeStream).mock.calls[0];
    expect(call.at(-1)).toMatchObject({
      pinnedOutputs: { n1: { a: 1 } },
      triggerSource: "RERUN",
    });
  });

  it("stops observing immediately on terminal 422/404 stream errors without getting stuck executing", async () => {
    const workflow = makeWorkflow("workflow-terminal");
    vi.mocked(workflowApi.get).mockResolvedValue(workflow);
    const getWorkflowHistoryEntry = vi.mocked(workflowApi.getWorkflowHistoryEntry);
    const streamActiveExecution = vi.mocked(workflowApi.streamActiveExecution);

    streamActiveExecution.mockImplementation(
      (
        _workflowId,
        _executionId,
        _onStarted,
        _onNodeStart,
        _onNodeComplete,
        _onComplete,
        onError,
      ): void => {
        onError(new StreamHttpError(422, "Unprocessable Entity"));
      },
    );

    const store = useWorkflowStore();
    await store.loadWorkflow(workflow.id);

    await store.observeExecution("33e594d3-b049-479a-bf49-3e3de176ababasda");

    expect(streamActiveExecution).toHaveBeenCalledTimes(1);
    expect(getWorkflowHistoryEntry).not.toHaveBeenCalled();
    expect(store.isExecuting).toBe(false);
    expect(store.isObservingExecution).toBe(false);
    expect(store.currentExecutionId).toBeNull();
    expect(store.nodes[0]?.data.status).toBeUndefined();
  });

  it("omits description in updateMetadata when unchanged and preserves the server value", async () => {
    const workflow = { ...makeWorkflow("workflow-meta"), description: "Original" };
    vi.mocked(workflowApi.get).mockResolvedValue(workflow);
    vi.mocked(workflowApi.update).mockResolvedValue({
      ...workflow,
      name: "Renamed",
      description: "Teammate update",
    });

    const store = useWorkflowStore();
    await store.loadWorkflow(workflow.id);
    await store.updateMetadata("Renamed", "Original");

    expect(workflowApi.update).toHaveBeenCalledWith(
      workflow.id,
      { name: "Renamed" },
      undefined,
    );
    expect(store.currentWorkflow?.name).toBe("Renamed");
    expect(store.currentWorkflow?.description).toBe("Teammate update");
  });

  it("sends description: null in updateMetadata when clearing a description", async () => {
    const workflow = { ...makeWorkflow("workflow-meta-clear"), description: "Original" };
    vi.mocked(workflowApi.get).mockResolvedValue(workflow);
    vi.mocked(workflowApi.update).mockResolvedValue({
      ...workflow,
      description: null,
    });

    const store = useWorkflowStore();
    await store.loadWorkflow(workflow.id);
    await store.updateMetadata(workflow.name, null);

    expect(workflowApi.update).toHaveBeenCalledWith(
      workflow.id,
      { name: workflow.name, description: null },
      undefined,
    );
    expect(store.currentWorkflow?.description).toBeNull();
  });
});
