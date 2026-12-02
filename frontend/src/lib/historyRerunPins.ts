import type { NodeResult, WorkflowNode } from "@/types/workflow";
import { getLatestNodeResultForNode } from "@/lib/executionLog";

export interface BuildEphemeralPinnedOutputsParams {
  nodes: WorkflowNode[];
  historyNodeResults: NodeResult[];
  dirtyNodeIds: ReadonlySet<string>;
  rerunFailedNodes: boolean;
}

/** Whether any node currently on the canvas failed in the brought history run. */
export function hasFailedHistoryNodes(
  nodes: WorkflowNode[],
  historyNodeResults: NodeResult[],
): boolean {
  for (const node of nodes) {
    if (node.type === "sticky") continue;
    const result = getLatestNodeResultForNode(historyNodeResults, node.id);
    if (result?.status === "error") {
      return true;
    }
  }
  return false;
}

/**
 * Build the per-run ephemeral pinned output map for "Re-run with Data".
 *
 * Excludes sticky nodes, nodes edited after bringing the history run, nodes with
 * explicit manual `pinnedData` (which already take precedence on the backend),
 * and skipped nodes. Failed nodes are excluded when `rerunFailedNodes` is true.
 */
export function buildEphemeralPinnedOutputs(
  params: BuildEphemeralPinnedOutputsParams,
): Record<string, unknown> {
  const { nodes, historyNodeResults, dirtyNodeIds, rerunFailedNodes } = params;
  const pinned: Record<string, unknown> = {};

  for (const node of nodes) {
    if (node.type === "sticky") continue;
    if (dirtyNodeIds.has(node.id)) continue;
    if (node.data.pinnedData != null) continue;

    const result = getLatestNodeResultForNode(historyNodeResults, node.id);
    if (!result || result.status === "skipped" || result.output === undefined) {
      continue;
    }
    if (result.status === "error") {
      if (rerunFailedNodes) {
        continue;
      }
      const fallbackError =
        typeof result.output?.error === "string" && result.output.error
          ? result.output.error
          : "Node failed";
      pinned[node.id] = {
        __ephemeral_pin_error__: true,
        error: result.error || fallbackError,
        output: result.output,
      };
      continue;
    }
    if (result.status !== "success") {
      continue;
    }

    pinned[node.id] = result.output;
  }

  return pinned;
}
