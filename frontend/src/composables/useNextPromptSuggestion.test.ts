import { effectScope, nextTick, ref } from "vue";
import { describe, expect, it, vi } from "vitest";

import type { Message } from "@/types/chat";

import { useNextPromptSuggestion } from "@/composables/useNextPromptSuggestion";

const question: Message = { id: "q1", role: "user", content: "Hangi akışlar başarısız oldu?", created_at: "2026-12-08T10:00:00Z" };
const reply: Message = { id: "a1", role: "assistant", content: "İki akış başarısız oldu.", created_at: "2026-12-08T10:00:05Z" };

function setup(answer: { suggestion: string | null; message_id: string | null } = { suggestion: "Hataların nedenlerini özetle", message_id: "a1" }) {
  const state = {
    conversationId: ref("conv-1"),
    messages: ref<readonly Message[]>([question]),
    streaming: ref(true),
    blocked: ref(false),
    input: ref(""),
    credentialId: ref("cred-1"),
    model: ref("gpt-4o"),
  };
  const suggest = vi.fn(async () => answer);
  const scope = effectScope();
  const prompt = scope.run(() => useNextPromptSuggestion({ ...state, suggest }))!;
  return { state, suggest, prompt, scope };
}

async function settle(): Promise<void> {
  await nextTick();
  await Promise.resolve();
  await nextTick();
}

async function finishReply(state: ReturnType<typeof setup>["state"]): Promise<void> {
  state.messages.value = [question, reply];
  state.streaming.value = false;
  await settle();
}

function key(name: string): KeyboardEvent {
  return {
    key: name,
    shiftKey: false,
    altKey: false,
    ctrlKey: false,
    metaKey: false,
    isComposing: false,
    preventDefault: vi.fn(),
    stopPropagation: vi.fn(),
  } as unknown as KeyboardEvent;
}

describe("useNextPromptSuggestion", () => {
  it("asks once when a reply finishes and shows the suggestion as grey text", async () => {
    const { state, suggest, prompt } = setup();

    await finishReply(state);

    expect(suggest).toHaveBeenCalledTimes(1);
    expect(suggest.mock.calls[0].slice(0, 3)).toEqual(["conv-1", "cred-1", "gpt-4o"]);
    expect(prompt.ghost.value).toBe("Hataların nedenlerini özetle");
  });

  it("Tab puts the suggestion in the field; the user still sends it", async () => {
    const { state, prompt } = setup();
    await finishReply(state);
    const tab = key("Tab");

    expect(prompt.onKeydown(tab)).toBe(true);

    expect(tab.preventDefault).toHaveBeenCalled();
    expect(state.input.value).toBe("Hataların nedenlerini özetle");
    expect(prompt.ghost.value).toBe("");
  });

  it("Escape drops it without reaching a dialog behind the field", async () => {
    const { state, prompt } = setup();
    await finishReply(state);
    const escape = key("Escape");

    expect(prompt.onKeydown(escape)).toBe(true);

    expect(escape.stopPropagation).toHaveBeenCalled();
    expect(prompt.suggestion.value).toBeNull();
    expect(state.input.value).toBe("");
    expect(prompt.onKeydown(key("Tab"))).toBe(false);
  });

  it("typing that differs hides it, and typing back shows the rest", async () => {
    const { state, prompt } = setup();
    await finishReply(state);

    state.input.value = "Sil";
    expect(prompt.ghost.value).toBe("");
    expect(prompt.onKeydown(key("Tab"))).toBe(false);
    state.input.value = "hataların ";
    expect(prompt.ghost.value).toBe("nedenlerini özetle");
  });

  it("offers nothing after a stopped reply, while blocked, or for an older reply", async () => {
    const stopped = setup();
    stopped.prompt.skipNext();
    await finishReply(stopped.state);
    expect(stopped.suggest).not.toHaveBeenCalled();

    const blocked = setup();
    blocked.state.blocked.value = true;
    await finishReply(blocked.state);
    expect(blocked.suggest).not.toHaveBeenCalled();

    const stale = setup({ suggestion: "Old", message_id: "older-reply" });
    await finishReply(stale.state);
    expect(stale.prompt.suggestion.value).toBeNull();
  });

  it("a new turn clears it, and each reply is offered once", async () => {
    const { state, suggest, prompt } = setup();
    await finishReply(state);

    state.streaming.value = true;
    await nextTick();
    expect(prompt.suggestion.value).toBeNull();
    state.streaming.value = false;
    await settle();
    // The same reply after an interruption: not asked again.
    expect(suggest).toHaveBeenCalledTimes(1);

    const next: Message = { ...reply, id: "a2", content: "Both are fixed." };
    suggest.mockResolvedValueOnce({ suggestion: "Run them again", message_id: "a2" });
    state.streaming.value = true;
    await nextTick();
    state.messages.value = [question, reply, question, next];
    state.streaming.value = false;
    await settle();
    expect(suggest).toHaveBeenCalledTimes(2);
    expect(prompt.suggestion.value).toBe("Run them again");
  });

  it("an opened chat shows the suggestion Heym kept on its last reply, without asking", async () => {
    const kept = setup();
    kept.state.streaming.value = false;
    kept.state.messages.value = [question, { ...reply, next_prompt: "Hataların nedenlerini özetle" }];
    await settle();
    expect(kept.prompt.ghost.value).toBe("Hataların nedenlerini özetle");
    expect(kept.suggest).not.toHaveBeenCalled();

    const none = setup();
    none.state.streaming.value = false;
    none.state.messages.value = [question, { ...reply, next_prompt: "" }];
    await settle();
    expect(none.prompt.suggestion.value).toBeNull();
    expect(none.suggest).not.toHaveBeenCalled();
  });

  it("an opened chat without a kept suggestion asks once its model is chosen", async () => {
    const { state, suggest, prompt } = setup();
    state.credentialId.value = "";
    state.streaming.value = false;
    state.messages.value = [question, reply];
    await settle();
    expect(suggest).not.toHaveBeenCalled();

    state.credentialId.value = "cred-1";
    await settle();
    expect(suggest).toHaveBeenCalledTimes(1);
    expect(prompt.ghost.value).toBe("Hataların nedenlerini özetle");
  });
});
