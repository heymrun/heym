import { describe, expect, it, vi } from "vitest";
import { ref } from "vue";

import type { WorkflowNode } from "@/types/workflow";
import {
  useIndexedWholeNumberSetting,
  useWholeNumberSetting,
  validateWholeNumber,
} from "./wholeNumberSetting";

describe("validateWholeNumber", () => {
  it("rejects empty or whitespace input when allowEmpty is false", () => {
    expect(validateWholeNumber("", { min: 1, fieldName: "Iterations" })).toEqual({
      isValid: false,
      value: null,
      error: "Iterations must be a whole number of 1 or more",
    });
    expect(validateWholeNumber("   ", { min: 1, max: 10, fieldName: "Attempts" })).toEqual({
      isValid: false,
      value: null,
      error: "Attempts must be a whole number from 1 to 10",
    });
  });

  it("accepts empty input when allowEmpty is true and returns emptyValue", () => {
    expect(
      validateWholeNumber("", {
        allowEmpty: true,
        emptyValue: null,
        min: 0,
        fieldName: "Limit",
      }),
    ).toEqual({
      isValid: true,
      value: null,
      error: null,
    });

    expect(
      validateWholeNumber("   ", {
        allowEmpty: true,
        emptyValue: "",
        min: 1,
        fieldName: "Limit",
      }),
    ).toEqual({
      isValid: true,
      value: "",
      error: null,
    });
  });

  it("rejects fractional and decimal numbers", () => {
    expect(validateWholeNumber("2.9", { min: 1, fieldName: "Iterations" })).toEqual({
      isValid: false,
      value: null,
      error: "Iterations must be a whole number of 1 or more",
    });
    expect(validateWholeNumber("2.", { min: 1, fieldName: "Iterations" })).toEqual({
      isValid: false,
      value: null,
      error: "Iterations must be a whole number of 1 or more",
    });
    expect(
      validateWholeNumber("0.5", {
        allowEmpty: true,
        min: 0,
        fieldName: "Limit",
      }),
    ).toEqual({
      isValid: false,
      value: null,
      error: "Limit must be empty or a whole number of 0 or more",
    });
  });

  it("rejects values below minimum", () => {
    expect(validateWholeNumber("0", { min: 1, fieldName: "Iterations" })).toEqual({
      isValid: false,
      value: null,
      error: "Iterations must be a whole number of 1 or more",
    });
    expect(validateWholeNumber("-5", { min: 1, fieldName: "Iterations" })).toEqual({
      isValid: false,
      value: null,
      error: "Iterations must be a whole number of 1 or more",
    });
    expect(
      validateWholeNumber("-1", {
        allowEmpty: true,
        min: 0,
        fieldName: "Limit",
      }),
    ).toEqual({
      isValid: false,
      value: null,
      error: "Limit must be empty or a whole number of 0 or more",
    });
  });

  it("rejects values above maximum when maximum is defined", () => {
    expect(validateWholeNumber("15", { min: 1, max: 10, fieldName: "Attempts" })).toEqual({
      isValid: false,
      value: null,
      error: "Attempts must be a whole number from 1 to 10",
    });
  });

  it("allows any whole number >= min when no maximum is defined", () => {
    expect(validateWholeNumber("1000000", { min: 1, fieldName: "Timeout" })).toEqual({
      isValid: true,
      value: 1000000,
      error: null,
    });
  });

  it("rejects non-numeric and scientific notation strings", () => {
    expect(validateWholeNumber("abc", { min: 1, fieldName: "Iterations" })).toEqual({
      isValid: false,
      value: null,
      error: "Iterations must be a whole number of 1 or more",
    });
    expect(validateWholeNumber("1e3", { min: 1, fieldName: "Iterations" })).toEqual({
      isValid: false,
      value: null,
      error: "Iterations must be a whole number of 1 or more",
    });
    expect(validateWholeNumber("12px", { min: 1, fieldName: "Iterations" })).toEqual({
      isValid: false,
      value: null,
      error: "Iterations must be a whole number of 1 or more",
    });
  });

  it("accepts valid whole numbers including leading plus and whitespace", () => {
    expect(validateWholeNumber("30", { min: 1, fieldName: "Iterations" })).toEqual({
      isValid: true,
      value: 30,
      error: null,
    });
    expect(validateWholeNumber("+5", { min: 1, fieldName: "Iterations" })).toEqual({
      isValid: true,
      value: 5,
      error: null,
    });
    expect(validateWholeNumber("  12  ", { min: 1, fieldName: "Iterations" })).toEqual({
      isValid: true,
      value: 12,
      error: null,
    });
    expect(
      validateWholeNumber("0", {
        allowEmpty: true,
        min: 0,
        fieldName: "Limit",
      }),
    ).toEqual({
      isValid: true,
      value: 0,
      error: null,
    });
  });
});

describe("useWholeNumberSetting composable", () => {
  it("initializes draft with default value when node data is undefined and does not rewrite node", () => {
    const updateMock = vi.fn();
    const node = ref<WorkflowNode>({
      id: "node-1",
      type: "agent",
      position: { x: 0, y: 0 },
      data: { label: "Agent" },
    });

    const { draft, error } = useWholeNumberSetting({
      selectedNode: node,
      updateNodeData: updateMock,
      fieldKey: "maxToolIterations",
      defaultValue: 30,
      min: 1,
      fieldName: "Max tool iterations",
    });

    expect(draft.value).toBe("30");
    expect(error.value).toBeNull();
    expect(updateMock).not.toHaveBeenCalled();
  });

  it("preserves saved value as it is on open (e.g. imported string '15' or invalid '-5')", () => {
    const updateMock = vi.fn();
    const nodeValid = ref<WorkflowNode>({
      id: "node-valid",
      type: "agent",
      position: { x: 0, y: 0 },
      data: { label: "Agent", maxToolIterations: "15" as unknown as number },
    });

    const settingValid = useWholeNumberSetting({
      selectedNode: nodeValid,
      updateNodeData: updateMock,
      fieldKey: "maxToolIterations",
      defaultValue: 30,
      min: 1,
      fieldName: "Max tool iterations",
    });

    expect(settingValid.draft.value).toBe("15");
    expect(settingValid.error.value).toBeNull();
    expect(updateMock).not.toHaveBeenCalled();

    const nodeInvalid = ref<WorkflowNode>({
      id: "node-invalid",
      type: "agent",
      position: { x: 0, y: 0 },
      data: { label: "Agent", maxToolIterations: -5 },
    });

    const settingInvalid = useWholeNumberSetting({
      selectedNode: nodeInvalid,
      updateNodeData: updateMock,
      fieldKey: "maxToolIterations",
      defaultValue: 30,
      min: 1,
      fieldName: "Max tool iterations",
    });

    expect(settingInvalid.draft.value).toBe("-5");
    expect(settingInvalid.error.value).toBe("Max tool iterations must be a whole number of 1 or more");
    expect(updateMock).not.toHaveBeenCalled();
  });

  it("keeps draft and sets error on fractional input without updating node data", () => {
    const updateMock = vi.fn();
    const node = ref<WorkflowNode>({
      id: "node-1",
      type: "agent",
      position: { x: 0, y: 0 },
      data: { label: "Agent", maxToolIterations: 30 },
    });

    const { draft, error, handleInput } = useWholeNumberSetting({
      selectedNode: node,
      updateNodeData: updateMock,
      fieldKey: "maxToolIterations",
      defaultValue: 30,
      min: 1,
      fieldName: "Max tool iterations",
    });

    handleInput("2.9");
    expect(draft.value).toBe("2.9");
    expect(error.value).toBe("Max tool iterations must be a whole number of 1 or more");
    expect(updateMock).not.toHaveBeenCalled();
  });

  it("updates node data on blur only when input is valid whole number", () => {
    const updateMock = vi.fn((key: string, val: unknown) => {
      (node.value.data as Record<string, unknown>)[key] = val;
    });
    const node = ref<WorkflowNode>({
      id: "node-1",
      type: "agent",
      position: { x: 0, y: 0 },
      data: { label: "Agent", maxToolIterations: 30 },
    });

    const { draft, error, handleInput, handleBlur } = useWholeNumberSetting({
      selectedNode: node,
      updateNodeData: updateMock,
      fieldKey: "maxToolIterations",
      defaultValue: 30,
      min: 1,
      fieldName: "Max tool iterations",
    });

    handleInput("5");
    expect(draft.value).toBe("5");
    expect(error.value).toBeNull();
    expect(updateMock).not.toHaveBeenCalled();

    handleBlur();
    expect(updateMock).toHaveBeenCalledWith("maxToolIterations", 5);
    expect(node.value.data.maxToolIterations).toBe(5);
  });

  it("restores the last valid value on blur when current draft is invalid", () => {
    const updateMock = vi.fn();
    const node = ref<WorkflowNode>({
      id: "node-1",
      type: "agent",
      position: { x: 0, y: 0 },
      data: { label: "Agent", maxToolIterations: 30 },
    });

    const { draft, error, handleInput, handleBlur } = useWholeNumberSetting({
      selectedNode: node,
      updateNodeData: updateMock,
      fieldKey: "maxToolIterations",
      defaultValue: 30,
      min: 1,
      fieldName: "Max tool iterations",
    });

    handleInput("2.9");
    expect(draft.value).toBe("2.9");
    expect(error.value).not.toBeNull();

    handleBlur();
    expect(draft.value).toBe("30");
    expect(error.value).toBeNull();
    expect(updateMock).not.toHaveBeenCalled();
  });

  it("handles allowEmpty with emptyValue (DataTable limit)", () => {
    const updateMock = vi.fn((key: string, val: unknown) => {
      (node.value.data as Record<string, unknown>)[key] = val;
    });
    const node = ref<WorkflowNode>({
      id: "node-dt",
      type: "dataTable",
      position: { x: 0, y: 0 },
      data: { label: "DataTable", dataTableLimit: null },
    });

    const { draft, error, handleInput, handleBlur } = useWholeNumberSetting({
      selectedNode: node,
      updateNodeData: updateMock,
      fieldKey: "dataTableLimit",
      min: 0,
      allowEmpty: true,
      emptyValue: null,
      fieldName: "Limit",
    });

    expect(draft.value).toBe("");
    expect(error.value).toBeNull();

    // Partial/decimal input
    handleInput("2.9");
    expect(draft.value).toBe("2.9");
    expect(error.value).toBe("Limit must be empty or a whole number of 0 or more");
    expect(updateMock).not.toHaveBeenCalled();

    // Blur restores empty
    handleBlur();
    expect(draft.value).toBe("");
    expect(error.value).toBeNull();

    // Enter 0
    handleInput("0");
    expect(draft.value).toBe("0");
    expect(error.value).toBeNull();
    expect(updateMock).not.toHaveBeenCalled();
    handleBlur();
    expect(updateMock).toHaveBeenCalledWith("dataTableLimit", 0);

    // Enter empty again
    handleInput("");
    expect(draft.value).toBe("");
    expect(error.value).toBeNull();
    handleBlur();
    expect(updateMock).toHaveBeenCalledWith("dataTableLimit", null);
  });
});

describe("useIndexedWholeNumberSetting composable", () => {
  it("manages drafts and errors for indexed items (e.g. MCP connection timeouts)", () => {
    const mcpConnections = ref([
      { transport: "sse", timeoutSeconds: 30 },
      { transport: "stdio", timeoutSeconds: 60 },
    ]);
    const updateMock = vi.fn((index: number, val: number | null) => {
      mcpConnections.value[index].timeoutSeconds = val as number;
    });

    const { getDraft, getError, handleInput, handleBlur } = useIndexedWholeNumberSetting({
      getItems: () => mcpConnections.value,
      getItemValue: (conn: { timeoutSeconds?: number }) => conn?.timeoutSeconds,
      updateItemValue: updateMock,
      min: 1,
      defaultValue: 30,
      fieldName: "Timeout",
    });

    expect(getDraft(0)).toBe("30");
    expect(getError(0)).toBeNull();
    expect(getDraft(1)).toBe("60");
    expect(getError(1)).toBeNull();

    // Enter invalid 2.9 on connection 0
    handleInput(0, "2.9");
    expect(getDraft(0)).toBe("2.9");
    expect(getError(0)).toBe("Timeout must be a whole number of 1 or more");
    expect(updateMock).not.toHaveBeenCalled();

    // Blur on connection 0 restores 30
    handleBlur(0);
    expect(getDraft(0)).toBe("30");
    expect(getError(0)).toBeNull();

    // Enter valid 45 on connection 1
    handleInput(1, "45");
    expect(getDraft(1)).toBe("45");
    expect(getError(1)).toBeNull();
    expect(updateMock).not.toHaveBeenCalled();
    handleBlur(1);
    expect(updateMock).toHaveBeenCalledWith(1, 45);
  });
});
