import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

import type { WorkflowChange, WorkflowGraph } from "./workflowPatch";
import { applyWorkflowPatch, extractWorkflowChanges, holdsWorkflow, stripWorkflowPatch, WorkflowPatchError } from "./workflowPatch";

interface PatchCase {
  name: string;
  changes: WorkflowChange[];
  changed: string[];
  structure_changed: boolean;
  expect: unknown[][];
}

interface Refusal {
  name: string;
  changes: WorkflowChange[];
  message: string;
}

const fixture = JSON.parse(
  readFileSync(new URL("../../../backend/tests/fixtures/workflow_patch_cases.json", import.meta.url), "utf8"),
) as { workflow: WorkflowGraph; cases: PatchCase[]; refusals: Refusal[] };

describe("change blocks, as the backend applies them", () => {
  it.each(fixture.cases)("$name", ({ changes, changed, structure_changed: structureChanged, expect: expected }) => {
    const result = applyWorkflowPatch(fixture.workflow, changes);

    expect([...result.changedNodeIds].sort()).toEqual([...changed].sort());
    expect(result.structureChanged).toBe(structureChanged);
    expect(result.summary).toHaveLength(changes.length);
    for (const entry of expected) {
      const path = entry.slice(0, -1) as (string | number)[];
      const value = path.reduce<unknown>((current, step) => (current as Record<string | number, unknown>)[step], result);
      expect(value).toEqual(entry[entry.length - 1]);
    }
  });

  it.each(fixture.refusals)("refuses $name", ({ changes, message }) => {
    const before = JSON.stringify(fixture.workflow);

    expect(() => applyWorkflowPatch(fixture.workflow, changes)).toThrow(WorkflowPatchError);
    expect(() => applyWorkflowPatch(fixture.workflow, changes)).toThrow(message);
    expect(JSON.stringify(fixture.workflow)).toBe(before);
  });

  it("never reaches an object's prototype", () => {
    const change = { op: "update_node", id: "done", set: { "__proto__.polluted": true } };

    expect(() => applyWorkflowPatch(fixture.workflow, [change])).toThrow(WorkflowPatchError);
    expect(({} as Record<string, unknown>).polluted).toBeUndefined();
  });
});

const first = { op: "update_node", id: "done", set: { message: "$x" } };
const second = { op: "remove_node", id: "start" };
const block = (value: unknown): string => `\`\`\`heym-patch\n${JSON.stringify(value, null, 2)}\n\`\`\``;

describe("change blocks in a reply", () => {
  it("collects every block in order", () => {
    const reply = `I change two nodes.\n\n${block({ changes: [first] })}\n\nThen:\n\n${block({ changes: [second] })}\nDone.`;

    expect(extractWorkflowChanges(reply)).toEqual([first, second]);
    expect(stripWorkflowPatch(reply)).toBe("I change two nodes.\n\nThen:\n\nDone.");
  });

  it("reads a value that holds a code fence", () => {
    const change = { op: "update_node", id: "writer", set: { systemInstruction: "Answer with:\n```json\n{}\n```\nand stop." } };
    const reply = `${block({ changes: [change] })}\nThat is all.`;

    expect(extractWorkflowChanges(reply)).toEqual([change]);
    expect(stripWorkflowPatch(reply)).toBe("That is all.");
  });

  it("repairs a trailing comma and takes a single change", () => {
    expect(extractWorkflowChanges('```heym-patch\n{"op":"remove_node","id":"start",}\n```')).toEqual([second]);
  });

  it("has nothing to say about a reply without blocks", () => {
    expect(extractWorkflowChanges("```json\n{\"nodes\": []}\n```")).toBeNull();
    expect(stripWorkflowPatch("Just text.")).toBe("Just text.");
    const code = "```text\nquery\n\n\n\nlimit\n```\n";
    expect(stripWorkflowPatch(code)).toBe(code);
    expect(stripWorkflowPatch(`${block({ changes: [first] })}\n${code}`)).toBe(code.trim());
  });

  it("tells an answer in words from a workflow that could not be read", () => {
    expect(holdsWorkflow("It reads three tables and builds one page.")).toBe(false);
    expect(holdsWorkflow('Send this body:\n```json\n{"text": "hello"}\n```')).toBe(false);
    expect(holdsWorkflow('```json\n{"nodes": [{"id": "a"')).toBe(true);
    expect(holdsWorkflow("```heym-patch\n{")).toBe(true);
  });

  it("refuses the whole reply when one block cannot be read", () => {
    const reply = `${block({ changes: [first] })}\n\`\`\`heym-patch\n[]\n\`\`\``;

    expect(() => extractWorkflowChanges(reply)).toThrow("Change block 2");
  });
});
