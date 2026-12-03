import { ref, watch, type Ref } from "vue";

import type { WorkflowNode } from "@/types/workflow";

export const DEFAULT_TEMPERATURE = 0.7;
export const MIN_TEMPERATURE = 0;
export const MAX_TEMPERATURE = 2;
export const TEMPERATURE_ERROR_MESSAGE = "Temperature must be a number from 0 to 2";

export interface TemperatureValidation {
  isValid: boolean;
  value: number | null;
  error: string | null;
}

const DECIMAL_NUMBER_RE = /^\+?(?:\d+(?:\.\d+)?|\.\d+)$/;

/**
 * Validates numeric temperature input against the [0, 2] range.
 * Rejects empty/whitespace, scientific notation (e.g. `1e1`), non-numeric strings,
 * and values outside [0, 2].
 */
export function validateTemperatureInput(raw: unknown): TemperatureValidation {
  if (raw === "" || raw === null || raw === undefined) {
    return {
      isValid: false,
      value: null,
      error: TEMPERATURE_ERROR_MESSAGE,
    };
  }

  let parsed: number;
  if (typeof raw === "number") {
    parsed = raw;
  } else {
    const str = String(raw).trim();
    if (!DECIMAL_NUMBER_RE.test(str)) {
      return {
        isValid: false,
        value: null,
        error: TEMPERATURE_ERROR_MESSAGE,
      };
    }
    parsed = Number(str);
  }

  if (!Number.isFinite(parsed) || parsed < MIN_TEMPERATURE || parsed > MAX_TEMPERATURE) {
    return {
      isValid: false,
      value: null,
      error: TEMPERATURE_ERROR_MESSAGE,
    };
  }

  return {
    isValid: true,
    value: parsed,
    error: null,
  };
}

/**
 * Parses numeric temperature input.
 * Returns the parsed number if valid and within [0, 2], or null if empty, malformed, or out of range.
 */
export function parseTemperatureInput(raw: unknown): number | null {
  const validation = validateTemperatureInput(raw);
  return validation.isValid ? validation.value : null;
}

/**
 * Handles temperature input updates.
 * Ignores empty, malformed, or out-of-range input and updates node data only when valid within [0, 2].
 */
export function handleTemperatureInput(
  raw: unknown,
  updateNodeData: (key: string, value: unknown) => void,
): void {
  const parsed = parseTemperatureInput(raw);
  if (parsed !== null) {
    updateNodeData("temperature", parsed);
  }
}

export interface UseTemperatureSettingOptions {
  selectedNode: Ref<WorkflowNode | null | undefined>;
  updateNodeData: (key: string, value: unknown) => void;
}

export interface UseTemperatureSettingResult {
  draft: Ref<string>;
  error: Ref<string | null>;
  handleInput: (raw: string) => void;
  handleBlur: () => void;
  handleFocus: () => void;
}

/**
 * Shared composable for LLM and Agent temperature inputs.
 * Keeps a draft string while typing, writes valid [0, 2] numbers immediately,
 * reverts node data to the focused baseline when the draft becomes invalid,
 * preserves pre-existing saved values without rewriting them on open,
 * and restores the baseline value in the field on blur.
 */
export function useTemperatureSetting(
  options: UseTemperatureSettingOptions,
): UseTemperatureSettingResult {
  const getter = (): unknown =>
    (options.selectedNode.value?.data as Record<string, unknown> | undefined)?.temperature;

  const getNodeId = (): string | undefined => options.selectedNode.value?.id;

  const formatSavedValue = (saved: unknown): string => {
    if (saved !== undefined && saved !== null) {
      return String(saved);
    }
    return String(DEFAULT_TEMPERATURE);
  };

  const draft = ref<string>("");
  const error = ref<string | null>(null);
  let baselineValue: unknown = getter();
  let isInternalUpdate = false;

  const applyNodeValue = (val: unknown): void => {
    isInternalUpdate = true;
    try {
      options.updateNodeData("temperature", val);
    } finally {
      isInternalUpdate = false;
    }
  };

  watch(
    [getNodeId, getter],
    ([newId, newSaved], [oldId, oldSaved]) => {
      if (newId !== oldId) {
        baselineValue = newSaved;
        const initialStr = formatSavedValue(newSaved);
        draft.value = initialStr;
        const validation = validateTemperatureInput(initialStr);
        error.value = validation.isValid ? null : validation.error;
        return;
      }

      if (isInternalUpdate) {
        return;
      }

      if (newSaved !== oldSaved) {
        baselineValue = newSaved;
        const formatted = formatSavedValue(newSaved);
        if (draft.value !== formatted) {
          draft.value = formatted;
        }
        const validation = validateTemperatureInput(formatted);
        error.value = validation.isValid ? null : validation.error;
      }
    },
    { immediate: true, flush: "sync" },
  );

  function handleFocus(): void {
    baselineValue = getter();
  }

  function handleInput(raw: string): void {
    draft.value = raw;
    const validation = validateTemperatureInput(raw);
    if (!validation.isValid || validation.value === null) {
      error.value = validation.error;
      if (getter() !== baselineValue) {
        applyNodeValue(baselineValue);
      }
      return;
    }
    error.value = null;
    applyNodeValue(validation.value);
  }

  function handleBlur(): void {
    const currentValidation = validateTemperatureInput(draft.value);
    if (currentValidation.isValid) {
      baselineValue = getter();
      error.value = null;
    } else {
      draft.value = formatSavedValue(baselineValue);
      if (getter() !== baselineValue) {
        applyNodeValue(baselineValue);
      }
      const baselineValidation = validateTemperatureInput(draft.value);
      error.value = baselineValidation.isValid ? null : baselineValidation.error;
    }
  }

  return {
    draft,
    error,
    handleInput,
    handleBlur,
    handleFocus,
  };
}
