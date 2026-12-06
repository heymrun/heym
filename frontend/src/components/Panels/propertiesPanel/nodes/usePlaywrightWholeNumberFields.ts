import type { Ref } from "vue";

import type { PlaywrightStep, WorkflowNode } from "@/types/workflow";
import { useIndexedWholeNumberSetting, useWholeNumberSetting } from "../wholeNumberSetting";

export type PlaywrightStepListKey = "playwrightSteps" | "playwrightAuthFallbackSteps";

export const PLAYWRIGHT_TIMEOUT_MIN_MS = 5000;
export const PLAYWRIGHT_TIMEOUT_MAX_MS = 120000;
export const PLAYWRIGHT_AI_STEP_TIMEOUT_MIN_MS = 5000;
export const PLAYWRIGHT_AI_STEP_TIMEOUT_MAX_MS = 300000;
export const PLAYWRIGHT_AUTH_CHECK_TIMEOUT_MIN_MS = 1;

export interface UsePlaywrightWholeNumberFieldsOptions {
  selectedNode: Ref<WorkflowNode | null | undefined>;
  updateNodeData: (key: string, value: unknown) => void;
  updatePlaywrightStep: (
    stepListKey: PlaywrightStepListKey,
    index: number,
    field: keyof PlaywrightStep,
    value: number | undefined,
  ) => void;
  movePlaywrightStepUp: (stepListKey: PlaywrightStepListKey, index: number) => void;
  movePlaywrightStepDown: (stepListKey: PlaywrightStepListKey, index: number) => void;
  removePlaywrightStep: (stepListKey: PlaywrightStepListKey, index: number) => void;
}

export interface UsePlaywrightWholeNumberFieldsResult {
  authCheckTimeoutDraft: Ref<string>;
  authCheckTimeoutError: Ref<string | null>;
  handleAuthCheckTimeoutInput: (raw: string) => void;
  handleAuthCheckTimeoutBlur: () => void;
  handleAuthCheckTimeoutFocus: () => void;
  playwrightTimeoutDraft: Ref<string>;
  playwrightTimeoutError: Ref<string | null>;
  handlePlaywrightTimeoutInput: (raw: string) => void;
  handlePlaywrightTimeoutBlur: () => void;
  handlePlaywrightTimeoutFocus: () => void;
  getAiStepTimeoutDraft: (stepListKey: PlaywrightStepListKey, index: number) => string;
  getAiStepTimeoutError: (stepListKey: PlaywrightStepListKey, index: number) => string | null;
  handleAiStepTimeoutInput: (stepListKey: PlaywrightStepListKey, index: number, raw: string) => void;
  handleAiStepTimeoutBlur: (stepListKey: PlaywrightStepListKey, index: number) => void;
  handleAiStepTimeoutFocus: (stepListKey: PlaywrightStepListKey, index: number) => void;
  moveStepUp: (stepListKey: PlaywrightStepListKey, index: number) => void;
  moveStepDown: (stepListKey: PlaywrightStepListKey, index: number) => void;
  removeStep: (stepListKey: PlaywrightStepListKey, index: number) => void;
}

/**
 * Manages whole-number input state and validation for Playwright node timeouts:
 * `playwrightAuthCheckTimeout`, `playwrightTimeout`, and per-step `aiStepTimeout`
 * across both `playwrightSteps` and `playwrightAuthFallbackSteps`.
 */
export function usePlaywrightWholeNumberFields(
  options: UsePlaywrightWholeNumberFieldsOptions,
): UsePlaywrightWholeNumberFieldsResult {
  const {
    draft: authCheckTimeoutDraft,
    error: authCheckTimeoutError,
    handleInput: handleAuthCheckTimeoutInput,
    handleBlur: handleAuthCheckTimeoutBlur,
    handleFocus: handleAuthCheckTimeoutFocus,
  } = useWholeNumberSetting<number>({
    selectedNode: options.selectedNode,
    updateNodeData: options.updateNodeData,
    fieldKey: "playwrightAuthCheckTimeout",
    min: PLAYWRIGHT_AUTH_CHECK_TIMEOUT_MIN_MS,
    allowEmpty: false,
    defaultValue: 5000,
    fieldName: "Auth check timeout",
  });

  const {
    draft: playwrightTimeoutDraft,
    error: playwrightTimeoutError,
    handleInput: handlePlaywrightTimeoutInput,
    handleBlur: handlePlaywrightTimeoutBlur,
    handleFocus: handlePlaywrightTimeoutFocus,
  } = useWholeNumberSetting<number>({
    selectedNode: options.selectedNode,
    updateNodeData: options.updateNodeData,
    fieldKey: "playwrightTimeout",
    min: PLAYWRIGHT_TIMEOUT_MIN_MS,
    max: PLAYWRIGHT_TIMEOUT_MAX_MS,
    allowEmpty: false,
    defaultValue: 30000,
    fieldName: "Timeout",
  });

  const createAiStepTimeoutSetting = (stepListKey: PlaywrightStepListKey) =>
    useIndexedWholeNumberSetting<number | undefined, PlaywrightStep>({
      nodeId: () => options.selectedNode.value?.id,
      getItems: () =>
        (options.selectedNode.value?.data?.[stepListKey] as PlaywrightStep[] | undefined) ?? [],
      getItemValue: (step) => step.aiStepTimeout,
      updateItemValue: (index, value) => {
        options.updatePlaywrightStep(stepListKey, index, "aiStepTimeout", value);
      },
      min: PLAYWRIGHT_AI_STEP_TIMEOUT_MIN_MS,
      max: PLAYWRIGHT_AI_STEP_TIMEOUT_MAX_MS,
      allowEmpty: false,
      defaultValue: 30000,
      fieldName: "Timeout",
    });

  const aiStepTimeoutByList: Record<
    PlaywrightStepListKey,
    ReturnType<typeof createAiStepTimeoutSetting>
  > = {
    playwrightSteps: createAiStepTimeoutSetting("playwrightSteps"),
    playwrightAuthFallbackSteps: createAiStepTimeoutSetting("playwrightAuthFallbackSteps"),
  };

  function getAiStepTimeoutDraft(stepListKey: PlaywrightStepListKey, index: number): string {
    return aiStepTimeoutByList[stepListKey].getDraft(index);
  }

  function getAiStepTimeoutError(
    stepListKey: PlaywrightStepListKey,
    index: number,
  ): string | null {
    return aiStepTimeoutByList[stepListKey].getError(index);
  }

  function handleAiStepTimeoutInput(
    stepListKey: PlaywrightStepListKey,
    index: number,
    raw: string,
  ): void {
    aiStepTimeoutByList[stepListKey].handleInput(index, raw);
  }

  function handleAiStepTimeoutBlur(stepListKey: PlaywrightStepListKey, index: number): void {
    aiStepTimeoutByList[stepListKey].handleBlur(index);
  }

  function handleAiStepTimeoutFocus(stepListKey: PlaywrightStepListKey, index: number): void {
    aiStepTimeoutByList[stepListKey].handleFocus(index);
  }

  function moveStepUp(stepListKey: PlaywrightStepListKey, index: number): void {
    if (index <= 0) return;
    aiStepTimeoutByList[stepListKey].moveItem(index, index - 1, () => {
      options.movePlaywrightStepUp(stepListKey, index);
    });
  }

  function moveStepDown(stepListKey: PlaywrightStepListKey, index: number): void {
    const steps =
      (options.selectedNode.value?.data?.[stepListKey] as PlaywrightStep[] | undefined) ?? [];
    if (index >= steps.length - 1) return;
    aiStepTimeoutByList[stepListKey].moveItem(index, index + 1, () => {
      options.movePlaywrightStepDown(stepListKey, index);
    });
  }

  function removeStep(stepListKey: PlaywrightStepListKey, index: number): void {
    aiStepTimeoutByList[stepListKey].removeItem(index, () => {
      options.removePlaywrightStep(stepListKey, index);
    });
  }

  return {
    authCheckTimeoutDraft,
    authCheckTimeoutError,
    handleAuthCheckTimeoutInput,
    handleAuthCheckTimeoutBlur,
    handleAuthCheckTimeoutFocus,
    playwrightTimeoutDraft,
    playwrightTimeoutError,
    handlePlaywrightTimeoutInput,
    handlePlaywrightTimeoutBlur,
    handlePlaywrightTimeoutFocus,
    getAiStepTimeoutDraft,
    getAiStepTimeoutError,
    handleAiStepTimeoutInput,
    handleAiStepTimeoutBlur,
    handleAiStepTimeoutFocus,
    moveStepUp,
    moveStepDown,
    removeStep,
  };
}
