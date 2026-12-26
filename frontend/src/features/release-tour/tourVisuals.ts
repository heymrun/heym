import type { Component } from "vue";

import ApprovalStepTourVisual from "@/features/release-tour/components/visuals/ApprovalStepTourVisual.vue";
import AssistantChangesTourVisual from "@/features/release-tour/components/visuals/AssistantChangesTourVisual.vue";
import AssistantFilesTourVisual from "@/features/release-tour/components/visuals/AssistantFilesTourVisual.vue";
import ChatBrowseWebTourVisual from "@/features/release-tour/components/visuals/ChatBrowseWebTourVisual.vue";
import FallbackTourVisual from "@/features/release-tour/components/visuals/FallbackTourVisual.vue";
import GoogleAgentPlatformTourVisual from "@/features/release-tour/components/visuals/GoogleAgentPlatformTourVisual.vue";

/** Maps a section's `tourVisual` key to the mock UI that demonstrates it. */
export const TOUR_VISUALS: Record<string, Component> = {
  "approval-step": ApprovalStepTourVisual,
  "assistant-changes": AssistantChangesTourVisual,
  "assistant-files": AssistantFilesTourVisual,
  "chat-browse-web": ChatBrowseWebTourVisual,
  "google-agent-platform": GoogleAgentPlatformTourVisual,
};

export function resolveTourVisual(key: string): Component {
  return TOUR_VISUALS[key] ?? FallbackTourVisual;
}
