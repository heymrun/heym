import type { Component } from "vue";

import ChatCleanupTourVisual from "@/features/release-tour/components/visuals/ChatCleanupTourVisual.vue";
import ChatFilesAndPagesTourVisual from "@/features/release-tour/components/visuals/ChatFilesAndPagesTourVisual.vue";
import ChatRegenerateNextPromptTourVisual from "@/features/release-tour/components/visuals/ChatRegenerateNextPromptTourVisual.vue";
import ClarifyKnowledgeBasesTourVisual from "@/features/release-tour/components/visuals/ClarifyKnowledgeBasesTourVisual.vue";
import FallbackTourVisual from "@/features/release-tour/components/visuals/FallbackTourVisual.vue";
import McpOAuthLoginTourVisual from "@/features/release-tour/components/visuals/McpOAuthLoginTourVisual.vue";

/** Maps a section's `tourVisual` key to the mock UI that demonstrates it. */
export const TOUR_VISUALS: Record<string, Component> = {
  "chat-cleanup": ChatCleanupTourVisual,
  "chat-files-and-pages": ChatFilesAndPagesTourVisual,
  "chat-regenerate-next-prompt": ChatRegenerateNextPromptTourVisual,
  "clarify-knowledge-bases": ClarifyKnowledgeBasesTourVisual,
  "mcp-oauth-login": McpOAuthLoginTourVisual,
};

export function resolveTourVisual(key: string): Component {
  return TOUR_VISUALS[key] ?? FallbackTourVisual;
}
