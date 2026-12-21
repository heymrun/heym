import type { Component } from "vue";

import AssistantChangesTourVisual from "@/features/release-tour/components/visuals/AssistantChangesTourVisual.vue";
import ChatFilesAndPagesTourVisual from "@/features/release-tour/components/visuals/ChatFilesAndPagesTourVisual.vue";
import ChatRegenerateNextPromptTourVisual from "@/features/release-tour/components/visuals/ChatRegenerateNextPromptTourVisual.vue";
import ClarifyKnowledgeBasesTourVisual from "@/features/release-tour/components/visuals/ClarifyKnowledgeBasesTourVisual.vue";
import FallbackTourVisual from "@/features/release-tour/components/visuals/FallbackTourVisual.vue";
import PromptHistoryTourVisual from "@/features/release-tour/components/visuals/PromptHistoryTourVisual.vue";

/** Maps a section's `tourVisual` key to the mock UI that demonstrates it. */
export const TOUR_VISUALS: Record<string, Component> = {
  "assistant-changes": AssistantChangesTourVisual,
  "chat-files-and-pages": ChatFilesAndPagesTourVisual,
  "chat-regenerate-next-prompt": ChatRegenerateNextPromptTourVisual,
  "clarify-knowledge-bases": ClarifyKnowledgeBasesTourVisual,
  "prompt-history": PromptHistoryTourVisual,
};

export function resolveTourVisual(key: string): Component {
  return TOUR_VISUALS[key] ?? FallbackTourVisual;
}
