/** One answer a question offers. */
export interface ReviewOption {
  label: string;
  value: string;
  style?: string;
}

/** One thing a form asks for. */
export interface ReviewField {
  name: string;
  label: string;
  type: string;
  required: boolean;
  placeholder?: string;
  options?: string[];
}

/** What a run asks a person before it goes on, and which answers it takes. */
export interface ReviewQuestion {
  kind: "approval" | "choice" | "form";
  /** The question a step asks; an agent has none and writes a summary instead. */
  message: string;
  options: ReviewOption[];
  fields: ReviewField[];
  submit_label: string;
  can_request_changes: boolean;
  can_edit: boolean;
}

/** One request in the list of approvals. */
export interface ApprovalItem {
  id: string;
  /** Null when the reader is asked by name and cannot open the workflow. */
  workflow_id: string | null;
  execution_history_id: string | null;
  workflow_name: string;
  step_label: string;
  summary: string;
  text: string;
  question: ReviewQuestion;
  asked_at: string;
  expires_at: string;
  can_decide: boolean;
  deciders: string[];
}
