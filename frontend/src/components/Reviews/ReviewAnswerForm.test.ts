import { createSSRApp, h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import type { ReviewQuestion } from "@/types/review";
import ReviewAnswerForm from "@/components/Reviews/ReviewAnswerForm.vue";
import { DRAFT_QUESTION } from "@/lib/reviewQuestion";

async function shown(
  question: Partial<ReviewQuestion>,
  props: Record<string, unknown> = {},
): Promise<string> {
  const app = createSSRApp({
    render: () => h(ReviewAnswerForm, { question: { ...DRAFT_QUESTION, ...question }, ...props }),
  });
  return renderToString(app);
}

function buttons(html: string): string[] {
  return [...html.matchAll(/<button[^>]*>(.*?)<\/button>/gs)].map(([, inner]) =>
    inner.replace(/<svg.*?<\/svg>|<[^>]+>/gs, "").replace("&#39;", "'").trim(),
  );
}

describe("ReviewAnswerForm", () => {
  it("offers only what the question takes", async () => {
    expect(buttons(await shown({}))).toEqual(["Approve", "Request changes", "Edit", "Reject"]);
    expect(buttons(await shown({ can_edit: false }))).toEqual([
      "Approve",
      "Request changes",
      "Reject",
    ]);
    expect(buttons(await shown({ can_edit: false, can_request_changes: false }))).toEqual([
      "Approve",
      "Reject",
    ]);
  });

  it("offers a choice's answers instead of an approval", async () => {
    const html = await shown({
      kind: "choice",
      options: [
        { label: "30 days", value: "30", style: "primary" },
        { label: "60 days", value: "60" },
      ],
    });

    expect(buttons(html)).toEqual(["30 days", "60 days", "None of these"]);
  });

  it("asks a form's fields with a label each", async () => {
    const html = await shown({
      kind: "form",
      submit_label: "Send details",
      fields: [
        { name: "people", label: "People affected", type: "number", required: true },
        { name: "law", label: "Law", type: "select", required: false, options: ["DE", "AT"] },
        { name: "why", label: "Why", type: "multiline", required: true },
      ],
    });

    expect(buttons(html)).toEqual(["Send details", "I don't know"]);
    const ids = [...html.matchAll(/<label for="([^"]+)"/g)].map(([, id]) => id);
    expect(ids).toHaveLength(3);
    expect(ids.every((id) => html.includes(`id="${id}"`))).toBe(true);
    expect(html).toMatch(/<input[^>]*type="number"[^>]*required/);
    expect(html).toContain("(optional)");
    expect(html).toContain("<option>AT</option>");
  });

  it("cannot be pressed in a preview or while an answer is on its way", async () => {
    for (const props of [{ preview: true }, { sending: true }]) {
      const html = await shown({}, props);
      expect(html.match(/<button[^>]*disabled/g)).toHaveLength(4);
    }
  });

  it("reads out why an answer did not go through", async () => {
    expect(await shown({}, { error: "Review request has already been resolved" })).toMatch(
      /<p[^>]*role="alert"[^>]*>Review request has already been resolved/,
    );
  });
});
