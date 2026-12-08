import type { Message } from "@/types/chat";

/** A questions block the user answers in a card, not in the message field. */
const CLARIFY_FENCE = "```heym-clarify";

/**
 * The grey text after what the user typed: the rest of the suggestion while the typed text
 * starts it (case ignored), nothing once it differs.
 */
export function ghostSuffix(input: string, suggestion: string | null): string {
  if (!suggestion) return "";
  if (input.length >= suggestion.length) return "";
  if (!suggestion.toLocaleLowerCase().startsWith(input.toLocaleLowerCase())) return "";
  return suggestion.slice(input.length);
}

/** The message field after Tab: what the user typed, then the rest of the suggestion. */
export function acceptSuggestion(input: string, suggestion: string | null): string {
  return input + ghostSuffix(input, suggestion);
}

/** The reply a suggestion would follow: the last message, a finished answer with text. */
export function suggestionTarget(messages: readonly Message[]): Message | null {
  const last = messages[messages.length - 1];
  if (!last || last.role !== "assistant") return null;
  const text = last.content.replace(/<!--[\s\S]*?-->/g, "").trim();
  if (!text || last.content.includes(CLARIFY_FENCE)) return null;
  return last;
}

/** Whether a key press should take the suggestion: Tab alone, outside an IME composition. */
export function isAcceptKey(event: KeyboardEvent): boolean {
  return (
    event.key === "Tab" &&
    !event.shiftKey &&
    !event.altKey &&
    !event.ctrlKey &&
    !event.metaKey &&
    !event.isComposing
  );
}
