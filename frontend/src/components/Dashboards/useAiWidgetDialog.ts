import { ref, type Ref } from "vue";
import axios from "axios";

import type { DashboardWidget } from "@/types/dashboard";

import { dashboardApi } from "@/services/api";
import { useDashboardStore } from "@/stores/dashboard";
import { playSuccessSound } from "@/utils/audio";

export interface AiWidgetDialogPayload {
  prompt: string;
  credentialId: string;
  model: string;
}

export interface AiWidgetDialogController {
  showGenerate: Ref<boolean>;
  generateBusy: Ref<boolean>;
  generateError: Ref<string | null>;
  openGenerate: () => void;
  closeGenerate: () => void;
  handleGenerate: (payload: AiWidgetDialogPayload) => Promise<void>;
  refineWidget: Ref<DashboardWidget | null>;
  refineBusy: Ref<boolean>;
  refineError: Ref<string | null>;
  openRefine: (widget: DashboardWidget) => void;
  closeRefine: () => void;
  handleRefine: (payload: AiWidgetDialogPayload) => Promise<void>;
}

function readAxiosErrorDetail(error: unknown, fallback: string): string {
  if (axios.isAxiosError(error) && typeof error.response?.data?.detail === "string") {
    const detail = error.response.data.detail.trim();
    if (detail) return detail;
  }
  if (error instanceof Error && error.message.trim()) {
    return error.message;
  }
  return fallback;
}

/**
 * Manages the Generate and Fine-tune AI widget dialogs independently.
 *
 * Each dialog tracks its own session counter so closing a dialog during an
 * in-flight request immediately resets busy/error for the next open, and the
 * abandoned request cannot overwrite the new dialog's state when it settles.
 */
export function useAiWidgetDialog(
  offerFromRefine: (widget: DashboardWidget) => void,
): AiWidgetDialogController {
  const dashboardStore = useDashboardStore();

  const showGenerate = ref(false);
  const generateBusy = ref(false);
  const generateError = ref<string | null>(null);
  let generateSession = 0;

  const refineWidget = ref<DashboardWidget | null>(null);
  const refineBusy = ref(false);
  const refineError = ref<string | null>(null);
  let refineSession = 0;

  function openGenerate(): void {
    generateSession += 1;
    generateBusy.value = false;
    generateError.value = null;
    showGenerate.value = true;
  }

  function closeGenerate(): void {
    generateSession += 1;
    generateBusy.value = false;
    generateError.value = null;
    showGenerate.value = false;
  }

  async function handleGenerate(payload: AiWidgetDialogPayload): Promise<void> {
    const dashboard = dashboardStore.activeDashboard;
    if (!dashboard) return;
    const session = generateSession;
    generateBusy.value = true;
    generateError.value = null;
    try {
      const widget = await dashboardApi.aiGenerateWidget(
        dashboard.id,
        payload.prompt,
        payload.credentialId,
        payload.model,
      );
      dashboardStore.addWidget(widget);
      if (session === generateSession) {
        showGenerate.value = false;
      }
      playSuccessSound();
    } catch (error: unknown) {
      if (session === generateSession) {
        generateError.value = readAxiosErrorDetail(error, "Failed to generate widget");
      }
    } finally {
      if (session === generateSession) {
        generateBusy.value = false;
      }
    }
  }

  function openRefine(widget: DashboardWidget): void {
    refineSession += 1;
    refineBusy.value = false;
    refineError.value = null;
    refineWidget.value = widget;
  }

  function closeRefine(): void {
    refineSession += 1;
    refineBusy.value = false;
    refineError.value = null;
    refineWidget.value = null;
  }

  async function handleRefine(payload: AiWidgetDialogPayload): Promise<void> {
    const target = refineWidget.value;
    if (!target) return;
    const session = refineSession;
    refineBusy.value = true;
    refineError.value = null;
    try {
      const updated = await dashboardApi.aiRefineWidget(
        target.id,
        payload.prompt,
        payload.credentialId,
        payload.model,
      );
      dashboardStore.replaceWidget(updated);
      offerFromRefine(updated);
      if (session === refineSession) {
        refineWidget.value = null;
      }
      playSuccessSound();
    } catch (error: unknown) {
      if (session === refineSession) {
        refineError.value = readAxiosErrorDetail(error, "Failed to fine-tune widget");
      }
    } finally {
      if (session === refineSession) {
        refineBusy.value = false;
      }
    }
  }

  return {
    showGenerate,
    generateBusy,
    generateError,
    openGenerate,
    closeGenerate,
    handleGenerate,
    refineWidget,
    refineBusy,
    refineError,
    openRefine,
    closeRefine,
    handleRefine,
  };
}
