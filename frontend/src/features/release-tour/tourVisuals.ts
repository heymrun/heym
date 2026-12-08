import type { Component } from "vue";

import ClarifyKnowledgeBasesTourVisual from "@/features/release-tour/components/visuals/ClarifyKnowledgeBasesTourVisual.vue";
import FallbackTourVisual from "@/features/release-tour/components/visuals/FallbackTourVisual.vue";
import HeymBoardReadsTourVisual from "@/features/release-tour/components/visuals/HeymBoardReadsTourVisual.vue";
import HistoryRerunBarTourVisual from "@/features/release-tour/components/visuals/HistoryRerunBarTourVisual.vue";
import McpOAuthLoginTourVisual from "@/features/release-tour/components/visuals/McpOAuthLoginTourVisual.vue";
import RunHistoryEncryptionTourVisual from "@/features/release-tour/components/visuals/RunHistoryEncryptionTourVisual.vue";

/** Maps a section's `tourVisual` key to the mock UI that demonstrates it. */
export const TOUR_VISUALS: Record<string, Component> = {
  "clarify-knowledge-bases": ClarifyKnowledgeBasesTourVisual,
  "history-rerun-bar": HistoryRerunBarTourVisual,
  "heym-board-reads": HeymBoardReadsTourVisual,
  "mcp-oauth-login": McpOAuthLoginTourVisual,
  "run-history-encryption": RunHistoryEncryptionTourVisual,
};

export function resolveTourVisual(key: string): Component {
  return TOUR_VISUALS[key] ?? FallbackTourVisual;
}
