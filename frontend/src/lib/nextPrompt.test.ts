import { describe, expect, it } from "vitest";

import type { Message } from "@/types/chat";

import { acceptSuggestion, ghostSuffix, isAcceptKey, suggestionTarget } from "@/lib/nextPrompt";

const message = (role: Message["role"], content: string): Message => ({
  id: `${role}-${content.length}`,
  role,
  content,
  created_at: "2026-12-08T10:00:00Z",
});

const key = (init: Partial<KeyboardEvent>): KeyboardEvent =>
  ({ key: "Tab", shiftKey: false, altKey: false, ctrlKey: false, metaKey: false, isComposing: false, ...init }) as KeyboardEvent;

describe("ghostSuffix", () => {
  it("shows the whole suggestion in an empty field", () => {
    expect(ghostSuffix("", "Bu iş akışını her pazartesi çalıştır")).toBe("Bu iş akışını her pazartesi çalıştır");
  });

  it("continues after typed text that starts the suggestion, case ignored", () => {
    expect(ghostSuffix("show me t", "Show me the failed runs")).toBe("he failed runs");
  });

  it("disappears once the typed text differs or is complete", () => {
    expect(ghostSuffix("Delete", "Show me the failed runs")).toBe("");
    expect(ghostSuffix("Show me the failed runs", "Show me the failed runs")).toBe("");
    expect(ghostSuffix("", null)).toBe("");
  });
});

describe("acceptSuggestion", () => {
  it("keeps what the user typed and adds the rest", () => {
    expect(acceptSuggestion("show me t", "Show me the failed runs")).toBe("show me the failed runs");
    expect(acceptSuggestion("Delete", "Show me the failed runs")).toBe("Delete");
  });
});

describe("suggestionTarget", () => {
  it("is the last message when it is a finished answer with text", () => {
    const reply = message("assistant", "Two runs failed.");
    expect(suggestionTarget([message("user", "Runs?"), reply])).toBe(reply);
  });

  it("is nothing after a question, a questions card or a reply with only markers", () => {
    expect(suggestionTarget([])).toBeNull();
    expect(suggestionTarget([message("user", "Runs?")])).toBeNull();
    expect(suggestionTarget([message("assistant", "Which?\n```heym-clarify\n{}\n```")])).toBeNull();
    expect(suggestionTarget([message("assistant", "<!-- heym-workflow-id:1 -->")])).toBeNull();
  });
});

describe("isAcceptKey", () => {
  it("takes Tab alone, outside an IME composition", () => {
    expect(isAcceptKey(key({}))).toBe(true);
    expect(isAcceptKey(key({ shiftKey: true }))).toBe(false);
    expect(isAcceptKey(key({ isComposing: true }))).toBe(false);
    expect(isAcceptKey(key({ key: "Enter" }))).toBe(false);
  });
});
