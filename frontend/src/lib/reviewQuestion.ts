import type { HitlWidgetItem } from "@/types/dashboard";
import type { ApprovalItem, ReviewField, ReviewQuestion } from "@/types/review";

/** What an agent's draft takes: a yes, a no, a note for the agent, or the reviewer's own text. */
export const DRAFT_QUESTION: ReviewQuestion = {
  kind: "approval",
  message: "",
  options: [],
  fields: [],
  submit_label: "",
  can_request_changes: true,
  can_edit: true,
};

/** The line above the text: the question, or an agent's summary. Empty when the text says it. */
export function reviewLead(question: ReviewQuestion, summary: string, text: string): string {
  const lead = (question.message || summary).trim();
  return lead === text.trim() ? "" : lead;
}

/** The first required field nobody filled in. */
export function missingField(
  fields: readonly ReviewField[],
  values: Readonly<Record<string, string>>,
): ReviewField | null {
  return fields.find((field) => field.required && !values[field.name]?.trim()) ?? null;
}

/** Who answers a request that names people, for a reader it does not name. */
export function decidersText(names: readonly string[]): string {
  if (names.length === 0) return "Somebody else decides this.";
  return names.length === 1 ? `${names[0]} decides this.` : `${names.join(" or ")} decides this.`;
}

/** A request of the approvals list as the review widget shows it. */
export function widgetItem(item: ApprovalItem): HitlWidgetItem {
  return {
    id: item.id,
    workflow_id: item.workflow_id ?? undefined,
    execution_history_id: item.execution_history_id ?? undefined,
    workflow_name: item.workflow_name,
    agent_label: item.step_label,
    summary: item.summary,
    text: item.text,
    created_at: item.asked_at,
    question: item.question,
    can_decide: item.can_decide,
    deciders: item.deciders,
  };
}
