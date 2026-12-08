import { computed, onScopeDispose, ref, watch } from "vue";

import type { ComputedRef, Ref } from "vue";
import type { Message } from "@/types/chat";

import { acceptSuggestion, ghostSuffix, isAcceptKey, suggestionTarget } from "@/lib/nextPrompt";

interface NextPromptOptions {
  conversationId: Ref<string>;
  messages: Ref<readonly Message[]>;
  /** True while a reply streams; nothing is offered until it ends. */
  streaming: Ref<boolean>;
  /** True when no suggestion fits now: an error, queued messages, a dialog open. */
  blocked: Ref<boolean>;
  input: Ref<string>;
  credentialId: Ref<string>;
  model: Ref<string>;
  suggest: (
    conversationId: string,
    credentialId: string,
    model: string,
    signal: AbortSignal,
  ) => Promise<{ suggestion: string | null; message_id: string | null }>;
}

interface NextPromptSuggestion {
  suggestion: Ref<string | null>;
  /** The grey text after what the user typed. */
  ghost: ComputedRef<string>;
  /** Handles Tab and Escape while a suggestion shows; true when it took the key. */
  onKeydown: (event: KeyboardEvent) => boolean;
  accept: () => void;
  dismiss: () => void;
  /** The user stopped the reply: offer nothing for it. */
  skipNext: () => void;
}

/**
 * The next message the composer offers for the latest reply: once a reply finishes, and when
 * a chat opens on a reply that finished while nobody watched. Heym keeps the answer on the
 * reply, so a kept suggestion shows at once; an answer for another reply is dropped.
 */
export function useNextPromptSuggestion(options: NextPromptOptions): NextPromptSuggestion {
  const suggestion = ref<string | null>(null);
  let controller: AbortController | null = null;
  // The reply (and version) a suggestion was last offered for; each is offered once.
  let offeredKey: string | null = null;
  let skip = false;

  const ghost = computed((): string => ghostSuffix(options.input.value, suggestion.value));
  const target = computed((): Message | null => suggestionTarget(options.messages.value));
  const replyKey = computed((): string | null =>
    target.value ? `${options.conversationId.value}:${target.value.id}:${target.value.version ?? 1}` : null,
  );

  function clear(): void {
    controller?.abort();
    controller = null;
    suggestion.value = null;
  }

  async function request(key: string): Promise<void> {
    const conversationId = options.conversationId.value;
    const credentialId = options.credentialId.value;
    const model = options.model.value;
    if (options.input.value.trim()) return;
    const mine = new AbortController();
    controller = mine;
    try {
      const answer = await options.suggest(conversationId, credentialId, model, mine.signal);
      if (controller !== mine || replyKey.value !== key) return;
      if (options.streaming.value || options.blocked.value) return;
      if (target.value?.id !== answer.message_id) return;
      suggestion.value = answer.suggestion?.trim() || null;
    } catch {
      // A suggestion is optional; the composer works the same without one.
    } finally {
      if (controller === mine) controller = null;
    }
  }

  function offer(): void {
    const key = replyKey.value;
    const reply = target.value;
    if (!key || !reply || key === offeredKey) return;
    const kept = typeof reply.next_prompt === "string";
    // A chat opened before its model is chosen asks once the model is there.
    if (!kept && !skip && (!options.credentialId.value || !options.model.value)) return;
    offeredKey = key;
    clear();
    if (skip) {
      skip = false;
      return;
    }
    // Kept on the reply by Heym: "" means it had no likely follow-up.
    if (kept) {
      suggestion.value = reply.next_prompt?.trim() || null;
      return;
    }
    void request(key);
  }

  watch(options.streaming, (now) => {
    if (now) skip = false;
  });
  watch(
    [replyKey, options.streaming, options.blocked, options.credentialId, options.model],
    () => {
      if (options.streaming.value || options.blocked.value || !replyKey.value) {
        clear();
        return;
      }
      offer();
    },
    { immediate: true },
  );
  watch(options.conversationId, () => {
    skip = false;
  });
  onScopeDispose(clear);

  function accept(): void {
    if (!ghost.value) return;
    options.input.value = acceptSuggestion(options.input.value, suggestion.value);
    suggestion.value = null;
  }

  function dismiss(): void {
    clear();
  }

  function onKeydown(event: KeyboardEvent): boolean {
    if (!ghost.value) return false;
    if (isAcceptKey(event)) {
      event.preventDefault();
      accept();
      return true;
    }
    if (event.key === "Escape" && !event.isComposing) {
      event.preventDefault();
      event.stopPropagation();
      dismiss();
      return true;
    }
    return false;
  }

  return {
    suggestion,
    ghost,
    onKeydown,
    accept,
    dismiss,
    skipNext: () => {
      skip = true;
    },
  };
}
