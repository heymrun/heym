import { describe, expect, it } from "vitest";

import {
  pendingReviewOf,
  reviewHistoryOf,
  reviewTokenOf,
  waitingPageOf,
  withoutRepeats,
} from "@/lib/reviewHistory";

const entry = (decision: string, more: Record<string, unknown> = {}): Record<string, unknown> => ({
  decision,
  requestId: `r-${decision}`,
  summary: "Send the reply?",
  originalDraft: "Dear buyer",
  reviewText: "Dear buyer",
  ...more,
});

describe("reviewHistoryOf", () => {
  it("shows every decision with what the reviewer wrote", () => {
    const output = {
      hitlHistory: [
        entry("changes_requested", { changeNote: "Give 60 days", reviewText: "Give 60 days" }),
        entry("edited", { editedText: "Dear Dana" }),
        entry("refused", { refusalReason: "Too early" }),
        entry("accepted"),
      ],
    };

    expect(reviewHistoryOf(output).map(({ label, text }) => [label, text])).toEqual([
      ["Changes requested", "Give 60 days"],
      ["Approved with changes", "Dear Dana"],
      ["Rejected", "Too early"],
      ["Approved", "Dear buyer"],
    ]);
  });

  it("reads a run from before the history was kept", () => {
    expect(reviewHistoryOf(entry("accepted"))).toEqual([
      { key: "r-accepted", label: "Approved", summary: "Send the reply?", text: "Dear buyer" },
    ]);
  });

  it("says what a choice and a form were answered with", () => {
    const answered = { answeredIn: "slack", requestId: "r-accepted", hitlHistory: [entry("accepted")] };

    expect(
      reviewHistoryOf({ ...answered, choice: { label: "60 days", value: "60" } })[0],
    ).toMatchObject({ label: "Answered", text: "60 days" });
    expect(
      reviewHistoryOf({ ...answered, values: { people: "120", since: null } })[0],
    ).toMatchObject({ label: "Answered", text: "people: 120" });
  });

  it("does not call a choice nobody made an answer", () => {
    const output = {
      answeredIn: "heym",
      requestId: "r-refused",
      choice: null,
      hitlHistory: [entry("refused")],
    };

    expect(reviewHistoryOf(output)[0]).toMatchObject({ label: "Declined to answer", text: "" });
  });

  it("shows a Slack step sent back for changes as that", () => {
    const output = {
      answeredIn: "slack",
      requestId: "r-edited",
      approval: "changes_requested",
      comment: "Shorter, please",
      hitlHistory: [entry("edited", { editedText: "Shorter, please" })],
    };

    expect(reviewHistoryOf(output)[0]).toMatchObject({
      label: "Changes requested",
      text: "Shorter, please",
    });
  });

  it("takes an agent's own fields for its result, not for an answer", () => {
    const output = { ...entry("accepted"), choice: { label: "B" }, hitlHistory: [entry("accepted")] };

    expect(reviewHistoryOf(output)[0]).toMatchObject({ label: "Approved", text: "Dear buyer" });
  });

  it.each([null, "text", [], {}, { decision: null }, { decision: "maybe" }, { hitlHistory: [1] }])(
    "finds no decision in %j",
    (output) => {
      expect(reviewHistoryOf(output)).toEqual([]);
    },
  );
});

describe("pendingReviewOf", () => {
  const waiting = {
    decision: null,
    requestId: "r-1",
    reviewUrl: "https://heym.example/review/tok",
    summary: "Send the reply?",
    draftText: "Dear buyer",
    shareMarkdown: "Send the reply?",
    hitlHistory: [entry("changes_requested", { changeNote: "Shorter" })],
  };

  it("reads the question and the rounds before it", () => {
    expect(pendingReviewOf(waiting)).toMatchObject({
      requestId: "r-1",
      draft: "Dear buyer",
      history: [{ label: "Changes requested", text: "Shorter" }],
    });
    expect(pendingReviewOf({ ...waiting, hitlHistory: undefined })?.history).toEqual([]);
  });

  it("is over once somebody decided, and needs its link", () => {
    expect(pendingReviewOf({ ...waiting, decision: "accepted" })).toBeNull();
    expect(pendingReviewOf({ ...waiting, reviewUrl: null })).toBeNull();
    expect(pendingReviewOf("text")).toBeNull();
  });
});

describe("waitingPageOf", () => {
  const question = (id: string, decision: string | null = null): Record<string, unknown> => ({
    decision,
    requestId: id,
    reviewUrl: `https://heym.example/review/${id}`,
    summary: "Send the reply?",
    draftText: "Dear buyer",
  });

  it("finds the open review among the steps of a run", () => {
    expect(
      waitingPageOf([
        { output: question("first", "accepted") },
        { output: question("second") },
        { output: { text: "A step of the notify branch" } },
      ]),
    ).toBe("https://heym.example/review/second");
  });

  it("finds the page that answers Codex", () => {
    const answerUrl = "https://heym.example/codex/followup/tok";
    expect(waitingPageOf([{ output: { status: "needs_input", answerUrl } }])).toBe(answerUrl);
  });

  it("finds nothing when no step waits, also after an answered one", () => {
    expect(waitingPageOf([])).toBeNull();
    expect(waitingPageOf([{ output: question("first", "refused") }, { output: {} }])).toBeNull();
    expect(waitingPageOf([{ output: question("first"), metadata: { hitl_wait: true } }])).toBeNull();
  });
});

describe("withoutRepeats", () => {
  it("drops the summary a text starts with, and a line said twice in a row", () => {
    expect(withoutRepeats("Send it?: Send it?\nDear buyer\n\ndear buyer.\nBye", "Send it?")).toBe(
      "Dear buyer\n\nBye",
    );
  });
});

describe("reviewTokenOf", () => {
  it("finds the token of a review link", () => {
    expect(reviewTokenOf("https://heym.example/review/abc_-1?from=run")).toBe("abc_-1");
    expect(reviewTokenOf("/review/abc")).toBe("abc");
    expect(reviewTokenOf("https://heym.example/runs/abc")).toBeNull();
  });
});
