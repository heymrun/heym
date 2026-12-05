import { describe, expect, it, vi } from "vitest";
import { ref } from "vue";

import type { WorkflowNode } from "@/types/workflow";
import { useDriveWholeNumberFields } from "./useDriveWholeNumberFields";

describe("useDriveWholeNumberFields", () => {
  it("validates driveLimit as empty or a whole number >= 0 without writing on open or focus+blur", () => {
    const node = ref<WorkflowNode>({
      id: "drive-limit-node",
      type: "drive",
      position: { x: 0, y: 0 },
      data: { label: "drive", driveOperation: "getAll" },
    });
    const updateMock = vi.fn((key: string, val: unknown) => {
      (node.value.data as Record<string, unknown>)[key] = val;
    });

    const {
      driveLimitDraft,
      driveLimitError,
      handleDriveLimitInput,
      handleDriveLimitBlur,
      handleDriveLimitFocus,
    } = useDriveWholeNumberFields(node, updateMock);

    expect(driveLimitDraft.value).toBe("");
    expect(driveLimitError.value).toBeNull();
    expect(updateMock).not.toHaveBeenCalled();

    handleDriveLimitFocus();
    handleDriveLimitBlur();
    expect(updateMock).not.toHaveBeenCalled();
    expect(node.value.data.driveLimit).toBeUndefined();

    handleDriveLimitFocus();
    handleDriveLimitInput("0.5");
    expect(driveLimitError.value).toBe("Limit must be empty or a whole number of 0 or more");
    expect(updateMock).not.toHaveBeenCalled();

    handleDriveLimitBlur();
    expect(driveLimitDraft.value).toBe("");
    expect(driveLimitError.value).toBeNull();

    handleDriveLimitFocus();
    handleDriveLimitInput("0");
    expect(driveLimitError.value).toBeNull();
    expect(updateMock).toHaveBeenCalledWith("driveLimit", 0);

    handleDriveLimitInput("");
    expect(driveLimitError.value).toBeNull();
    expect(updateMock).toHaveBeenCalledWith("driveLimit", null);
  });

  it("validates driveTtlHours and driveMaxDownloads as whole numbers >= 1", () => {
    const node = ref<WorkflowNode>({
      id: "drive-ttl-node",
      type: "drive",
      position: { x: 0, y: 0 },
      data: {
        label: "drive",
        driveOperation: "setTtl",
        driveTtlHours: 24,
        driveMaxDownloads: 5,
      },
    });
    const updateMock = vi.fn((key: string, val: unknown) => {
      (node.value.data as Record<string, unknown>)[key] = val;
    });

    const {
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
    } = useDriveWholeNumberFields(node, updateMock);

    expect(driveTtlHoursDraft.value).toBe("24");
    expect(driveTtlHoursError.value).toBeNull();
    expect(driveMaxDownloadsDraft.value).toBe("5");
    expect(driveMaxDownloadsError.value).toBeNull();

    handleDriveTtlHoursFocus();
    handleDriveTtlHoursBlur();
    handleDriveMaxDownloadsFocus();
    handleDriveMaxDownloadsBlur();
    expect(updateMock).not.toHaveBeenCalled();

    for (const invalid of ["0", "-1", "0.5", "2.9", ""]) {
      handleDriveTtlHoursFocus();
      handleDriveTtlHoursInput(invalid);
      expect(driveTtlHoursError.value).toBe("TTL (Hours) must be a whole number of 1 or more");
      handleDriveTtlHoursBlur();
      expect(driveTtlHoursDraft.value).toBe("24");

      handleDriveMaxDownloadsFocus();
      handleDriveMaxDownloadsInput(invalid);
      expect(driveMaxDownloadsError.value).toBe(
        "Max Downloads must be a whole number of 1 or more",
      );
      handleDriveMaxDownloadsBlur();
      expect(driveMaxDownloadsDraft.value).toBe("5");
    }

    expect(updateMock).not.toHaveBeenCalled();

    handleDriveTtlHoursFocus();
    handleDriveTtlHoursInput("12");
    expect(driveTtlHoursError.value).toBeNull();
    expect(updateMock).toHaveBeenCalledWith("driveTtlHours", 12);

    handleDriveMaxDownloadsFocus();
    handleDriveMaxDownloadsInput("3");
    expect(driveMaxDownloadsError.value).toBeNull();
    expect(updateMock).toHaveBeenCalledWith("driveMaxDownloads", 3);
  });

  it("keeps driveTtlHours and driveMaxDownloads error-free when empty until the user types", () => {
    const node = ref<WorkflowNode>({
      id: "drive-new-node",
      type: "drive",
      position: { x: 0, y: 0 },
      data: {
        label: "drive",
        driveOperation: "setTtl",
      },
    });
    const updateMock = vi.fn((key: string, val: unknown) => {
      (node.value.data as Record<string, unknown>)[key] = val;
    });

    const {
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
    } = useDriveWholeNumberFields(node, updateMock);

    expect(driveTtlHoursDraft.value).toBe("");
    expect(driveTtlHoursError.value).toBeNull();
    expect(driveMaxDownloadsDraft.value).toBe("");
    expect(driveMaxDownloadsError.value).toBeNull();

    handleDriveTtlHoursFocus();
    handleDriveTtlHoursBlur();
    handleDriveMaxDownloadsFocus();
    handleDriveMaxDownloadsBlur();
    expect(driveTtlHoursError.value).toBeNull();
    expect(driveMaxDownloadsError.value).toBeNull();
    expect(updateMock).not.toHaveBeenCalled();

    handleDriveTtlHoursFocus();
    handleDriveTtlHoursInput("0");
    expect(driveTtlHoursError.value).toBe("TTL (Hours) must be a whole number of 1 or more");

    handleDriveMaxDownloadsFocus();
    handleDriveMaxDownloadsInput("0");
    expect(driveMaxDownloadsError.value).toBe("Max Downloads must be a whole number of 1 or more");
  });
});
