import { ref, watch, type Ref } from "vue";

import type { WorkflowNode } from "@/types/workflow";
import { validateWholeNumber } from "../wholeNumberSetting";

export interface TriggerPollIntervalValidation {
  isValid: boolean;
  value: number | null;
  error: string | null;
}

/**
 * Validates trigger poll interval in minutes.
 * Rejects empty values, decimals, zero, negative numbers, and non-numeric strings.
 * Only positive integers (>= 1) are valid.
 */
export function validatePollIntervalInput(raw: string): TriggerPollIntervalValidation {
  return validateWholeNumber(raw, {
    min: 1,
    fieldName: "Poll interval",
  });
}

export interface UseTriggerPollIntervalResult {
  pollIntervalDraft: Ref<string>;
  pollIntervalError: Ref<string | null>;
  handlePollIntervalInput: (raw: string) => void;
}

/**
 * Shared helper for trigger polling interval input management across trigger node properties.
 * Preserves the in-progress draft while typing, rejects invalid input without overwriting
 * stored values or falling back to 1, and saves only validated positive integers.
 */
export function useTriggerPollInterval(
  selectedNode: Ref<WorkflowNode | null | undefined>,
  updateNodeData: (key: string, value: unknown) => void,
  defaultInterval = 1,
): UseTriggerPollIntervalResult {
  const pollIntervalDraft = ref<string>("");
  const pollIntervalError = ref<string | null>(null);

  watch(
    [
      () => selectedNode.value?.id,
      () => selectedNode.value?.data?.pollIntervalMinutes,
    ],
    ([newId, newMinutes], [oldId, oldMinutes]) => {
      if (newId !== oldId) {
        pollIntervalDraft.value = String(newMinutes ?? defaultInterval);
        const validation = validatePollIntervalInput(pollIntervalDraft.value);
        pollIntervalError.value = validation.isValid ? null : validation.error;
        return;
      }

      if (
        newMinutes !== oldMinutes &&
        pollIntervalDraft.value !== String(newMinutes ?? defaultInterval) &&
        !pollIntervalError.value
      ) {
        pollIntervalDraft.value = String(newMinutes ?? defaultInterval);
      }
    },
    { immediate: true },
  );

  function handlePollIntervalInput(raw: string): void {
    pollIntervalDraft.value = raw;
    const validation = validatePollIntervalInput(raw);

    if (!validation.isValid || validation.value === null) {
      pollIntervalError.value = validation.error;
      return;
    }

    pollIntervalError.value = null;
    updateNodeData("pollIntervalMinutes", validation.value);
  }

  return {
    pollIntervalDraft,
    pollIntervalError,
    handlePollIntervalInput,
  };
}
