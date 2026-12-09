import { describe, expect, it } from "vitest";

import { NODE_DEFINITIONS } from "@/types/node";

import { getIssueDescriptionPlaceholder } from "./issueDescriptionPlaceholder";

describe("Jira and Linear description defaults and placeholders", () => {
  it("defaults jiraDescription and linearDescription to empty strings", () => {
    expect(NODE_DEFINITIONS.jira.defaultData.jiraOperation).toBe("searchIssues");
    expect(NODE_DEFINITIONS.jira.defaultData.jiraDescription).toBe("");
    expect(NODE_DEFINITIONS.linear.defaultData.linearOperation).toBe("listIssues");
    expect(NODE_DEFINITIONS.linear.defaultData.linearDescription).toBe("");
  });

  it("explains that empty keeps the current description on updateIssue", () => {
    expect(getIssueDescriptionPlaceholder("updateIssue")).toBe(
      "Leave empty to keep the current description",
    );
  });

  it("shows $input.text only as an example on createIssue and fallback operations", () => {
    const createPlaceholder = getIssueDescriptionPlaceholder("createIssue");
    expect(createPlaceholder).toBe("Optional description, e.g. $input.text");
    expect(createPlaceholder).not.toBe("$input.text");
    expect(getIssueDescriptionPlaceholder(undefined)).toBe(createPlaceholder);
  });
});
