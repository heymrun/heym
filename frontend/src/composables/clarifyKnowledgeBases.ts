import { reactive } from "vue";

import type { ClarifyAnswer, ClarifyKnowledgeBase } from "@/types/clarify";

interface ClarifyKnowledgeBases {
  pending: ReadonlyMap<string, symbol>;
  errors: Readonly<Record<string, string>>;
  clear: (answer: ClarifyAnswer) => void;
  check: (answer: ClarifyAnswer, id: string) => Promise<void>;
}

/** Recheck access for choices from a model response or an older chat message. */
export function useClarifyKnowledgeBases(
  getStore: (id: string) => Promise<ClarifyKnowledgeBase>,
): ClarifyKnowledgeBases {
  const pending = reactive(new Map<string, symbol>());
  const errors = reactive<Record<string, string>>({});

  function clear(answer: ClarifyAnswer): void {
    pending.delete(answer.id);
    delete errors[answer.id];
    delete answer.knowledgeBase;
  }

  async function check(answer: ClarifyAnswer, id: string): Promise<void> {
    const request = Symbol();
    pending.set(answer.id, request);
    try {
      const store = await getStore(id);
      if (store.id !== id) throw new Error("Unexpected vector store ID");
      if (pending.get(answer.id) === request) {
        answer.knowledgeBase = { id: store.id, name: store.name };
      }
    } catch {
      if (pending.get(answer.id) === request) {
        answer.selected = [];
        errors[answer.id] = "This knowledge base is unavailable. Choose another option or try again.";
      }
    } finally {
      if (pending.get(answer.id) === request) pending.delete(answer.id);
    }
  }

  return { pending, errors, clear, check };
}
