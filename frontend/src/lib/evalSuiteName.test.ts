import { describe, expect, it } from "vitest";

import {
  EVAL_SUITE_NAME_MAX_LENGTH,
  buildDefaultAgentSuiteName,
  buildEvalAgentSuiteName,
  truncateEvalSuiteName,
} from "@/lib/evalSuiteName";

describe("truncateEvalSuiteName", () => {
  it("returns names of 255 characters or less unchanged", () => {
    expect(truncateEvalSuiteName("")).toBe("");
    expect(truncateEvalSuiteName("Short suite")).toBe("Short suite");

    const exact = "a".repeat(EVAL_SUITE_NAME_MAX_LENGTH);
    expect(truncateEvalSuiteName(exact)).toBe(exact);
    expect(Array.from(truncateEvalSuiteName(exact)).length).toBe(255);
  });

  it("cuts names longer than 255 characters to exactly 255", () => {
    const longName = "a".repeat(300);
    const result = truncateEvalSuiteName(longName);

    expect(Array.from(result).length).toBe(255);
    expect(result).toBe("a".repeat(255));
  });

  it("does not split an emoji at the 255-character boundary", () => {
    const withEmojiAtBoundary = `${"a".repeat(254)}🚀extra`;
    const result = truncateEvalSuiteName(withEmojiAtBoundary);

    expect(Array.from(result).length).toBe(255);
    expect(result).toBe(`${"a".repeat(254)}🚀`);
    expect(result.endsWith("🚀")).toBe(true);
  });
});

describe("buildEvalAgentSuiteName", () => {
  it("keeps short workflow and node names intact", () => {
    expect(buildEvalAgentSuiteName("Support Flow", "Triage Agent")).toBe(
      "Support Flow - Triage Agent",
    );
  });

  it("cuts a long workflow name and node label to 255 characters", () => {
    const workflowName = "w".repeat(100);
    const nodeLabel = "n".repeat(160);
    const result = buildEvalAgentSuiteName(workflowName, nodeLabel);

    expect(Array.from(result).length).toBe(255);
    expect(result.startsWith(`${workflowName} - `)).toBe(true);
  });
});

describe("buildDefaultAgentSuiteName", () => {
  it("keeps short agent labels intact", () => {
    expect(buildDefaultAgentSuiteName("Support Agent")).toBe("Support Agent checks");
  });

  it("cuts a long agent label default name to 255 characters", () => {
    const agentLabel = "a".repeat(260);
    const result = buildDefaultAgentSuiteName(agentLabel);

    expect(Array.from(result).length).toBe(255);
    expect(result).toBe("a".repeat(255));
  });
});
