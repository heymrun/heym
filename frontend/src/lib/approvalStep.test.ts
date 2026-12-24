import { describe, expect, it } from "vitest";

import type { NodeData, WorkflowEdge, WorkflowNode } from "@/types/workflow";
import {
  approvalFieldsOf,
  approvalStepProblems,
  reviserChoices,
  revisingSteps,
} from "@/lib/approvalStep";
import { BLOCKED_AS_TOOL_NODE_TYPES } from "@/lib/canvasConnectionRules";
import { NODE_DEFINITIONS } from "@/types/node";

const data = (fields: Partial<NodeData>): NodeData => ({ label: "ask", ...fields });
const keys = (fields: Partial<NodeData>): string[] =>
  approvalFieldsOf(data(fields)).map((field) => field.key);

function node(id: string, type: WorkflowNode["type"], fields: Partial<NodeData> = {}): WorkflowNode {
  return { id, type, position: { x: 0, y: 0 }, data: { label: id, ...fields } };
}

function link(source: string, target: string, targetHandle?: string): WorkflowEdge {
  return { id: `${source}-${target}`, source, target, targetHandle };
}

describe("approval step fields", () => {
  it("shows the text to approve only for an approval, and Slack only with a bot", () => {
    expect(keys({})).toEqual(["message", "approvalDraft", "approvalDeciders"]);
    expect(keys({ approvalKind: "choice" })).toEqual(["message", "approvalDeciders"]);
    expect(keys({ approvalKind: "form", credentialId: "bot" })).toEqual([
      "message", "approvalDeciders", "slackChannel", "slackThreadTs",
    ]);
  });

  it("keeps a channel visible that lost its bot, so it can be cleared", () => {
    expect(keys({ slackChannel: "#contracts" })).toContain("slackChannel");
  });

  it("starts with a question that can be asked", () => {
    expect(approvalStepProblems(NODE_DEFINITIONS.approval.defaultData)).toEqual([]);
    expect(BLOCKED_AS_TOOL_NODE_TYPES.has("approval")).toBe(true);
  });
});

describe("who writes requested changes", () => {
  const nodes = [
    node("research", "agent"),
    node("writer", "llm"),
    node("picture", "llm", { outputType: "image" }),
    node("lookup", "agent"),
    node("other", "llm"),
    node("ask", "approval"),
  ];
  const edges = [
    link("research", "writer"),
    link("writer", "picture"),
    link("picture", "ask"),
    link("lookup", "writer", "tool-input"),
    // A loop back must not make the walk endless.
    link("ask", "research"),
  ];

  it("offers the AI steps that lead to the question, the nearest first", () => {
    expect(revisingSteps("ask", nodes, edges)).toEqual(["writer", "research"]);
  });

  it("keeps a saved step visible that no longer leads to the question", () => {
    const values = reviserChoices("other", ["writer"]).map((choice) => choice.value);
    expect(values).toEqual(["", "writer", "none", "other"]);
    expect(reviserChoices("none", ["writer"])).toHaveLength(3);
  });
});

describe("approval step check before a run", () => {
  it.each([
    [{ message: " " }, "What Heym asks is empty"],
    [{ message: "?", approvalKind: "choice" as const }, "Add at least one answer people can choose"],
    [
      { message: "?", approvalKind: "form" as const, approvalFields: [
        { label: " ", name: "", type: "text" as const, required: true, options: "" },
      ] },
      "Add at least one field to fill in",
    ],
    [
      { message: "?", slackChannel: "#contracts" },
      "Choose a Slack Bot credential, or clear the Slack channel",
    ],
  ])("%j", (fields, problem) => {
    expect(approvalStepProblems(data(fields))).toEqual([problem]);
  });
});
