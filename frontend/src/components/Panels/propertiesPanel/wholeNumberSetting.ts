import { ref, watch, type Ref } from "vue";

import type { WorkflowNode } from "@/types/workflow";

export interface WholeNumberValidation<T = number | null> {
  isValid: boolean;
  value: T;
  error: string | null;
}

export interface WholeNumberOptions<T = number | null> {
  min?: number;
  max?: number;
  allowEmpty?: boolean;
  emptyValue?: T;
  fieldName?: string;
  errorMessage?: string;
}

/**
 * Validates whole-number input strings against optional min/max boundaries and empty allowance.
 * Rejects empty/whitespace input (unless allowEmpty is true), decimals, negative numbers
 * (when min >= 0), scientific notation, and non-numeric strings.
 */
export function validateWholeNumber<T = number | null>(
  raw: string,
  options: WholeNumberOptions<T> = {},
): WholeNumberValidation<T> {
  const {
    min,
    max,
    allowEmpty = false,
    emptyValue = null as unknown as T,
    fieldName = "Value",
    errorMessage,
  } = options;

  const getError = (): string => {
    if (errorMessage) return errorMessage;
    if (allowEmpty) {
      if (min !== undefined && max !== undefined) {
        return `${fieldName} must be empty or a whole number from ${min} to ${max}`;
      }
      if (min !== undefined) {
        return `${fieldName} must be empty or a whole number of ${min} or more`;
      }
      return `${fieldName} must be empty or a whole number`;
    }
    if (min !== undefined && max !== undefined) {
      return `${fieldName} must be a whole number from ${min} to ${max}`;
    }
    if (min !== undefined) {
      return `${fieldName} must be a whole number of ${min} or more`;
    }
    return `${fieldName} must be a whole number`;
  };

  const trimmed = raw.trim();
  if (trimmed === "") {
    if (allowEmpty) {
      return {
        isValid: true,
        value: emptyValue,
        error: null,
      };
    }
    return {
      isValid: false,
      value: null as unknown as T,
      error: getError(),
    };
  }

  if (!/^\+?\d+$/.test(trimmed)) {
    return {
      isValid: false,
      value: null as unknown as T,
      error: getError(),
    };
  }

  const parsed = Number(trimmed);
  if (
    !Number.isFinite(parsed) ||
    !Number.isInteger(parsed) ||
    (min !== undefined && parsed < min) ||
    (max !== undefined && parsed > max)
  ) {
    return {
      isValid: false,
      value: null as unknown as T,
      error: getError(),
    };
  }

  return {
    isValid: true,
    value: parsed as unknown as T,
    error: null,
  };
}

export interface UseWholeNumberSettingOptions<T = number | null> extends WholeNumberOptions<T> {
  selectedNode?: Ref<WorkflowNode | null | undefined>;
  updateNodeData?: (key: string, value: unknown) => void;
  fieldKey?: string;
  getter?: () => unknown;
  setter?: (value: T) => void;
  defaultValue?: number | string | null;
  nodeId?: () => string | undefined;
}

export interface UseWholeNumberSettingResult {
  draft: Ref<string>;
  error: Ref<string | null>;
  handleInput: (raw: string) => void;
  handleBlur: () => void;
}

/**
 * Shared composable for whole-number node properties.
 * Preserves in-progress drafts without clobbering with defaults or parsed integer prefixes,
 * displays inline errors for invalid entries, writes only validated values, and restores
 * the last valid value on blur.
 */
export function useWholeNumberSetting<T = number | null>(
  options: UseWholeNumberSettingOptions<T>,
): UseWholeNumberSettingResult {
  const getter = (): unknown => {
    if (options.getter) {
      return options.getter();
    }
    if (options.selectedNode && options.fieldKey) {
      return (options.selectedNode.value?.data as Record<string, unknown> | undefined)?.[
        options.fieldKey
      ];
    }
    return undefined;
  };

  const setter = (val: T): void => {
    if (options.setter) {
      options.setter(val);
      return;
    }
    if (options.updateNodeData && options.fieldKey) {
      options.updateNodeData(options.fieldKey, val);
    }
  };

  const getNodeId = (): string | undefined => {
    if (options.nodeId) {
      return options.nodeId();
    }
    return options.selectedNode?.value?.id;
  };

  const formatSavedValue = (saved: unknown): string => {
    if (saved !== undefined && saved !== null) {
      return String(saved);
    }
    if (options.allowEmpty) {
      return "";
    }
    if (options.defaultValue !== undefined && options.defaultValue !== null) {
      return String(options.defaultValue);
    }
    return "";
  };

  const draft = ref<string>("");
  const error = ref<string | null>(null);

  watch(
    [getNodeId, getter],
    ([newId, newSaved], [oldId, oldSaved]) => {
      if (newId !== oldId) {
        const initialStr = formatSavedValue(newSaved);
        draft.value = initialStr;
        const validation = validateWholeNumber(initialStr, options);
        error.value = validation.isValid ? null : validation.error;
        return;
      }

      if (newSaved !== oldSaved && !error.value) {
        const formatted = formatSavedValue(newSaved);
        if (draft.value !== formatted) {
          draft.value = formatted;
        }
      }
    },
    { immediate: true, flush: "sync" },
  );

  function handleInput(raw: string): void {
    draft.value = raw;
    const validation = validateWholeNumber(raw, options);
    if (!validation.isValid) {
      error.value = validation.error;
      return;
    }
    error.value = null;
  }

  function handleBlur(): void {
    const currentValidation = validateWholeNumber(draft.value, options);
    if (currentValidation.isValid) {
      setter(currentValidation.value);
      error.value = null;
    } else {
      const currentSaved = getter();
      const lastValidStr = formatSavedValue(currentSaved);
      draft.value = lastValidStr;
      const lastValidVal = validateWholeNumber(lastValidStr, options);
      error.value = lastValidVal.isValid ? null : lastValidVal.error;
    }
  }

  return {
    draft,
    error,
    handleInput,
    handleBlur,
  };
}

export const useWholeNumberInput = useWholeNumberSetting;

export interface UseIndexedWholeNumberSettingOptions<
  T = number | null,
  TItem = unknown,
> extends WholeNumberOptions<T> {
  nodeId?: () => string | undefined;
  getItems: () => TItem[] | undefined;
  getItemValue: (item: TItem, index: number) => unknown;
  updateItemValue: (index: number, value: T) => void;
  defaultValue?: number | string | null;
}

export interface UseIndexedWholeNumberSettingResult {
  getDraft: (index: number) => string;
  getError: (index: number) => string | null;
  handleInput: (index: number, raw: string) => void;
  handleBlur: (index: number) => void;
}

/**
 * Shared composable for indexed whole-number settings (e.g. MCP connection timeouts).
 */
export function useIndexedWholeNumberSetting<T = number | null, TItem = unknown>(
  options: UseIndexedWholeNumberSettingOptions<T, TItem>,
): UseIndexedWholeNumberSettingResult {
  const drafts = ref<Record<number, string>>({});
  const errors = ref<Record<number, string | null>>({});

  const formatItem = (index: number): string => {
    const items = options.getItems();
    const item = items?.[index];
    const val = item !== undefined ? options.getItemValue(item, index) : undefined;
    if (val !== undefined && val !== null) {
      return String(val);
    }
    if (options.allowEmpty) {
      return "";
    }
    if (options.defaultValue !== undefined && options.defaultValue !== null) {
      return String(options.defaultValue);
    }
    return "";
  };

  watch(
    () => options.nodeId?.(),
    () => {
      drafts.value = {};
      errors.value = {};
    },
  );

  function getDraft(index: number): string {
    if (drafts.value[index] !== undefined) {
      return drafts.value[index];
    }
    return formatItem(index);
  }

  function getError(index: number): string | null {
    if (errors.value[index] !== undefined) {
      return errors.value[index];
    }
    const valStr = formatItem(index);
    const validation = validateWholeNumber(valStr, options);
    return validation.isValid ? null : validation.error;
  }

  function handleInput(index: number, raw: string): void {
    drafts.value = { ...drafts.value, [index]: raw };
    const validation = validateWholeNumber(raw, options);
    if (!validation.isValid) {
      errors.value = { ...errors.value, [index]: validation.error };
      return;
    }
    errors.value = { ...errors.value, [index]: null };
  }

  function handleBlur(index: number): void {
    const currentDraft = drafts.value[index] ?? formatItem(index);
    const currentValidation = validateWholeNumber(currentDraft, options);
    if (currentValidation.isValid) {
      options.updateItemValue(index, currentValidation.value);
      errors.value = { ...errors.value, [index]: null };
    } else {
      const restored = formatItem(index);
      drafts.value = { ...drafts.value, [index]: restored };
      const restoredVal = validateWholeNumber(restored, options);
      errors.value = { ...errors.value, [index]: restoredVal.isValid ? null : restoredVal.error };
    }
  }

  return {
    getDraft,
    getError,
    handleInput,
    handleBlur,
  };
}
