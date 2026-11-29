import { ref, watch, type Ref } from "vue";

import type { WorkflowNode } from "@/types/workflow";

export interface RetrySettingValidation {
  isValid: boolean;
  value: number | null;
  error: string | null;
}

export const RETRY_ATTEMPTS_MIN = 1;
export const RETRY_ATTEMPTS_MAX = 10;
export const RETRY_ATTEMPTS_DEFAULT = 3;

export const RETRY_WAIT_MIN = 1;
export const RETRY_WAIT_MAX = 60;
export const RETRY_WAIT_DEFAULT = 5;

/**
 * Validates a retry setting integer field against a minimum and maximum range.
 * Rejects empty/whitespace input, decimals, negative numbers, scientific notation, and non-numeric strings.
 * Only positive integers in [min, max] are valid.
 */
export function validateRetrySetting(
  raw: string,
  min: number,
  max: number,
  fieldName: string,
): RetrySettingValidation {
  const trimmed = raw.trim();
  if (trimmed === "") {
    return {
      isValid: false,
      value: null,
      error: `${fieldName} must be a whole number from ${min} to ${max}`,
    };
  }

  if (!/^\+?\d+$/.test(trimmed)) {
    return {
      isValid: false,
      value: null,
      error: `${fieldName} must be a whole number from ${min} to ${max}`,
    };
  }

  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed) || !Number.isInteger(parsed) || parsed < min || parsed > max) {
    return {
      isValid: false,
      value: null,
      error: `${fieldName} must be a whole number from ${min} to ${max}`,
    };
  }

  return {
    isValid: true,
    value: parsed,
    error: null,
  };
}

export interface UseNodeRetrySettingsResult {
  attemptsDraft: Ref<string>;
  attemptsError: Ref<string | null>;
  waitDraft: Ref<string>;
  waitError: Ref<string | null>;
  handleAttemptsInput: (raw: string) => void;
  handleAttemptsBlur: () => void;
  handleWaitInput: (raw: string) => void;
  handleWaitBlur: () => void;
}

/**
 * Composable for node error handling retry settings (attempts and wait duration).
 * Preserves in-progress drafts, rejects invalid input without corrupting stored values,
 * displays inline errors, and restores the last valid value on blur.
 */
export function useNodeRetrySettings(
  selectedNode: Ref<WorkflowNode | null | undefined>,
  updateNodeData: (key: string, value: unknown) => void,
): UseNodeRetrySettingsResult {
  const attemptsDraft = ref<string>(String(RETRY_ATTEMPTS_DEFAULT));
  const attemptsError = ref<string | null>(null);
  const waitDraft = ref<string>(String(RETRY_WAIT_DEFAULT));
  const waitError = ref<string | null>(null);

  watch(
    [
      () => selectedNode.value?.id,
      () => selectedNode.value?.data?.retryMaxAttempts,
      () => selectedNode.value?.data?.retryWaitSeconds,
    ],
    ([newId, newAttempts, newWait], [oldId, oldAttempts, oldWait]) => {
      if (newId !== oldId) {
        attemptsDraft.value = String(newAttempts ?? RETRY_ATTEMPTS_DEFAULT);
        const attemptsVal = validateRetrySetting(
          attemptsDraft.value,
          RETRY_ATTEMPTS_MIN,
          RETRY_ATTEMPTS_MAX,
          "Max attempts",
        );
        attemptsError.value = attemptsVal.isValid ? null : attemptsVal.error;

        waitDraft.value = String(newWait ?? RETRY_WAIT_DEFAULT);
        const waitVal = validateRetrySetting(
          waitDraft.value,
          RETRY_WAIT_MIN,
          RETRY_WAIT_MAX,
          "Wait",
        );
        waitError.value = waitVal.isValid ? null : waitVal.error;
        return;
      }

      if (
        newAttempts !== oldAttempts &&
        !attemptsError.value &&
        attemptsDraft.value !== String(newAttempts ?? RETRY_ATTEMPTS_DEFAULT)
      ) {
        attemptsDraft.value = String(newAttempts ?? RETRY_ATTEMPTS_DEFAULT);
      }

      if (
        newWait !== oldWait &&
        !waitError.value &&
        waitDraft.value !== String(newWait ?? RETRY_WAIT_DEFAULT)
      ) {
        waitDraft.value = String(newWait ?? RETRY_WAIT_DEFAULT);
      }
    },
    { immediate: true, flush: "sync" },
  );

  function handleAttemptsInput(raw: string): void {
    attemptsDraft.value = raw;
    const validation = validateRetrySetting(
      raw,
      RETRY_ATTEMPTS_MIN,
      RETRY_ATTEMPTS_MAX,
      "Max attempts",
    );
    if (!validation.isValid || validation.value === null) {
      attemptsError.value = validation.error;
      return;
    }
    attemptsError.value = null;
    updateNodeData("retryMaxAttempts", validation.value);
  }

  function handleAttemptsBlur(): void {
    const lastValid = selectedNode.value?.data?.retryMaxAttempts ?? RETRY_ATTEMPTS_DEFAULT;
    const lastValidStr = String(lastValid);
    const lastValidVal = validateRetrySetting(
      lastValidStr,
      RETRY_ATTEMPTS_MIN,
      RETRY_ATTEMPTS_MAX,
      "Max attempts",
    );
    const currentValidation = validateRetrySetting(
      attemptsDraft.value,
      RETRY_ATTEMPTS_MIN,
      RETRY_ATTEMPTS_MAX,
      "Max attempts",
    );
    if (!currentValidation.isValid) {
      attemptsDraft.value = lastValidStr;
      attemptsError.value = lastValidVal.isValid ? null : lastValidVal.error;
    }
  }

  function handleWaitInput(raw: string): void {
    waitDraft.value = raw;
    const validation = validateRetrySetting(
      raw,
      RETRY_WAIT_MIN,
      RETRY_WAIT_MAX,
      "Wait",
    );
    if (!validation.isValid || validation.value === null) {
      waitError.value = validation.error;
      return;
    }
    waitError.value = null;
    updateNodeData("retryWaitSeconds", validation.value);
  }

  function handleWaitBlur(): void {
    const lastValid = selectedNode.value?.data?.retryWaitSeconds ?? RETRY_WAIT_DEFAULT;
    const lastValidStr = String(lastValid);
    const lastValidVal = validateRetrySetting(
      lastValidStr,
      RETRY_WAIT_MIN,
      RETRY_WAIT_MAX,
      "Wait",
    );
    const currentValidation = validateRetrySetting(
      waitDraft.value,
      RETRY_WAIT_MIN,
      RETRY_WAIT_MAX,
      "Wait",
    );
    if (!currentValidation.isValid) {
      waitDraft.value = lastValidStr;
      waitError.value = lastValidVal.isValid ? null : lastValidVal.error;
    }
  }

  return {
    attemptsDraft,
    attemptsError,
    waitDraft,
    waitError,
    handleAttemptsInput,
    handleAttemptsBlur,
    handleWaitInput,
    handleWaitBlur,
  };
}
