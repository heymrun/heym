import { describe, expect, it } from "vitest";

import type { ToolCall } from "@/types/chat";
import { applyChatLiveEvent, showsThinkingBubble, visibleDraft } from "@/lib/chatLive";

const running: ToolCall = { id: "call_1", name: "execute_workflow", label: "Running", args: {}, status: "running" };

describe("applyChatLiveEvent", () => {
  it("appends drafts of one round and starts over on the next", () => {
    let state = { draft: "", draftRound: 0, progress: null as string | null, toolCalls: [running] };
    state = applyChatLiveEvent(state, { type: "draft", round: 1, text: "Let me " });
    state = applyChatLiveEvent(state, { type: "draft", round: 1, text: "check." });
    expect(state.draft).toBe("Let me check.");
    state = applyChatLiveEvent(state, { type: "draft", round: 2, text: "You have" });
    expect(state.draft).toBe("You have");
    expect(state.draftRound).toBe(2);
  });

  it("keeps the progress line and puts tool progress on its step", () => {
    let state = { draft: "", draftRound: 0, progress: null as string | null, toolCalls: [running] };
    state = applyChatLiveEvent(state, { type: "progress", round: 1, message: 'Writing "Digest"' });
    state = applyChatLiveEvent(state, { type: "tool_progress", id: "call_1", message: "Running node Fetch" });
    expect(state.progress).toBe('Writing "Digest"');
    expect(state.toolCalls[0].progress).toBe("Running node Fetch");
  });

  it("clears the progress line when a retry finishes and the model starts again", () => {
    let state = { draft: "", draftRound: 0, progress: null as string | null, toolCalls: [] };
    state = applyChatLiveEvent(state, { type: "progress", round: 1, message: "Retrying, step 2 of 10" });
    expect(state.progress).toBe("Retrying, step 2 of 10");
    state = applyChatLiveEvent(state, { type: "progress", round: 1, message: "" });
    expect(state.progress).toBeNull();
  });
});

describe("visibleDraft", () => {
  it("cuts a questions block that is still being written", () => {
    expect(visibleDraft('A few questions:\n\n```heym-clarify\n{"questions": [')).toBe("A few questions:");
    expect(visibleDraft("Plain text")).toBe("Plain text");
  });
});

describe("showsThinkingBubble", () => {
  it("stands in for the reply while the turn runs", () => {
    expect(showsThinkingBubble({ isStreaming: true, replySaved: false }, 0)).toBe(true);
  });

  it("shows nothing once the reply is saved and only the turn's end is awaited", () => {
    expect(showsThinkingBubble({ isStreaming: true, replySaved: true }, 0)).toBe(false);
  });

  it("stays for a queued message that starts right after the saved reply", () => {
    expect(showsThinkingBubble({ isStreaming: true, replySaved: true }, 1)).toBe(true);
  });

  it("shows nothing when no turn runs", () => {
    expect(showsThinkingBubble({ isStreaming: false, replySaved: false }, 0)).toBe(false);
    expect(showsThinkingBubble({ isStreaming: false, replySaved: false }, 2)).toBe(false);
  });
});
