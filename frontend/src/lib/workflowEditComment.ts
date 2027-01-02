import type { WorkflowEdit } from "@/types/workflow";

/** What the version list shows of a comment; the whole text stands above the changes. */
export const COMMENT_PREVIEW_LENGTH = 200;

export function commentPreview(comment: string): string {
  // Counted in characters as people see them, so an emoji is never cut in half.
  const characters = Array.from(comment);
  if (characters.length <= COMMENT_PREVIEW_LENGTH) return comment;
  return `${characters.slice(0, COMMENT_PREVIEW_LENGTH).join("").trimEnd()}...`;
}

/** Named only when somebody else than the editor of the version wrote the comment. */
export function commentAuthor(edit: WorkflowEdit): string | null {
  return edit.comment_by && edit.comment_by.id !== edit.edited_by?.id ? edit.comment_by.name : null;
}
