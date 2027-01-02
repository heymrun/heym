import type { Component } from "vue";

import ApprovalStepTourVisual from "@/features/release-tour/components/visuals/ApprovalStepTourVisual.vue";
import AssistantFilesTourVisual from "@/features/release-tour/components/visuals/AssistantFilesTourVisual.vue";
import ChatBrowseWebTourVisual from "@/features/release-tour/components/visuals/ChatBrowseWebTourVisual.vue";
import ChatOneTimeJobsTourVisual from "@/features/release-tour/components/visuals/ChatOneTimeJobsTourVisual.vue";
import FallbackTourVisual from "@/features/release-tour/components/visuals/FallbackTourVisual.vue";
import GoogleAgentPlatformTourVisual from "@/features/release-tour/components/visuals/GoogleAgentPlatformTourVisual.vue";

/** Maps a section's `tourVisual` key to the mock UI that demonstrates it. */
export const TOUR_VISUALS: Record<string, Component> = {
  "approval-step": ApprovalStepTourVisual,
  "assistant-files": AssistantFilesTourVisual,
  "chat-browse-web": ChatBrowseWebTourVisual,
  "chat-one-time-jobs": ChatOneTimeJobsTourVisual,
  "google-agent-platform": GoogleAgentPlatformTourVisual,
};

export function resolveTourVisual(key: string): Component {
  return TOUR_VISUALS[key] ?? FallbackTourVisual;
}
