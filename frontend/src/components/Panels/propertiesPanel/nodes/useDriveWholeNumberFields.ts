import type { Ref } from "vue";

import type { WorkflowNode } from "@/types/workflow";
import { useWholeNumberSetting } from "../wholeNumberSetting";

export interface UseDriveWholeNumberFieldsResult {
  driveLimitDraft: Ref<string>;
  driveLimitError: Ref<string | null>;
  handleDriveLimitInput: (raw: string) => void;
  handleDriveLimitBlur: () => void;
  handleDriveLimitFocus: () => void;
  driveTtlHoursDraft: Ref<string>;
  driveTtlHoursError: Ref<string | null>;
  handleDriveTtlHoursInput: (raw: string) => void;
  handleDriveTtlHoursBlur: () => void;
  handleDriveTtlHoursFocus: () => void;
  driveMaxDownloadsDraft: Ref<string>;
  driveMaxDownloadsError: Ref<string | null>;
  handleDriveMaxDownloadsInput: (raw: string) => void;
  handleDriveMaxDownloadsBlur: () => void;
  handleDriveMaxDownloadsFocus: () => void;
}

/**
 * Manages whole-number input state and validation for Drive node numeric fields
 * (`driveLimit`, `driveTtlHours`, and `driveMaxDownloads`).
 */
export function useDriveWholeNumberFields(
  selectedNode: Ref<WorkflowNode | null | undefined>,
  updateNodeData: (key: string, value: unknown) => void,
): UseDriveWholeNumberFieldsResult {
  const {
    draft: driveLimitDraft,
    error: driveLimitError,
    handleInput: handleDriveLimitInput,
    handleBlur: handleDriveLimitBlur,
    handleFocus: handleDriveLimitFocus,
  } = useWholeNumberSetting({
    selectedNode,
    updateNodeData,
    fieldKey: "driveLimit",
    min: 0,
    allowEmpty: true,
    emptyValue: null,
    fieldName: "Limit",
  });

  const {
    draft: driveTtlHoursDraft,
    error: driveTtlHoursError,
    handleInput: handleDriveTtlHoursInput,
    handleBlur: handleDriveTtlHoursBlur,
    handleFocus: handleDriveTtlHoursFocus,
  } = useWholeNumberSetting({
    selectedNode,
    updateNodeData,
    fieldKey: "driveTtlHours",
    min: 1,
    fieldName: "TTL (Hours)",
  });

  const {
    draft: driveMaxDownloadsDraft,
    error: driveMaxDownloadsError,
    handleInput: handleDriveMaxDownloadsInput,
    handleBlur: handleDriveMaxDownloadsBlur,
    handleFocus: handleDriveMaxDownloadsFocus,
  } = useWholeNumberSetting({
    selectedNode,
    updateNodeData,
    fieldKey: "driveMaxDownloads",
    min: 1,
    fieldName: "Max Downloads",
  });

  return {
    driveLimitDraft,
    driveLimitError,
    handleDriveLimitInput,
    handleDriveLimitBlur,
    handleDriveLimitFocus,
    driveTtlHoursDraft,
    driveTtlHoursError,
    handleDriveTtlHoursInput,
    handleDriveTtlHoursBlur,
    handleDriveTtlHoursFocus,
    driveMaxDownloadsDraft,
    driveMaxDownloadsError,
    handleDriveMaxDownloadsInput,
    handleDriveMaxDownloadsBlur,
    handleDriveMaxDownloadsFocus,
  };
}
