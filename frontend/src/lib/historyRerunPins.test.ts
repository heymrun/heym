import { describe, expect, it } from "vitest";
import type { NodeResult, WorkflowNode } from "@/types/workflow";
import {
  buildEphemeralPinnedOutputs,
  hasFailedHistoryNodes,
} from "@/lib/historyRerunPins";

function makeNode(
  id: string,
  type: WorkflowNode["type"] = "set",
  pinnedData?: Record<string, unknown> | null,
): WorkflowNode {
  return {
    id,
    type,
    position: { x: 0, y: 0 },
    data: {
      label: id,
      ...(pinnedData !== undefined ? { pinnedData } : {}),
    },
  };
}

function makeResult(
  nodeId: string,
  status: NodeResult["status"],
  output: Record<string, unknown>,
): NodeResult {
  return {
    node_id: nodeId,
    node_label: nodeId,
    node_type: "set",
    status,
    output,
    execution_time_ms: 10,
    error: status === "error" ? "boom" : null,
  };
}

describe("historyRerunPins", () => {
  it("detects failed nodes that are still present on the canvas", () => {
    const nodes = [makeNode("n1"), makeNode("n2"), makeNode("s1", "sticky")];
    const results = [
      makeResult("n1", "success", { ok: true }),
      makeResult("n2", "error", { error: "boom" }),
    ];

    expect(hasFailedHistoryNodes(nodes, results)).toBe(true);
    expect(hasFailedHistoryNodes([makeNode("n1")], results)).toBe(false);
  });

  it("pins successful nodes and skips failed nodes when rerunFailedNodes is true", () => {
    const nodes = [
      makeNode("n1"),
      makeNode("n2"),
      makeNode("n3"),
      makeNode("s1", "sticky"),
    ];
    const results = [
      makeResult("n1", "success", { a: 1 }),
      makeResult("n2", "error", { error: "failed" }),
      makeResult("n3", "skipped", {}),
      makeResult("s1", "success", { note: true }),
    ];

    const pinned = buildEphemeralPinnedOutputs({
      nodes,
      historyNodeResults: results,
      dirtyNodeIds: new Set(),
      rerunFailedNodes: true,
    });

    expect(pinned).toEqual({
      n1: { a: 1 },
    });
  });

  it("includes failed node outputs as error replay envelopes when rerunFailedNodes is false", () => {
    const nodes = [makeNode("n1"), makeNode("n2")];
    const results = [
      makeResult("n1", "success", { a: 1 }),
      makeResult("n2", "error", { httpStatusCode: 500 }),
    ];

    const pinned = buildEphemeralPinnedOutputs({
      nodes,
      historyNodeResults: results,
      dirtyNodeIds: new Set(),
      rerunFailedNodes: false,
    });

    expect(pinned).toEqual({
      n1: { a: 1 },
      n2: {
        __ephemeral_pin_error__: true,
        error: "boom",
        output: { httpStatusCode: 500 },
      },
    });
  });

  it("excludes dirty nodes and nodes with explicit manual pinnedData", () => {
    const nodes = [
      makeNode("n1"),
      makeNode("n2"),
      makeNode("n3", "set", { manual: true }),
    ];
    const results = [
      makeResult("n1", "success", { a: 1 }),
      makeResult("n2", "success", { b: 2 }),
      makeResult("n3", "success", { c: 3 }),
    ];

    const pinned = buildEphemeralPinnedOutputs({
      nodes,
      historyNodeResults: results,
      dirtyNodeIds: new Set(["n2"]),
      rerunFailedNodes: true,
    });

    expect(pinned).toEqual({
      n1: { a: 1 },
    });
  });

  it("uses the latest result when a node ran multiple times in a loop", () => {
    const nodes = [makeNode("n1")];
    const results = [
      makeResult("n1", "success", { iteration: 1 }),
      makeResult("n1", "success", { iteration: 2 }),
    ];

    const pinned = buildEphemeralPinnedOutputs({
      nodes,
      historyNodeResults: results,
      dirtyNodeIds: new Set(),
      rerunFailedNodes: true,
    });

    expect(pinned).toEqual({
      n1: { iteration: 2 },
    });
  });
});
