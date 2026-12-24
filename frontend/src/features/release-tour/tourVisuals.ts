import type { Component } from "vue";

import AssistantChangesTourVisual from "@/features/release-tour/components/visuals/AssistantChangesTourVisual.vue";
import AssistantFilesTourVisual from "@/features/release-tour/components/visuals/AssistantFilesTourVisual.vue";
import ChatBrowseWebTourVisual from "@/features/release-tour/components/visuals/ChatBrowseWebTourVisual.vue";
import ChatRegenerateNextPromptTourVisual from "@/features/release-tour/components/visuals/ChatRegenerateNextPromptTourVisual.vue";
import FallbackTourVisual from "@/features/release-tour/components/visuals/FallbackTourVisual.vue";
import PromptHistoryTourVisual from "@/features/release-tour/components/visuals/PromptHistoryTourVisual.vue";

/** Maps a section's `tourVisual` key to the mock UI that demonstrates it. */
export const TOUR_VISUALS: Record<string, Component> = {
  "assistant-changes": AssistantChangesTourVisual,
  "assistant-files": AssistantFilesTourVisual,
  "chat-browse-web": ChatBrowseWebTourVisual,
  "chat-regenerate-next-prompt": ChatRegenerateNextPromptTourVisual,
  "prompt-history": PromptHistoryTourVisual,
};

export function resolveTourVisual(key: string): Component {
  return TOUR_VISUALS[key] ?? FallbackTourVisual;
}
