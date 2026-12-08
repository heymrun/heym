import { describe, expect, it } from "vitest";

import type { Message } from "@/types/chat";

import { canRegenerate, canSwitchVersions, withServerVersions } from "@/lib/replyVersions";

const message = (id: string, role: Message["role"], extra: Partial<Message> = {}): Message => ({
  id,
  role,
  content: `${role} ${id}`,
  created_at: "2026-12-08T10:00:00Z",
  ...extra,
});

describe("canRegenerate", () => {
  it("offers only the latest reply to a question", () => {
    const thread = [message("q1", "user"), message("a1", "assistant"), message("q2", "user"), message("a2", "assistant")];
    expect(canRegenerate(thread, 3)).toBe(true);
    expect(canRegenerate(thread, 1)).toBe(false);
    expect(canRegenerate(thread, 2)).toBe(false);
    expect(canRegenerate([message("welcome", "assistant")], 0)).toBe(false);
  });
});

describe("canSwitchVersions", () => {
  it("shows the switcher on the latest reply with more than one version", () => {
    const reply = message("a1", "assistant", { version: 2, version_count: 2 });
    expect(canSwitchVersions([message("q1", "user"), reply], 1)).toBe(true);
    expect(canSwitchVersions([message("q1", "user"), reply, message("q2", "user")], 1)).toBe(false);
    expect(canSwitchVersions([message("q1", "user"), message("a1", "assistant")], 1)).toBe(false);
  });
});

describe("withServerVersions", () => {
  it("takes the server's reply when its shown version changed", () => {
    const local = [
      message("q1", "user"),
      message("a1", "assistant", { content: "First answer", workflowPreview: undefined, images: ["data:x"] }),
    ];
    const stored = message("a1", "assistant", { content: "Stopped answer", version: 2, version_count: 2 });

    const merged = withServerVersions(local, [message("q1", "user"), stored]);

    expect(merged[0]).toBe(local[0]);
    expect(merged[1]).toEqual(stored);
  });

  it("keeps the local copy, with its streamed extras, when the version is the same", () => {
    const local = [message("a1", "assistant", { version: 2, version_count: 2, images: ["data:x"] })];
    const merged = withServerVersions(local, [message("a1", "assistant", { version: 2, version_count: 2 })]);
    expect(merged[0]).toBe(local[0]);
  });
});
