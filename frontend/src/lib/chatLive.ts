import type { ChatLiveEvent, ToolCall } from "@/types/chat";

import { applyBrowserEvent } from "@/lib/chatBrowser";

/** What a running chat turn shows before its answer: the text being written and a progress line. */
export interface ChatLiveState {
  content: string;
  draft: string;
  draftRound: number;
  progress: string | null;
  toolCalls: ToolCall[];
}

/** The step a reply keeps where a restart of the server cut it off (`chat_steps.py`). */
export const RESTART_STEP = "_restart_recovery";
export const RESTART_LABEL = "Recovered after a restart, continuing from here";

/** The steps so far with the restart after them; what was running did not get its result. */
function afterRestart(toolCalls: ToolCall[]): ToolCall[] {
  const steps = toolCalls.map((call): ToolCall =>
    call.status === "running"
      ? { ...call, status: "cancelled", response_summary: "Interrupted by a restart", progress: undefined }
      : call,
  );
  if (steps.at(-1)?.name === RESTART_STEP) return steps;
  const id = `rst_${steps.length}`;
  return [...steps, { id, name: RESTART_STEP, label: RESTART_LABEL, args: {}, status: "success" }];
}

/** The live state after one `draft`, `progress`, `tool_progress`, `recovered` or browser event. */
export function applyChatLiveEvent<T extends ChatLiveState>(state: T, event: ChatLiveEvent): T {
  if (event.type === "draft") {
    // Each model round writes a new draft; text from an earlier round was its narration.
    const draft = event.round === state.draftRound ? state.draft + event.text : event.text;
    return { ...state, draft, draftRound: event.round };
  }
  if (event.type === "progress") {
    return { ...state, progress: event.message || null };
  }
  if (event.type === "recovered") {
    return { ...state, content: "", draft: "", progress: null, toolCalls: afterRestart(state.toolCalls) };
  }
  if (event.type !== "tool_progress") {
    return { ...state, toolCalls: applyBrowserEvent(state.toolCalls, event) };
  }
  return {
    ...state,
    toolCalls: state.toolCalls.map((call) =>
      call.id === event.id ? { ...call, progress: event.message } : call,
    ),
  };
}

/** The draft as shown: a questions block becomes its card once the turn ends, so it is cut. */
export function visibleDraft(draft: string): string {
  const at = draft.indexOf("```heym-clarify");
  return (at >= 0 ? draft.slice(0, at) : draft).trimEnd();
}

/**
 * Whether the thinking bubble shows under the messages. It stands in for the reply of a running
 * turn; once the reply is saved, only a queued message that is about to start keeps it, so the
 * turn's last moments before `done` (and the next-message suggestion that follows) show nothing.
 */
export function showsThinkingBubble(
  state: { isStreaming: boolean; replySaved: boolean },
  queuedCount: number,
): boolean {
  return state.isStreaming && (!state.replySaved || queuedCount > 0);
}
