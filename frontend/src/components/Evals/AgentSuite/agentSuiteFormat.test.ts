import { describe, expect, it } from "vitest";

import type { Workflow } from "@/types/workflow";
import {
  MAX_SUITE_NAME_LENGTH,
  baselineSourceLabel,
  nodeToolLabels,
  truncateSuiteName,
} from "@/components/Evals/AgentSuite/agentSuiteFormat";

describe("nodeToolLabels", () => {
  it("lists the nodes on the agent's tool input, the way the agent can call them", () => {
    const workflow = {
      nodes: [
        { id: "agent", type: "agent", data: { label: "chatbotAgent" } },
        { id: "rag", type: "rag", data: { label: "imperumKnowledge" } },
        { id: "http", type: "http", data: {} },
        { id: "map", type: "jsonOutputMapper", data: { label: "payload" } },
        { id: "start", type: "textInput", data: { label: "start" } },
      ],
      edges: [
        { id: "e1", source: "rag", target: "agent", targetHandle: "tool-input" },
        { id: "e2", source: "http", target: "agent", targetHandle: "tool-input" },
        { id: "e3", source: "map", target: "agent", targetHandle: "tool-input" },
        { id: "e4", source: "start", target: "agent" },
        { id: "e5", source: "gone", target: "agent", targetHandle: "tool-input" },
      ],
    } as unknown as Workflow;

    expect(nodeToolLabels(workflow, "agent")).toEqual(["imperumKnowledge", "http"]);
    expect(nodeToolLabels(workflow, "rag")).toEqual([]);
  });
});

describe("baselineSourceLabel", () => {
  it("names each source", () => {
    expect(baselineSourceLabel({ source: "manual" })).toBe("entered manually");
    expect(baselineSourceLabel({ source: "suite_run" })).toBe("from a suite run");
    expect(baselineSourceLabel({ source: "latest_runs" })).toBe("from the latest runs");
  });

  it("reads a baseline saved before sources existed as the latest runs", () => {
    expect(baselineSourceLabel({})).toBe("from the latest runs");
  });
});

describe("truncateSuiteName", () => {
  it("leaves a name of 255 characters or less unchanged", () => {
    expect(truncateSuiteName("Short name")).toBe("Short name");
    expect(truncateSuiteName("a".repeat(255))).toBe("a".repeat(255));
    expect(MAX_SUITE_NAME_LENGTH).toBe(255);
  });

  it("cuts a longer name to exactly 255 characters", () => {
    expect(truncateSuiteName("a".repeat(300))).toBe("a".repeat(255));
    expect([...truncateSuiteName("a".repeat(300))].length).toBe(255);
  });

  it("does not split an emoji at the cut", () => {
    const name = "x".repeat(254) + "😀" + "y".repeat(10);
    const cut = truncateSuiteName(name);
    expect([...cut].length).toBe(255);
    expect(cut.endsWith("😀")).toBe(true);
    expect(cut).toBe("x".repeat(254) + "😀");
  });

  it("sends a 255 character name for Eval Agent with a long workflow and node label", () => {
    const workflowName = "w".repeat(100);
    const nodeLabel = "n".repeat(160);
    const built = `${workflowName} - ${nodeLabel}`;
    expect(built.length).toBe(263);
    const sent = truncateSuiteName(built);
    expect([...sent].length).toBe(255);
    expect(sent).toBe(`${workflowName} - ${"n".repeat(152)}`);
  });

  it("sends a 255 character default name for an agent suite with a very long label", () => {
    expect(truncateSuiteName(`${"a".repeat(248)} checks`)).toBe(`${"a".repeat(248)} checks`);
    const sent = truncateSuiteName(`${"a".repeat(249)} checks`);
    expect([...sent].length).toBe(255);
    expect(sent).toBe(`${"a".repeat(249)} check`);
  });
});
