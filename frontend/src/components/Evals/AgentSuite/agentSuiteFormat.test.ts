import { AxiosError, AxiosHeaders } from "axios";
import { describe, expect, it } from "vitest";

import type { Workflow } from "@/types/workflow";
import {
  apiErrorText,
  baselineSourceLabel,
  nodeToolLabels,
  validateThresholdInput,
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

function makeAxiosError(detail: unknown): AxiosError {
  return new AxiosError("Unprocessable Entity", "ERR_BAD_REQUEST", undefined, undefined, {
    status: 422,
    statusText: "Unprocessable Entity",
    headers: new AxiosHeaders(),
    config: { headers: new AxiosHeaders() },
    data: { detail },
  });
}

describe("apiErrorText", () => {
  it("returns string detail directly", () => {
    expect(apiErrorText(makeAxiosError("Suite not found"), "Fallback")).toBe("Suite not found");
  });

  it("formats FastAPI 422 validation detail arrays cleanly", () => {
    const err = makeAxiosError([
      {
        type: "greater_than",
        loc: ["body", "thresholds", "latency_ms"],
        msg: "Input should be greater than 0",
      },
      {
        type: "greater_than",
        loc: ["body", "thresholds", "total_tokens"],
        msg: "Input should be greater than 0",
      },
    ]);
    expect(apiErrorText(err, "Could not save")).toBe(
      "thresholds.latency_ms: Input should be greater than 0; thresholds.total_tokens: Input should be greater than 0",
    );
  });

  it("falls back when detail is empty or non-axios", () => {
    expect(apiErrorText(makeAxiosError([]), "Fallback")).toBe("Fallback");
    expect(apiErrorText(new Error("boom"), "Fallback")).toBe("Fallback");
  });
});

describe("validateThresholdInput", () => {
  it("enforces positive decimals for latency_ms without prefix truncation", () => {
    const rule = { label: "Latency", integer: false, positive: true };
    expect(validateThresholdInput("250.5", rule)).toEqual({ value: 250.5, error: null });
    expect(validateThresholdInput("1e3", rule)).toEqual({ value: 1000, error: null });
    expect(validateThresholdInput("0", rule).error).toContain("greater than 0");
    expect(validateThresholdInput("10abc", rule).error).toContain("greater than 0");
  });

  it("enforces whole numbers without parseInt truncation on integer fields", () => {
    const tokensRule = { label: "Total tokens", integer: true, positive: true };
    expect(validateThresholdInput("1", tokensRule)).toEqual({ value: 1, error: null });
    expect(validateThresholdInput("0", tokensRule).error).toContain("1 or more");
    expect(validateThresholdInput("1.5", tokensRule).error).toContain("whole number");
    expect(validateThresholdInput("1e3", tokensRule).error).toContain("whole number");

    const callsRule = { label: "Tool calls", integer: true, positive: false };
    expect(validateThresholdInput("0", callsRule)).toEqual({ value: 0, error: null });
    expect(validateThresholdInput("-1", callsRule).error).toContain("0 or more");
  });
});
