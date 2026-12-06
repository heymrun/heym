import type { Ref } from "vue";

import type { WorkflowNode } from "@/types/workflow";
import { useWholeNumberSetting } from "../wholeNumberSetting";

export interface UseClickhouseLimitFieldResult {
  clickhouseLimitDraft: Ref<string>;
  clickhouseLimitError: Ref<string | null>;
  handleClickhouseLimitInput: (raw: string) => void;
  handleClickhouseLimitBlur: () => void;
  handleClickhouseLimitFocus: () => void;
}

/**
 * Manages whole-number input state and validation for the ClickHouse node `clickhouseLimit` field.
 * Persists values as strings so older workers and DSL types continue to see a string.
 */
export function useClickhouseLimitField(
  selectedNode: Ref<WorkflowNode | null | undefined>,
  updateNodeData: (key: string, value: unknown) => void,
): UseClickhouseLimitFieldResult {
  const {
    draft: clickhouseLimitDraft,
    error: clickhouseLimitError,
    handleInput: handleClickhouseLimitInput,
    handleBlur: handleClickhouseLimitBlur,
    handleFocus: handleClickhouseLimitFocus,
  } = useWholeNumberSetting<string | undefined>({
    selectedNode,
    updateNodeData,
    getter: () => selectedNode.value?.data?.clickhouseLimit,
    setter: (value) => {
      updateNodeData(
        "clickhouseLimit",
        value === undefined ? undefined : value === null ? "" : String(value),
      );
    },
    min: 0,
    allowEmpty: true,
    emptyValue: "",
    fieldName: "Limit",
  });

  return {
    clickhouseLimitDraft,
    clickhouseLimitError,
    handleClickhouseLimitInput,
    handleClickhouseLimitBlur,
    handleClickhouseLimitFocus,
  };
}
