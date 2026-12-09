import { readFile } from "node:fs/promises";

import { describe, expect, it } from "vitest";

import { NODE_DEFINITIONS } from "@/types/node";

describe("Jira and Linear node defaults", () => {
  it("starts with an empty jiraDescription so updateIssue keeps the current description", () => {
    expect(NODE_DEFINITIONS.jira.defaultData.jiraDescription).toBe("");
  });

  it("starts with an empty linearDescription so updateIssue keeps the current description", () => {
    expect(NODE_DEFINITIONS.linear.defaultData.linearDescription).toBe("");
  });

  it("does not prefill descriptions in WorkflowCanvas drag-and-drop defaults", async () => {
    const source = await readFile(
      new URL("../components/Canvas/WorkflowCanvas.vue", import.meta.url),
      "utf8",
    );
    expect(source).not.toMatch(/jiraDescription:\s*"\$input\.text"/);
    expect(source).not.toMatch(/linearDescription:\s*"\$input\.text"/);
  });
});
