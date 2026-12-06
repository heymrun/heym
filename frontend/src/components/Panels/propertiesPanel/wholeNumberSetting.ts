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
  zeroAsEmpty?: boolean;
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
  handleFocus: () => void;
}

/**
 * Shared composable for whole-number node properties.
 * Writes validated values to node data while typing so changes enable Save and run shortcuts,
 * reverts node data to the focused baseline value when drafts become invalid, displays inline
 * errors for invalid entries, and restores the baseline value on blur.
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
    if (options.zeroAsEmpty && (saved === 0 || saved === "0")) {
      return "";
    }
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
  let baselineValue: unknown = getter();
  let isInternalUpdate = false;

  const applyNodeValue = (val: T): void => {
    isInternalUpdate = true;
    try {
      setter(val);
    } finally {
      isInternalUpdate = false;
    }
  };

  const getInitialError = (formatted: string): string | null => {
    // Untouched empty fields should not show a red validation error before user input.
    if (formatted === "") {
      return null;
    }
    const validation = validateWholeNumber(formatted, options);
    return validation.isValid ? null : validation.error;
  };

  watch(
    [getNodeId, getter],
    ([newId, newSaved], [oldId, oldSaved]) => {
      if (newId !== oldId) {
        baselineValue = newSaved;
        const initialStr = formatSavedValue(newSaved);
        draft.value = initialStr;
        error.value = getInitialError(initialStr);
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
        error.value = getInitialError(formatted);
      }
    },
    { immediate: true, flush: "sync" },
  );

  function handleFocus(): void {
    baselineValue = getter();
  }

  function handleInput(raw: string): void {
    draft.value = raw;
    const validation = validateWholeNumber(raw, options);
    if (!validation.isValid) {
      error.value = validation.error;
      if (getter() !== baselineValue) {
        applyNodeValue(baselineValue as T);
      }
      return;
    }
    error.value = null;
    applyNodeValue(validation.value);
  }

  function handleBlur(): void {
    const currentValidation = validateWholeNumber(draft.value, options);
    if (currentValidation.isValid) {
      baselineValue = getter();
      error.value = null;
    } else {
      draft.value = formatSavedValue(baselineValue);
      if (getter() !== baselineValue) {
        applyNodeValue(baselineValue as T);
      }
      error.value = null;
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
  handleFocus: (index: number) => void;
  moveItem: (fromIndex: number, toIndex: number, mutate?: () => void) => void;
  removeItem: (index: number, mutate?: () => void) => void;
}

/**
 * Shared composable for indexed whole-number settings (e.g. MCP connection timeouts).
 */
export function useIndexedWholeNumberSetting<T = number | null, TItem = unknown>(
  options: UseIndexedWholeNumberSettingOptions<T, TItem>,
): UseIndexedWholeNumberSettingResult {
  const drafts = ref<Record<number, string>>({});
  const errors = ref<Record<number, string | null>>({});
  const baselines: Record<number, unknown> = {};
  let isInternalUpdate = false;

  const getItemRawValue = (index: number): unknown => {
    const items = options.getItems();
    const item = items?.[index];
    return item !== undefined ? options.getItemValue(item, index) : undefined;
  };

  const formatItem = (index: number, valOverride?: unknown): string => {
    const val = valOverride !== undefined ? valOverride : getItemRawValue(index);
    if (options.zeroAsEmpty && (val === 0 || val === "0")) {
      return "";
    }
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

  const applyItemValue = (index: number, value: T): void => {
    isInternalUpdate = true;
    try {
      options.updateItemValue(index, value);
    } finally {
      isInternalUpdate = false;
    }
  };

  watch(
    () => [
      options.nodeId?.(),
      (options.getItems() ?? []).map((item, index) => options.getItemValue(item, index)),
    ] as const,
    ([newId, newValues], [oldId, oldValues]) => {
      if (newId !== oldId) {
        drafts.value = {};
        errors.value = {};
        for (const k of Object.keys(baselines)) {
          delete baselines[Number(k)];
        }
        return;
      }

      if (isInternalUpdate) {
        return;
      }

      const prevValues = oldValues ?? [];
      const maxLen = Math.max(newValues.length, prevValues.length);
      const nextDrafts = { ...drafts.value };
      const nextErrors = { ...errors.value };
      let changed = false;

      for (let i = 0; i < maxLen; i += 1) {
        if (newValues[i] !== prevValues[i]) {
          if (i < newValues.length) {
            baselines[i] = newValues[i];
            const formatted = formatItem(i, newValues[i]);
            nextDrafts[i] = formatted;
            const validation = validateWholeNumber(formatted, options);
            nextErrors[i] = formatted === "" || validation.isValid ? null : validation.error;
          } else {
            delete nextDrafts[i];
            delete nextErrors[i];
            delete baselines[i];
          }
          changed = true;
        }
      }

      if (changed) {
        drafts.value = nextDrafts;
        errors.value = nextErrors;
      }
    },
    { flush: "sync" },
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

  function handleFocus(index: number): void {
    baselines[index] = getItemRawValue(index);
  }

  function handleInput(index: number, raw: string): void {
    if (baselines[index] === undefined) {
      baselines[index] = getItemRawValue(index);
    }
    drafts.value = { ...drafts.value, [index]: raw };
    const validation = validateWholeNumber(raw, options);
    if (!validation.isValid) {
      errors.value = { ...errors.value, [index]: validation.error };
      const current = getItemRawValue(index);
      if (current !== baselines[index]) {
        applyItemValue(index, baselines[index] as T);
      }
      return;
    }
    errors.value = { ...errors.value, [index]: null };
    applyItemValue(index, validation.value);
  }

  function handleBlur(index: number): void {
    const currentDraft = drafts.value[index] ?? formatItem(index);
    const currentValidation = validateWholeNumber(currentDraft, options);
    if (currentValidation.isValid) {
      baselines[index] = getItemRawValue(index);
      errors.value = { ...errors.value, [index]: null };
    } else {
      const baseline = baselines[index];
      const restored = formatItem(index, baseline);
      drafts.value = { ...drafts.value, [index]: restored };
      const current = getItemRawValue(index);
      if (current !== baseline) {
        applyItemValue(index, baseline as T);
      }
      errors.value = { ...errors.value, [index]: null };
    }
  }

  function swapRecordEntries<V>(
    record: Record<number, V>,
    indexA: number,
    indexB: number,
  ): Record<number, V> {
    if (indexA === indexB) return record;
    const next: Record<number, V> = { ...record };
    const hasA = Object.prototype.hasOwnProperty.call(record, indexA);
    const hasB = Object.prototype.hasOwnProperty.call(record, indexB);
    if (hasA) {
      next[indexB] = record[indexA];
    } else {
      delete next[indexB];
    }
    if (hasB) {
      next[indexA] = record[indexB];
    } else {
      delete next[indexA];
    }
    return next;
  }

  function removeRecordEntry<V>(
    record: Record<number, V>,
    removedIndex: number,
  ): Record<number, V> {
    const next: Record<number, V> = {};
    for (const [keyStr, value] of Object.entries(record)) {
      const key = Number(keyStr);
      if (key < removedIndex) {
        next[key] = value;
      } else if (key > removedIndex) {
        next[key - 1] = value;
      }
    }
    return next;
  }

  function moveItem(fromIndex: number, toIndex: number, mutate?: () => void): void {
    if (mutate) {
      isInternalUpdate = true;
      try {
        mutate();
      } finally {
        isInternalUpdate = false;
      }
    }
    drafts.value = swapRecordEntries(drafts.value, fromIndex, toIndex);
    errors.value = swapRecordEntries(errors.value, fromIndex, toIndex);
    const nextBaselines = swapRecordEntries(baselines, fromIndex, toIndex);
    for (const k of Object.keys(baselines)) {
      delete baselines[Number(k)];
    }
    Object.assign(baselines, nextBaselines);
  }

  function removeItem(index: number, mutate?: () => void): void {
    if (mutate) {
      isInternalUpdate = true;
      try {
        mutate();
      } finally {
        isInternalUpdate = false;
      }
    }
    drafts.value = removeRecordEntry(drafts.value, index);
    errors.value = removeRecordEntry(errors.value, index);
    const nextBaselines = removeRecordEntry(baselines, index);
    for (const k of Object.keys(baselines)) {
      delete baselines[Number(k)];
    }
    Object.assign(baselines, nextBaselines);
  }

  return {
    getDraft,
    getError,
    handleInput,
    handleBlur,
    handleFocus,
    moveItem,
    removeItem,
  };
}
