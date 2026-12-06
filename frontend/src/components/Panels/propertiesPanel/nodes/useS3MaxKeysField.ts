import type { Ref } from "vue";

import type { WorkflowNode } from "@/types/workflow";
import { useWholeNumberSetting } from "../wholeNumberSetting";

export const S3_LIST_OBJECTS_MAX_KEYS = 1000;

export interface UseS3MaxKeysFieldResult {
  s3MaxKeysDraft: Ref<string>;
  s3MaxKeysError: Ref<string | null>;
  handleS3MaxKeysInput: (raw: string) => void;
  handleS3MaxKeysBlur: () => void;
  handleS3MaxKeysFocus: () => void;
}

/**
 * Manages whole-number input state and validation for the S3 `s3MaxKeys` field (1 to 1000).
 * Persists values as strings to match the workflow DSL and node schema.
 */
export function useS3MaxKeysField(
  selectedNode: Ref<WorkflowNode | null | undefined>,
  updateNodeData: (key: string, value: unknown) => void,
): UseS3MaxKeysFieldResult {
  const {
    draft: s3MaxKeysDraft,
    error: s3MaxKeysError,
    handleInput: handleS3MaxKeysInput,
    handleBlur: handleS3MaxKeysBlur,
    handleFocus: handleS3MaxKeysFocus,
  } = useWholeNumberSetting<string | undefined>({
    selectedNode,
    updateNodeData,
    getter: () => selectedNode.value?.data?.s3MaxKeys,
    setter: (value) => {
      updateNodeData(
        "s3MaxKeys",
        value === undefined ? undefined : value === null ? "100" : String(value),
      );
    },
    min: 1,
    max: S3_LIST_OBJECTS_MAX_KEYS,
    allowEmpty: false,
    defaultValue: "100",
    fieldName: "Max Keys",
  });

  return {
    s3MaxKeysDraft,
    s3MaxKeysError,
    handleS3MaxKeysInput,
    handleS3MaxKeysBlur,
    handleS3MaxKeysFocus,
  };
}
