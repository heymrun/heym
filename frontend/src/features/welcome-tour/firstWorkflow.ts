import type { WorkflowListItem } from "@/types/workflow";

/** One key per user, because several accounts can share a browser. */
export function firstWorkflowKey(userId: string): string {
  return `heym-first-workflow-created:${userId}`;
}

function wasRemembered(userId: string): boolean {
  try {
    return localStorage.getItem(firstWorkflowKey(userId)) === "1";
  } catch {
    return false;
  }
}

function remember(userId: string): void {
  try {
    localStorage.setItem(firstWorkflowKey(userId), "1");
  } catch {
    // Without storage the workflow list alone decides.
  }
}

/**
 * True for somebody who has never created a workflow. Workflows that others shared do not count.
 * The first own workflow is remembered, so deleting the last one does not make a newcomer again.
 */
export function checkNewcomer(
  userId: string,
  workflows: readonly Pick<WorkflowListItem, "is_owner">[],
): boolean {
  if (workflows.some((workflow) => workflow.is_owner !== false)) {
    remember(userId);
    return false;
  }
  return !wasRemembered(userId);
}
