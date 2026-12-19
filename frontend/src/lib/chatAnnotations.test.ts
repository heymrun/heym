import { describe, expect, it } from "vitest";

import { splitAttachmentBlocks } from "@/lib/chatAttachment";
import {
  ANNOTATION_QUOTE_MAX_CHARS,
  annotationQuote,
  appendChatAnnotations,
  extractChatAnnotations,
  type ChatAnnotation,
} from "@/lib/chatAnnotations";
import { appendChatContext, extractChatContext } from "@/lib/chatContext";

const WORKFLOW_ID = "9f1c2b7e-0d4a-4c1e-9b7a-1a2b3c4d5e6f";
const tricky: ChatAnnotation = {
  quote: 'Use "upsert" here\nand keep the key',
  note: "Why not insert?\nIt is a new row",
};

describe("appendChatAnnotations", () => {
  it("returns the text unchanged without annotations", () => {
    expect(appendChatAnnotations("Next question", [])).toBe("Next question");
  });

  it("writes one line per annotation under the header, quotes and line breaks escaped", () => {
    expect(appendChatAnnotations("Next question", [tricky, { quote: "Step 2", note: "" }])).toBe(
      [
        "Next question",
        "",
        "[HEYM ANNOTATIONS]",
        String.raw`- Quote: "Use \"upsert\" here\nand keep the key" Note: "Why not insert?\nIt is a new row"`,
        '- Quote: "Step 2" Note: ""',
      ].join("\n"),
    );
  });

  it("starts with the block when there is no text", () => {
    expect(appendChatAnnotations("  ", [{ quote: "Step 2", note: "Explain" }])).toBe(
      '[HEYM ANNOTATIONS]\n- Quote: "Step 2" Note: "Explain"',
    );
  });
});

describe("extractChatAnnotations", () => {
  it("round-trips the text and every annotation", () => {
    const content = appendChatAnnotations("Next question", [tricky, { quote: "Step 2", note: "" }]);
    expect(extractChatAnnotations(content)).toEqual({
      text: "Next question",
      annotations: [tricky, { quote: "Step 2", note: "" }],
    });
  });

  it("reads a message that is only annotations", () => {
    const content = appendChatAnnotations("", [tricky]);
    expect(extractChatAnnotations(content)).toEqual({ text: "", annotations: [tricky] });
  });

  it("leaves the context block and attached files in place for their own parsers", () => {
    const withAnnotations = appendChatAnnotations("Why?", [tricky]);
    const content = `${appendChatContext(withAnnotations, [
      { kind: "workflow", workflowId: WORKFLOW_ID, workflowName: "Leads" },
    ])}\n\n[ATTACHED FILE: notes.txt]\nbody`;

    const context = extractChatContext(content);
    expect(context.items).toHaveLength(1);
    const annotated = extractChatAnnotations(context.text);
    expect(annotated.annotations).toEqual([tricky]);
    expect(splitAttachmentBlocks(annotated.text)).toEqual({
      text: "Why?",
      blocks: [{ kind: "file", name: "notes.txt", body: "body" }],
    });
  });

  it("keeps text that only mentions the header", () => {
    const content = "What is [HEYM ANNOTATIONS]?\n\n[HEYM ANNOTATIONS]\n- not an annotation";
    expect(extractChatAnnotations(content)).toEqual({ text: content, annotations: [] });
  });
});

describe("annotationQuote", () => {
  it("trims and drops runs of blank lines", () => {
    expect(annotationQuote("\n  First\r\n\r\n\r\n\r\nSecond  \n")).toBe("First\n\nSecond");
  });

  it("cuts a long selection", () => {
    const quote = annotationQuote("a".repeat(ANNOTATION_QUOTE_MAX_CHARS + 50));
    expect(quote).toHaveLength(ANNOTATION_QUOTE_MAX_CHARS + 1);
    expect(quote.endsWith("…")).toBe(true);
  });
});
