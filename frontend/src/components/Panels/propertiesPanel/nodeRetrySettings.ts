import { ref, watch, type Ref } from "vue";

import type { WorkflowNode } from "@/types/workflow";
import { validateWholeNumber } from "./wholeNumberSetting";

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
  return validateWholeNumber(raw, { min, max, fieldName });
}

export interface UseNodeRetrySettingsResult {
  attemptsDraft: Ref<string>;
  attemptsError: Ref<string | null>;
  waitDraft: Ref<string>;
  waitError: Ref<string | null>;
  handleAttemptsInput: (raw: string) => void;
  handleAttemptsBlur: () => void;
  handleAttemptsFocus: () => void;
  handleWaitInput: (raw: string) => void;
  handleWaitBlur: () => void;
  handleWaitFocus: () => void;
}

/**
 * Composable for node error handling retry settings (attempts and wait duration).
 * Writes validated values to node data while typing, reverts node data to focused baseline
 * values when invalid input is entered, displays inline errors, and restores the baseline on blur.
 */
export function useNodeRetrySettings(
  selectedNode: Ref<WorkflowNode | null | undefined>,
  updateNodeData: (key: string, value: unknown) => void,
): UseNodeRetrySettingsResult {
  const attemptsDraft = ref<string>(String(RETRY_ATTEMPTS_DEFAULT));
  const attemptsError = ref<string | null>(null);
  const waitDraft = ref<string>(String(RETRY_WAIT_DEFAULT));
  const waitError = ref<string | null>(null);

  let attemptsBaseline: number =
    selectedNode.value?.data?.retryMaxAttempts ?? RETRY_ATTEMPTS_DEFAULT;
  let waitBaseline: number =
    selectedNode.value?.data?.retryWaitSeconds ?? RETRY_WAIT_DEFAULT;
  let isInternalUpdate = false;

  watch(
    [
      () => selectedNode.value?.id,
      () => selectedNode.value?.data?.retryMaxAttempts,
      () => selectedNode.value?.data?.retryWaitSeconds,
    ],
    ([newId, newAttempts, newWait], [oldId, oldAttempts, oldWait]) => {
      if (newId !== oldId) {
        attemptsBaseline = newAttempts ?? RETRY_ATTEMPTS_DEFAULT;
        attemptsDraft.value = String(attemptsBaseline);
        const attemptsVal = validateRetrySetting(
          attemptsDraft.value,
          RETRY_ATTEMPTS_MIN,
          RETRY_ATTEMPTS_MAX,
          "Max attempts",
        );
        attemptsError.value = attemptsVal.isValid ? null : attemptsVal.error;

        waitBaseline = newWait ?? RETRY_WAIT_DEFAULT;
        waitDraft.value = String(waitBaseline);
        const waitVal = validateRetrySetting(
          waitDraft.value,
          RETRY_WAIT_MIN,
          RETRY_WAIT_MAX,
          "Wait",
        );
        waitError.value = waitVal.isValid ? null : waitVal.error;
        return;
      }

      if (isInternalUpdate) {
        return;
      }

      if (newAttempts !== oldAttempts) {
        attemptsBaseline = newAttempts ?? RETRY_ATTEMPTS_DEFAULT;
        if (attemptsDraft.value !== String(attemptsBaseline)) {
          attemptsDraft.value = String(attemptsBaseline);
          const attemptsVal = validateRetrySetting(
            attemptsDraft.value,
            RETRY_ATTEMPTS_MIN,
            RETRY_ATTEMPTS_MAX,
            "Max attempts",
          );
          attemptsError.value = attemptsVal.isValid ? null : attemptsVal.error;
        }
      }

      if (newWait !== oldWait) {
        waitBaseline = newWait ?? RETRY_WAIT_DEFAULT;
        if (waitDraft.value !== String(waitBaseline)) {
          waitDraft.value = String(waitBaseline);
          const waitVal = validateRetrySetting(
            waitDraft.value,
            RETRY_WAIT_MIN,
            RETRY_WAIT_MAX,
            "Wait",
          );
          waitError.value = waitVal.isValid ? null : waitVal.error;
        }
      }
    },
    { immediate: true, flush: "sync" },
  );

  function handleAttemptsFocus(): void {
    attemptsBaseline = selectedNode.value?.data?.retryMaxAttempts ?? RETRY_ATTEMPTS_DEFAULT;
  }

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
      const current = selectedNode.value?.data?.retryMaxAttempts ?? RETRY_ATTEMPTS_DEFAULT;
      if (current !== attemptsBaseline) {
        isInternalUpdate = true;
        try {
          updateNodeData("retryMaxAttempts", attemptsBaseline);
        } finally {
          isInternalUpdate = false;
        }
      }
      return;
    }
    attemptsError.value = null;
    isInternalUpdate = true;
    try {
      updateNodeData("retryMaxAttempts", validation.value);
    } finally {
      isInternalUpdate = false;
    }
  }

  function handleAttemptsBlur(): void {
    const currentValidation = validateRetrySetting(
      attemptsDraft.value,
      RETRY_ATTEMPTS_MIN,
      RETRY_ATTEMPTS_MAX,
      "Max attempts",
    );
    if (currentValidation.isValid && currentValidation.value !== null) {
      attemptsBaseline = currentValidation.value;
      const current = selectedNode.value?.data?.retryMaxAttempts;
      if (current !== currentValidation.value) {
        isInternalUpdate = true;
        try {
          updateNodeData("retryMaxAttempts", currentValidation.value);
        } finally {
          isInternalUpdate = false;
        }
      }
      attemptsError.value = null;
    } else {
      const nodeVal = selectedNode.value?.data?.retryMaxAttempts;
      const validNodeVal =
        nodeVal !== undefined &&
        validateRetrySetting(
          String(nodeVal),
          RETRY_ATTEMPTS_MIN,
          RETRY_ATTEMPTS_MAX,
          "Max attempts",
        ).isValid
          ? Number(nodeVal)
          : attemptsBaseline;
      attemptsDraft.value = String(validNodeVal);
      const current = selectedNode.value?.data?.retryMaxAttempts ?? RETRY_ATTEMPTS_DEFAULT;
      if (current !== validNodeVal) {
        isInternalUpdate = true;
        try {
          updateNodeData("retryMaxAttempts", validNodeVal);
        } finally {
          isInternalUpdate = false;
        }
      }
      attemptsBaseline = validNodeVal;
      attemptsError.value = null;
    }
  }

  function handleWaitFocus(): void {
    waitBaseline = selectedNode.value?.data?.retryWaitSeconds ?? RETRY_WAIT_DEFAULT;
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
      const current = selectedNode.value?.data?.retryWaitSeconds ?? RETRY_WAIT_DEFAULT;
      if (current !== waitBaseline) {
        isInternalUpdate = true;
        try {
          updateNodeData("retryWaitSeconds", waitBaseline);
        } finally {
          isInternalUpdate = false;
        }
      }
      return;
    }
    waitError.value = null;
    isInternalUpdate = true;
    try {
      updateNodeData("retryWaitSeconds", validation.value);
    } finally {
      isInternalUpdate = false;
    }
  }

  function handleWaitBlur(): void {
    const currentValidation = validateRetrySetting(
      waitDraft.value,
      RETRY_WAIT_MIN,
      RETRY_WAIT_MAX,
      "Wait",
    );
    if (currentValidation.isValid && currentValidation.value !== null) {
      waitBaseline = currentValidation.value;
      const current = selectedNode.value?.data?.retryWaitSeconds;
      if (current !== currentValidation.value) {
        isInternalUpdate = true;
        try {
          updateNodeData("retryWaitSeconds", currentValidation.value);
        } finally {
          isInternalUpdate = false;
        }
      }
      waitError.value = null;
    } else {
      const nodeVal = selectedNode.value?.data?.retryWaitSeconds;
      const validNodeVal =
        nodeVal !== undefined &&
        validateRetrySetting(
          String(nodeVal),
          RETRY_WAIT_MIN,
          RETRY_WAIT_MAX,
          "Wait",
        ).isValid
          ? Number(nodeVal)
          : waitBaseline;
      waitDraft.value = String(validNodeVal);
      const current = selectedNode.value?.data?.retryWaitSeconds ?? RETRY_WAIT_DEFAULT;
      if (current !== validNodeVal) {
        isInternalUpdate = true;
        try {
          updateNodeData("retryWaitSeconds", validNodeVal);
        } finally {
          isInternalUpdate = false;
        }
      }
      waitBaseline = validNodeVal;
      waitError.value = null;
    }
  }

  return {
    attemptsDraft,
    attemptsError,
    waitDraft,
    waitError,
    handleAttemptsInput,
    handleAttemptsBlur,
    handleAttemptsFocus,
    handleWaitInput,
    handleWaitBlur,
    handleWaitFocus,
  };
}
