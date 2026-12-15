import type { AlertScope, NotifyWorkflowMode } from "@/types/alerts";

/**
 * Drops a notification workflow that matches the watched workflow.
 * Self-notification is skipped at runtime so an alert cannot feed its own metric.
 */
export function clearSelfNotifyWorkflow(
  scope: AlertScope,
  workflowId: string | null,
  notifyWorkflowId: string | null,
): string | null {
  if (scope !== "workflow" || !workflowId || !notifyWorkflowId) {
    return notifyWorkflowId;
  }
  return notifyWorkflowId === workflowId ? null : notifyWorkflowId;
}

/** True when "Pick an existing workflow" is active with no workflow selected. */
export function isNotifyWorkflowMissing(
  notifyMode: NotifyWorkflowMode,
  notifyWorkflowId: string | null,
): boolean {
  return notifyMode === "existing" && !notifyWorkflowId;
}
