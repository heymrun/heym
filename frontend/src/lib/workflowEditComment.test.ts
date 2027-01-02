import { describe, expect, it } from "vitest";

import { commentAuthor, commentPreview, COMMENT_PREVIEW_LENGTH } from "@/lib/workflowEditComment";
import type { WorkflowEdit } from "@/types/workflow";

function edit(overrides: Partial<WorkflowEdit>): WorkflowEdit {
  return {
    version_number: 2,
    version_id: null,
    is_current: false,
    edited_by: { id: "editor", name: "Editor" },
    edited_at: null,
    comment: "text",
    comment_by: { id: "editor", name: "Editor" },
    comment_at: null,
    ...overrides,
  };
}

describe("commentPreview", () => {
  it("keeps a comment of up to 200 characters as it is", () => {
    const comment = "a".repeat(COMMENT_PREVIEW_LENGTH);
    expect(commentPreview(comment)).toBe(comment);
  });

  it("shows the first 200 characters and three dots of a longer one", () => {
    expect(commentPreview("a".repeat(201))).toBe(`${"a".repeat(200)}...`);
  });

  it("puts the dots right behind the last word", () => {
    expect(commentPreview(`${"a".repeat(199)} and more`)).toBe(`${"a".repeat(199)}...`);
  });

  it("does not cut an emoji in half", () => {
    expect(commentPreview("🙂".repeat(201))).toBe(`${"🙂".repeat(200)}...`);
  });
});

describe("commentAuthor", () => {
  it("names only somebody else than the editor of the version", () => {
    expect(commentAuthor(edit({}))).toBeNull();
    expect(commentAuthor(edit({ comment_by: null }))).toBeNull();
    expect(commentAuthor(edit({ comment_by: { id: "other", name: "Other" } }))).toBe("Other");
    expect(commentAuthor(edit({ edited_by: null }))).toBe("Editor");
  });
});
