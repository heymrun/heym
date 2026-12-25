import type { NodeResult } from "@/types/workflow";

import { isHitlWaitNodeResult } from "@/lib/executionLog";

/** One decision about a run, ready to show. */
export interface ReviewedEntry {
  key: string;
  label: string;
  summary: string;
  text: string;
}

/** What a step of a run waits for. */
export interface PendingReview {
  requestId: string;
  reviewUrl: string;
  summary: string;
  draft: string;
  shareMarkdown: string;
  history: ReviewedEntry[];
}

type Stored = Record<string, unknown>;

const LABELS: Record<string, string> = {
  accepted: "Approved",
  edited: "Approved with changes",
  refused: "Rejected",
  changes_requested: "Changes requested",
};

/** The fields that can hold a decision's text; the first one filled is shown. */
const TEXTS: Record<string, string[]> = {
  accepted: ["reviewText", "approvedMarkdown", "originalDraft"],
  edited: ["editedText", "reviewText", "approvedMarkdown"],
  refused: ["refusalReason", "reviewText"],
  changes_requested: ["changeNote", "reviewText"],
};

function record(value: unknown): Stored | null {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Stored) : null;
}

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function lineKey(line: string): string {
  return line
    .trim()
    .replace(/[.!?。！？]+$/g, "")
    .replace(/\s+/g, " ")
    .toLocaleLowerCase();
}

/** A review's text without the summary it starts with, and without a line said twice. */
export function withoutRepeats(value: string, summary: string): string {
  let rest = value.trimStart();
  const lead = summary.trim();
  while (lead && rest.startsWith(lead)) {
    rest = rest.slice(lead.length).replace(/^[\s:.-]+/, "").trimStart();
  }
  let previous = "";
  const lines = rest.split(/\r?\n/).filter((line) => {
    const key = lineKey(line);
    if (key && key === previous) return false;
    if (key) previous = key;
    return true;
  });
  return lines.join("\n").trim();
}

/** What a Slack or approval step was answered with, which its decision alone does not say. */
function stepAnswer(output: Stored, refused: boolean): Pick<ReviewedEntry, "label" | "text"> | null {
  if (output.approval === "changes_requested") {
    return { label: LABELS.changes_requested, text: text(output.comment) };
  }
  if (!("choice" in output) && !("values" in output)) return null;
  if (refused) return { label: "Declined to answer", text: "" };
  const values = Object.entries(record(output.values) ?? {}).filter(
    ([, value]) => value !== null && value !== "",
  );
  return {
    label: "Answered",
    text:
      text(record(output.choice)?.label) ||
      values.map(([name, value]) => `${name}: ${value}`).join("\n"),
  };
}

function reviewed(raw: unknown, index: number, output: Stored): ReviewedEntry | null {
  const entry = record(raw);
  const decision = text(entry?.decision);
  if (!entry || !(decision in LABELS)) return null;
  const requestId = text(entry.requestId);
  const isLatest = "answeredIn" in output && requestId === text(output.requestId);
  const answer = isLatest ? stepAnswer(output, decision === "refused") : null;
  const summary = text(entry.summary);
  const said = TEXTS[decision].map((field) => text(entry[field])).find(Boolean) ?? "";
  return {
    key: requestId || String(index),
    label: answer?.label ?? LABELS[decision],
    summary,
    text: answer ? answer.text : withoutRepeats(said, summary),
  };
}

/** The decisions people made about a step of a run, the first one first. */
export function reviewHistoryOf(output: unknown): ReviewedEntry[] {
  const stored = record(output);
  if (!stored) return [];
  const entries = Array.isArray(stored.hitlHistory) ? stored.hitlHistory : [stored];
  return entries
    .map((entry, index) => reviewed(entry, index, stored))
    .filter((entry): entry is ReviewedEntry => entry !== null);
}

/** The question a step's output holds while the run waits. */
export function pendingReviewOf(output: unknown): PendingReview | null {
  const stored = record(output);
  if (!stored || stored.decision !== null) return null;
  const { requestId, reviewUrl, summary, draftText } = stored;
  if (
    typeof requestId !== "string" ||
    typeof reviewUrl !== "string" ||
    typeof summary !== "string" ||
    typeof draftText !== "string"
  ) {
    return null;
  }
  return {
    requestId,
    reviewUrl,
    summary,
    draft: draftText,
    shareMarkdown: text(stored.shareMarkdown),
    history: Array.isArray(stored.hitlHistory) ? reviewHistoryOf(stored) : [],
  };
}

/** The page that answers what a run waits for: a review, or a question from Codex. */
export function waitingPageOf(results: Pick<NodeResult, "output" | "metadata">[]): string | null {
  for (const result of [...results].reverse()) {
    if (isHitlWaitNodeResult(result)) continue;
    const output = record(result.output);
    const url =
      output?.status === "needs_input"
        ? text(output.answerUrl)
        : pendingReviewOf(output)?.reviewUrl;
    if (url) return url;
  }
  return null;
}

/** The token in a review link, which opens and answers the review. */
export function reviewTokenOf(reviewUrl: string): string | null {
  return /\/review\/([^/?#]+)/.exec(reviewUrl)?.[1] ?? null;
}
