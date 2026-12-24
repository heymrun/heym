import type { NodeData, WorkflowEdge, WorkflowNode } from "@/types/workflow";

/** The approval step's form, its checks and the expression dialog read the same definitions. */

export type ApprovalKind = NonNullable<NodeData["approvalKind"]>;
export type ApprovalFieldKey =
  | "message" | "approvalDraft" | "approvalDeciders" | "slackChannel" | "slackThreadTs";

export interface ApprovalField {
  key: ApprovalFieldKey;
  label: string;
  placeholder: string;
  hint: string;
  rows?: number;
}

export interface ReviserChoice {
  value: string;
  label: string;
}

export const APPROVAL_REJECTED_HANDLE = "rejected";
/** `approvalRevisedBy` when the person can only approve or reject. */
export const NOBODY_REVISES = "none";

export const APPROVAL_REMIND_HOURS = 48;
export const APPROVAL_CLOSE_HOURS = 168;
export const APPROVAL_MAX_HOURS = 2160;

export const APPROVAL_KINDS: { value: ApprovalKind; label: string }[] = [
  { value: "approval", label: "Approve or reject" },
  { value: "choice", label: "Pick an answer" },
  { value: "form", label: "Fill in a form" },
];

/** The people a step or an agent asks, instead of everyone who can open the workflow. */
export const WHO_DECIDES = {
  label: "Who decides",
  placeholder: "Everyone who can open this workflow",
  hint: "Optional. Email addresses of Heym users, comma separated. Nobody else can answer then.",
};

const FIELDS: Record<ApprovalFieldKey, ApprovalField> = {
  message: {
    key: "message",
    label: "What Heym asks",
    placeholder: "Send this reply to $emailTrigger.email.from?",
    hint: "The question, in words the person understands.",
    rows: 3,
  },
  approvalDraft: {
    key: "approvalDraft",
    label: "Text to approve",
    placeholder: "$writeEmail.text",
    hint: "Optional. The person reads it and can correct it. The steps behind get the approved text.",
    rows: 2,
  },
  approvalDeciders: { key: "approvalDeciders", ...WHO_DECIDES },
  slackChannel: {
    key: "slackChannel",
    label: "Channel or person",
    placeholder: "#contracts, C0123…, U0123… or name@company.com",
    hint: "The bot must be in the channel. The first answer counts, in Slack or in Heym.",
  },
  slackThreadTs: {
    key: "slackThreadTs",
    label: "Thread",
    placeholder: "$announce.threadTs",
    hint: "Optional. The threadTs of an earlier Slack step asks inside that thread.",
  },
};

export function approvalKindOf(data: NodeData): ApprovalKind {
  return data.approvalKind ?? "approval";
}

/** The step's expression fields in the order of the form. */
export function approvalFieldsOf(data: NodeData): ApprovalField[] {
  const keys: ApprovalFieldKey[] = ["message"];
  if (approvalKindOf(data) === "approval") keys.push("approvalDraft");
  keys.push("approvalDeciders");
  if (data.credentialId || data.slackChannel) keys.push("slackChannel", "slackThreadTs");
  return keys.map((key) => FIELDS[key]);
}

function writesText(node: WorkflowNode): boolean {
  if (node.type === "agent") return true;
  return node.type === "llm" && node.data.outputType !== "image" && !node.data.batchModeEnabled;
}

/** The AI steps that lead to `nodeId`, the nearest first: any of them can write the text again. */
export function revisingSteps(
  nodeId: string,
  nodes: readonly WorkflowNode[],
  edges: readonly WorkflowEdge[],
): string[] {
  const found = new Set([nodeId]);
  // A Set hands out what is added while it is read, so this walks back step by step.
  for (const current of found) {
    for (const edge of edges) {
      if (edge.target === current && edge.targetHandle !== "tool-input") found.add(edge.source);
    }
  }
  found.delete(nodeId);
  return [...found].flatMap((id) => {
    const node = nodes.find((candidate) => candidate.id === id);
    return node && writesText(node) ? [node.data.label] : [];
  });
}

/** What a change request can lead to; a saved step that no longer leads here stays visible. */
export function reviserChoices(saved: string, steps: readonly string[]): ReviserChoice[] {
  const choices: ReviserChoice[] = [
    { value: "", label: "The AI step that wrote the text" },
    ...steps.map((label) => ({ value: label, label })),
    { value: NOBODY_REVISES, label: "Do not offer changes" },
  ];
  if (saved && !choices.some((choice) => choice.value === saved)) {
    choices.push({ value: saved, label: `${saved} (does not lead to this step)` });
  }
  return choices;
}

function hasLabel(rows: readonly { label?: string }[] | undefined): boolean {
  return (rows ?? []).some((row) => !!row.label?.trim());
}

/** What keeps the step from asking, for the check before a run. */
export function approvalStepProblems(data: NodeData): string[] {
  const problems: string[] = [];
  if (!data.message?.trim()) problems.push("What Heym asks is empty");
  const kind = approvalKindOf(data);
  if (kind === "choice" && !hasLabel(data.approvalOptions)) {
    problems.push("Add at least one answer people can choose");
  }
  if (kind === "form" && !hasLabel(data.approvalFields)) {
    problems.push("Add at least one field to fill in");
  }
  if (data.slackChannel?.trim() && !data.credentialId) {
    problems.push("Choose a Slack Bot credential, or clear the Slack channel");
  }
  return problems;
}
