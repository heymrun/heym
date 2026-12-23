import { describe, expect, it } from "vitest";

import { looksLikeMarkdown, plainFileLinks } from "@/lib/markdown";

describe("plainFileLinks", () => {
  it("drops the sandbox: a model put in front of a Drive file, and nothing else", () => {
    const path = "/api/files/0b7e2c1a-5f4d-4c3b-9a2e-1d0c9b8a7f6e/download";
    expect(plainFileLinks(`[Plan.pdf](sandbox:${path})`)).toBe(`[Plan.pdf](${path})`);
    expect(plainFileLinks(`sandbox:https://heym.example.com${path}`)).toBe(`https://heym.example.com${path}`);
    expect(plainFileLinks("[a](sandbox:/mnt/data/a.pdf)")).toBe("[a](sandbox:/mnt/data/a.pdf)");
  });
});

describe("looksLikeMarkdown", () => {
  it("returns false for empty or plain prose", () => {
    expect(looksLikeMarkdown("")).toBe(false);
    expect(looksLikeMarkdown("Hello world")).toBe(false);
    expect(looksLikeMarkdown("Just a short sentence without markup.")).toBe(false);
  });

  it("detects common markdown constructs", () => {
    expect(looksLikeMarkdown("# Title\n\nSome body")).toBe(true);
    expect(looksLikeMarkdown("Use **bold** text")).toBe(true);
    expect(looksLikeMarkdown("```js\nconsole.log(1)\n```")).toBe(true);
    expect(looksLikeMarkdown("- item one\n- item two")).toBe(true);
    expect(looksLikeMarkdown("1. first\n2. second")).toBe(true);
    expect(looksLikeMarkdown("> quoted")).toBe(true);
    expect(looksLikeMarkdown("[Google](https://google.com)")).toBe(true);
    expect(looksLikeMarkdown("| A | B |\n| --- | --- |\n| 1 | 2 |")).toBe(true);
  });

  it("detects markdown inside LLM sample responses", () => {
    const sample = [
      "Sure, here is a sample text showing basic Markdown features:",
      "",
      "```markdown",
      "# Heading 1 (H1)",
      "",
      "This is a paragraph with **bold** and *italic* text.",
      "```",
    ].join("\n");
    expect(looksLikeMarkdown(sample)).toBe(true);
  });
});
