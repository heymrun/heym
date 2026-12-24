import { describe, expect, it } from "vitest";

import type { ApprovalItem } from "@/types/review";
import { DRAFT_QUESTION, decidersText, reviewLead, widgetItem } from "@/lib/reviewQuestion";

describe("reviewLead", () => {
  it("is a step's question, or an agent's summary", () => {
    const step = { ...DRAFT_QUESTION, message: "Send this reply?\nIt goes to the buyer." };

    expect(reviewLead(step, "Send this reply?", "Dear buyer")).toBe(step.message);
    expect(reviewLead(DRAFT_QUESTION, "The reply is ready", "Dear buyer")).toBe("The reply is ready");
  });

  it("is empty when the text says the same", () => {
    const step = { ...DRAFT_QUESTION, message: "Which notice period?" };

    expect(reviewLead(step, "Which notice period?", "Which notice period? ")).toBe("");
  });
});

describe("decidersText", () => {
  it("names who decides", () => {
    expect(decidersText(["Dana"])).toBe("Dana decides this.");
    expect(decidersText(["Dana", "Alex"])).toBe("Dana or Alex decides this.");
    expect(decidersText([])).toBe("Somebody else decides this.");
  });
});

describe("widgetItem", () => {
  it("keeps who may decide, and leaves out a workflow the reader cannot open", () => {
    const item: ApprovalItem = {
      id: "r-1",
      workflow_id: null,
      execution_history_id: null,
      workflow_name: "Reply to buyers",
      step_label: "Ask",
      summary: "Send?",
      text: "Dear buyer",
      question: DRAFT_QUESTION,
      asked_at: "2026-12-23T10:00:00Z",
      expires_at: "2026-12-30T10:00:00Z",
      can_decide: false,
      deciders: ["Dana"],
    };

    expect(widgetItem(item)).toEqual({
      id: "r-1",
      workflow_id: undefined,
      execution_history_id: undefined,
      workflow_name: "Reply to buyers",
      agent_label: "Ask",
      summary: "Send?",
      text: "Dear buyer",
      created_at: "2026-12-23T10:00:00Z",
      question: DRAFT_QUESTION,
      can_decide: false,
      deciders: ["Dana"],
    });
  });
});
