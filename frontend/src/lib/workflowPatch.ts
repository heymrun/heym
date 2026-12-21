/**
 * Change blocks: partial edits of a workflow graph, for the canvas assistant's replies.
 *
 * Follows the same rules as the backend's `workflow_patch.py`, which Chat, Spaces and MCP use.
 * Both run the cases in `backend/tests/fixtures/workflow_patch_cases.json`: change the two
 * together. Changes apply in order and all or nothing.
 */
import { jsonrepair } from "jsonrepair";

import type { WorkflowEdge, WorkflowNode } from "@/types/workflow";

/** Fence tag of a block holding change blocks; a reply may carry several. */
export const WORKFLOW_PATCH_FENCE = "```heym-patch";
const NEW_NODE_GAP = 300;
const MAX_LISTED_LABELS = 60;

type JsonObject = Record<string, unknown>;

export interface WorkflowChange extends JsonObject {
  op?: unknown;
}

export interface WorkflowGraph {
  name: string;
  description: string;
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
}

export interface WorkflowPatchResult extends WorkflowGraph {
  /** Added and edited nodes; the others are the ones passed in. */
  changedNodeIds: Set<string>;
  /** Nodes or edges came or went, so the layout may need another look. */
  structureChanged: boolean;
  summary: string[];
}

/** A change that does not fit the workflow; nothing was applied. */
export class WorkflowPatchError extends Error {}

function isObject(value: unknown): value is JsonObject {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function clone<T>(value: T): T {
  return value === undefined ? value : (JSON.parse(JSON.stringify(value)) as T);
}

function own(target: JsonObject, key: string): boolean {
  return Object.prototype.hasOwnProperty.call(target, key);
}

function labelOf(node: WorkflowNode): string {
  const label: unknown = (node.data as unknown as JsonObject | undefined)?.label;
  return label ? String(label) : "";
}

function named(node: WorkflowNode): string {
  return labelOf(node) || node.id;
}

function findNode(result: WorkflowPatchResult, ref: unknown): WorkflowNode {
  const wanted = typeof ref === "string" || typeof ref === "number" ? String(ref).trim() : "";
  if (!wanted) throw new WorkflowPatchError("name the node with `id`.");
  const byId = result.nodes.find((node) => node.id === wanted);
  if (byId) return byId;
  const labelled = result.nodes.filter((node) => labelOf(node) === wanted);
  if (labelled.length === 1) return labelled[0];
  if (labelled.length > 1) {
    throw new WorkflowPatchError(
      `several nodes are labelled '${wanted}'. Use an id: ${labelled.map((node) => node.id).join(", ")}.`,
    );
  }
  const known = result.nodes.slice(0, MAX_LISTED_LABELS).map((node) => `${labelOf(node) || node.type} (${node.id})`);
  throw new WorkflowPatchError(`there is no node '${wanted}'. The workflow has: ${known.join(", ")}.`);
}

/** The keys to follow: a key of `data` as it is, or a dotted path into it. */
function stepsTo(data: JsonObject, rawPath: string): string[] {
  if (!rawPath) throw new WorkflowPatchError("name the field.");
  const path = !own(data, "data") && rawPath.startsWith("data.") ? rawPath.slice(5) : rawPath;
  return own(data, path) ? [path] : path.split(".");
}

function positionIn(list: unknown[], step: string, path: string, append = false): number {
  const last = append ? list.length : list.length - 1;
  if (!/^\d+$/.test(step) || Number(step) > last) {
    throw new WorkflowPatchError(`'${path}': '${step}' is not a position in a list of ${last + 1}.`);
  }
  return Number(step);
}

/** What holds the last step of the path. */
function containerOf(data: JsonObject, steps: string[], path: string, create: boolean): JsonObject | unknown[] {
  let current: unknown = data;
  for (let index = 0; index < steps.length - 1; index += 1) {
    const step = steps[index];
    if (Array.isArray(current)) {
      current = current[positionIn(current, step, path)];
    } else if (isObject(current)) {
      if (!own(current, step)) {
        // A missing list is set whole; only objects are made on the way.
        if (!create || /^\d+$/.test(steps[index + 1]) || step === "__proto__") {
          throw new WorkflowPatchError(`the node has no field '${path}'.`);
        }
        current[step] = {};
      }
      current = current[step];
    } else {
      throw new WorkflowPatchError(`'${path}' does not lead into an object or a list.`);
    }
  }
  if (!isObject(current) && !Array.isArray(current)) {
    throw new WorkflowPatchError(`'${path}' does not lead into an object or a list.`);
  }
  return current;
}

function setField(data: JsonObject, path: string, value: unknown): void {
  const steps = stepsTo(data, path);
  const container = containerOf(data, steps, path, true);
  const last = steps[steps.length - 1];
  if (Array.isArray(container)) container.splice(positionIn(container, last, path, true), 1, value);
  else container[last] = value;
}

function unsetField(data: JsonObject, path: string): void {
  const steps = stepsTo(data, path);
  const container = containerOf(data, steps, path, false);
  const last = steps[steps.length - 1];
  if (Array.isArray(container)) container.splice(positionIn(container, last, path), 1);
  else delete container[last];
}

function dataOf(node: WorkflowNode): JsonObject {
  if (!isObject(node.data)) node.data = {} as WorkflowNode["data"];
  return node.data as unknown as JsonObject;
}

function updateNode(result: WorkflowPatchResult, change: WorkflowChange): string {
  const node = findNode(result, change.id);
  const fields = isObject(change.set) ? change.set : {};
  const removed = Array.isArray(change.unset) ? change.unset.map(String) : [];
  if (Object.keys(fields).length === 0 && removed.length === 0) {
    throw new WorkflowPatchError("pass the new values in `set`, or fields to remove in `unset`.");
  }
  const before = named(node);
  const data = dataOf(node);
  for (const [path, value] of Object.entries(fields)) setField(data, path, clone(value));
  for (const path of removed) unsetField(data, path);
  result.changedNodeIds.add(node.id);
  return `Updated ${before}: ${[...Object.keys(fields), ...removed].join(", ")}`;
}

function replaceText(result: WorkflowPatchResult, change: WorkflowChange): string {
  const node = findNode(result, change.id);
  const path = typeof change.field === "string" ? change.field : "";
  const { old_text: oldText, new_text: newText } = change;
  if (typeof oldText !== "string" || !oldText || typeof newText !== "string") {
    throw new WorkflowPatchError("pass old_text and new_text as text; old_text is not empty.");
  }
  const data = dataOf(node);
  const steps = stepsTo(data, path);
  const container = containerOf(data, steps, path, false);
  const last = steps[steps.length - 1];
  const key = Array.isArray(container) ? positionIn(container, last, path) : last;
  const holder = container as Record<string | number, unknown>;
  const current = holder[key];
  if (typeof current !== "string") {
    throw new WorkflowPatchError(`'${path}' is not a text field of ${named(node)}.`);
  }
  const pieces = current.split(oldText);
  const count = pieces.length - 1;
  if (count === 0) {
    throw new WorkflowPatchError(
      `old_text does not occur in '${path}' of ${named(node)}. Read the node again and copy the passage exactly.`,
    );
  }
  if (count > 1 && change.replace_all !== true) {
    throw new WorkflowPatchError(
      `old_text occurs ${count} times in '${path}' of ${named(node)}. Copy a longer passage or pass replace_all.`,
    );
  }
  holder[key] = pieces.join(newText);
  result.changedNodeIds.add(node.id);
  return `Updated ${named(node)}: ${path}`;
}

/** Right of the rightmost node, level with it. */
function freePosition(nodes: readonly WorkflowNode[]): { x: number; y: number } {
  const placed = nodes.map((node) => node.position).filter(isObject) as unknown as { x: number; y: number }[];
  if (placed.length === 0) return { x: 0, y: 0 };
  const rightmost = placed.reduce((best, item) => ((item.x || 0) > (best.x || 0) ? item : best));
  return { x: (rightmost.x || 0) + NEW_NODE_GAP, y: rightmost.y || 0 };
}

function addNode(result: WorkflowPatchResult, change: WorkflowChange): string {
  const raw = change.node;
  if (!isObject(raw) || !raw.id || !raw.type) {
    throw new WorkflowPatchError("pass the complete node in `node`, with its id and type.");
  }
  const node = clone(raw) as unknown as WorkflowNode;
  node.id = String(node.id);
  if (result.nodes.some((other) => other.id === node.id)) {
    throw new WorkflowPatchError(`the id '${node.id}' is taken. Use update_node or another id.`);
  }
  dataOf(node);
  if (!isObject(node.position)) node.position = freePosition(result.nodes);
  result.nodes.push(node);
  result.changedNodeIds.add(node.id);
  result.structureChanged = true;
  return `Added ${named(node)}`;
}

function removeNode(result: WorkflowPatchResult, change: WorkflowChange): string {
  const node = findNode(result, change.id);
  result.nodes = result.nodes.filter((other) => other !== node);
  result.edges = result.edges.filter((edge) => edge.source !== node.id && edge.target !== node.id);
  result.structureChanged = true;
  return `Removed ${named(node)}`;
}

function sameConnection(a: WorkflowEdge, b: WorkflowEdge): boolean {
  return a.source === b.source && a.target === b.target
    && (a.sourceHandle ?? "") === (b.sourceHandle ?? "") && (a.targetHandle ?? "") === (b.targetHandle ?? "");
}

function addEdge(result: WorkflowPatchResult, change: WorkflowChange): string {
  if (!isObject(change.edge)) {
    throw new WorkflowPatchError("pass the connection in `edge`, with its source and target.");
  }
  const source = findNode(result, change.edge.source);
  const target = findNode(result, change.edge.target);
  const edge = { ...clone(change.edge), source: source.id, target: target.id } as unknown as WorkflowEdge;
  const text = `Connected ${named(source)} to ${named(target)}`;
  if (result.edges.some((other) => sameConnection(other, edge))) return text;
  const taken = new Set(result.edges.map((other) => other.id));
  const base = edge.id ? String(edge.id) : `edge_${edge.source}_${edge.target}`;
  let id = base;
  for (let number = 2; taken.has(id); number += 1) id = `${base}_${number}`;
  edge.id = id;
  result.edges.push(edge);
  result.structureChanged = true;
  return text;
}

function removeEdge(result: WorkflowPatchResult, change: WorkflowChange): string {
  let gone: WorkflowEdge[];
  if (change.id) {
    gone = result.edges.filter((edge) => edge.id === String(change.id));
  } else {
    const source = findNode(result, change.source).id;
    const target = findNode(result, change.target).id;
    gone = result.edges.filter(
      (edge) => edge.source === source && edge.target === target
        && (change.sourceHandle === undefined || edge.sourceHandle === change.sourceHandle),
    );
  }
  if (gone.length === 0) throw new WorkflowPatchError("there is no such edge.");
  result.edges = result.edges.filter((edge) => !gone.includes(edge));
  result.structureChanged = true;
  return "Removed a connection";
}

function updateWorkflow(result: WorkflowPatchResult, change: WorkflowChange): string {
  const { name, description } = change;
  if (typeof name !== "string" && typeof description !== "string") {
    throw new WorkflowPatchError("pass a name or a description.");
  }
  if (typeof name === "string" && name.trim()) result.name = name.trim().slice(0, 255);
  if (typeof description === "string") result.description = description.trim().slice(0, 1000);
  return "Updated the workflow's name or description";
}

const HANDLERS: Record<string, (result: WorkflowPatchResult, change: WorkflowChange) => string> = {
  update_node: updateNode,
  replace_text: replaceText,
  add_node: addNode,
  remove_node: removeNode,
  add_edge: addEdge,
  remove_edge: removeEdge,
  update_workflow: updateWorkflow,
};

/** Apply change blocks to a copy of the workflow; throws `WorkflowPatchError` when one does not fit. */
export function applyWorkflowPatch(workflow: WorkflowGraph, changes: readonly WorkflowChange[]): WorkflowPatchResult {
  const result: WorkflowPatchResult = {
    name: workflow.name,
    description: workflow.description,
    nodes: clone(workflow.nodes),
    edges: clone(workflow.edges),
    changedNodeIds: new Set(),
    structureChanged: false,
    summary: [],
  };
  changes.forEach((change, index) => {
    const op = String(change.op ?? "");
    const handler = own(HANDLERS as unknown as JsonObject, op) ? HANDLERS[op] : null;
    if (!handler) {
      throw new WorkflowPatchError(
        `Change ${index + 1}: unknown op '${op}'. Use one of ${Object.keys(HANDLERS).join(", ")}.`,
      );
    }
    try {
      result.summary.push(handler(result, change));
    } catch (err) {
      if (!(err instanceof WorkflowPatchError)) throw err;
      throw new WorkflowPatchError(`Change ${index + 1} (${op}): ${err.message}`);
    }
  });
  const kept = new Set(result.nodes.map((node) => node.id));
  result.changedNodeIds = new Set([...result.changedNodeIds].filter((id) => kept.has(id)));
  return result;
}

interface PatchBlock {
  start: number;
  end: number;
  changes: WorkflowChange[] | null;
}

function changesFrom(raw: string, repair: boolean): WorkflowChange[] | null {
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    if (!repair) return null;
    try {
      parsed = JSON.parse(jsonrepair(raw));
    } catch {
      return null;
    }
  }
  const list: unknown = isObject(parsed) && Array.isArray(parsed.changes) ? parsed.changes : isObject(parsed) ? [parsed] : parsed;
  return Array.isArray(list) && list.length > 0 && list.every(isObject) ? list : null;
}

/** The `heym-patch` blocks of a reply; a text value may hold a code fence of its own. */
function patchBlocks(content: string): PatchBlock[] {
  const blocks: PatchBlock[] = [];
  let from = 0;
  for (;;) {
    const start = content.indexOf(WORKFLOW_PATCH_FENCE, from);
    if (start < 0) return blocks;
    const bodyStart = start + WORKFLOW_PATCH_FENCE.length;
    const closings: number[] = [];
    for (let at = content.indexOf("```", bodyStart); at >= 0; at = content.indexOf("```", at + 3)) closings.push(at);
    const closed = closings.find((at) => changesFrom(content.slice(bodyStart, at), false) !== null);
    const end = closed ?? closings[0] ?? content.length;
    blocks.push({
      start,
      end: Math.min(end + 3, content.length),
      changes: changesFrom(content.slice(bodyStart, end), true),
    });
    from = Math.max(end + 3, bodyStart);
  }
}

/**
 * Every change in a reply's `heym-patch` blocks, in order; null when it has no such block.
 * Throws when a block cannot be read, so half a reply is never applied.
 */
export function extractWorkflowChanges(content: string): WorkflowChange[] | null {
  const blocks = patchBlocks(content);
  if (blocks.length === 0) return null;
  return blocks.flatMap((block, index) => {
    if (!block.changes) throw new WorkflowPatchError(`Change block ${index + 1} is not valid JSON.`);
    return block.changes;
  });
}

/** The reply without its `heym-patch` blocks, which the panel lists as applied changes instead. */
export function stripWorkflowPatch(content: string): string {
  const blocks = patchBlocks(content);
  if (blocks.length === 0) return content;
  const kept: string[] = [];
  let from = 0;
  for (const block of blocks) {
    kept.push(content.slice(from, block.start));
    from = block.end;
  }
  kept.push(content.slice(from));
  // Only the gap a block leaves is closed; blank lines inside the text itself stay.
  return kept.map((text) => text.trim()).filter(Boolean).join("\n\n");
}

/** Whether a reply tried to write a workflow or changes to one; a plain answer did not. */
export function holdsWorkflow(content: string): boolean {
  return content.includes(WORKFLOW_PATCH_FENCE) || /"nodes"\s*:/.test(content);
}

/** What a reply's change blocks make of the canvas, or why they do not fit it. */
export interface WorkflowPatchReply {
  result: WorkflowPatchResult | null;
  error: string | null;
}

/** Apply a finished reply's change blocks to the workflow on the canvas; null when it has none. */
export function readPatchReply(content: string, workflow: WorkflowGraph): WorkflowPatchReply | null {
  try {
    const changes = extractWorkflowChanges(content);
    return changes ? { result: applyWorkflowPatch(workflow, changes), error: null } : null;
  } catch (err) {
    if (!(err instanceof WorkflowPatchError)) throw err;
    return { result: null, error: err.message };
  }
}

/** The assistant's line under a reply whose changes are on the canvas. */
export function describeWorkflowPatch(result: WorkflowPatchResult): string {
  const count = result.summary.length;
  const applied = `${count} change${count === 1 ? "" : "s"} applied${result.structureChanged ? " and tidied up" : ""}`;
  return `${applied}:\n${result.summary.map((line) => `- ${line}`).join("\n")}`;
}
