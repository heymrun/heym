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

  it("validates ranges with min and max (e.g. Codex and OpenCode Go timeouts 60 to 21600)", () => {
    expect(
      validateWholeNumber("59", { min: 60, max: 21600, fieldName: "Timeout" }),
    ).toEqual({
      isValid: false,
      value: null,
      error: "Timeout must be a whole number from 60 to 21600",
    });

    expect(
      validateWholeNumber("60", { min: 60, max: 21600, fieldName: "Timeout" }),
    ).toEqual({
      isValid: true,
      value: 60,
      error: null,
    });

    expect(
      validateWholeNumber("3600", { min: 60, max: 21600, fieldName: "Timeout" }),
    ).toEqual({
      isValid: true,
      value: 3600,
      error: null,
    });

    expect(
      validateWholeNumber("21600", { min: 60, max: 21600, fieldName: "Timeout" }),
    ).toEqual({
      isValid: true,
      value: 21600,
      error: null,
    });

    expect(
      validateWholeNumber("21601", { min: 60, max: 21600, fieldName: "Timeout" }),
    ).toEqual({
      isValid: false,
      value: null,
      error: "Timeout must be a whole number from 60 to 21600",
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

  it("keeps draft and sets error on fractional input without updating node data when starting from baseline", () => {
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

  it("writes valid values to node data while typing and updates baseline on blur", () => {
    const node = ref<WorkflowNode>({
      id: "node-1",
      type: "agent",
      position: { x: 0, y: 0 },
      data: { label: "Agent", maxToolIterations: 30 },
    });
    const updateMock = vi.fn((key: string, val: unknown) => {
      (node.value.data as Record<string, unknown>)[key] = val;
    });

    const { draft, error, handleInput, handleBlur, handleFocus } = useWholeNumberSetting({
      selectedNode: node,
      updateNodeData: updateMock,
      fieldKey: "maxToolIterations",
      defaultValue: 30,
      min: 1,
      fieldName: "Max tool iterations",
    });

    handleFocus();
    handleInput("5");
    expect(draft.value).toBe("5");
    expect(error.value).toBeNull();
    expect(updateMock).toHaveBeenCalledWith("maxToolIterations", 5);
    expect(node.value.data.maxToolIterations).toBe(5);

    handleBlur();
    expect(node.value.data.maxToolIterations).toBe(5);
  });

  it("reverts intermediate prefix to focused baseline value when input becomes invalid", () => {
    const node = ref<WorkflowNode>({
      id: "node-1",
      type: "agent",
      position: { x: 0, y: 0 },
      data: { label: "Agent", maxToolIterations: 30 },
    });
    const updateMock = vi.fn((key: string, val: unknown) => {
      (node.value.data as Record<string, unknown>)[key] = val;
    });

    const { draft, error, handleInput, handleBlur, handleFocus } = useWholeNumberSetting({
      selectedNode: node,
      updateNodeData: updateMock,
      fieldKey: "maxToolIterations",
      defaultValue: 30,
      min: 1,
      fieldName: "Max tool iterations",
    });

    handleFocus();

    // User types '2' -> valid whole number, immediately written to node data
    handleInput("2");
    expect(draft.value).toBe("2");
    expect(error.value).toBeNull();
    expect(updateMock).toHaveBeenCalledWith("maxToolIterations", 2);
    expect(node.value.data.maxToolIterations).toBe(2);

    // User types '.' -> invalid '2.', immediately reverts node data to baseline 30
    handleInput("2.");
    expect(draft.value).toBe("2.");
    expect(error.value).toBe("Max tool iterations must be a whole number of 1 or more");
    expect(updateMock).toHaveBeenCalledWith("maxToolIterations", 30);
    expect(node.value.data.maxToolIterations).toBe(30);

    // User types '9' -> invalid '2.9', node data remains baseline 30
    handleInput("2.9");
    expect(draft.value).toBe("2.9");
    expect(error.value).toBe("Max tool iterations must be a whole number of 1 or more");
    expect(node.value.data.maxToolIterations).toBe(30);

    // User blurs -> draft restores to baseline 30, error cleared, prefix 2 was never left behind
    handleBlur();
    expect(draft.value).toBe("30");
    expect(error.value).toBeNull();
    expect(node.value.data.maxToolIterations).toBe(30);
  });

  it("supports zeroAsEmpty so a saved limit of 0 opens as empty string without error", () => {
    const updateMock = vi.fn((key: string, val: unknown) => {
      (nodeZero.value.data as Record<string, unknown>)[key] = val;
    });

    const nodeZero = ref<WorkflowNode>({
      id: "node-grist-zero",
      type: "grist",
      position: { x: 0, y: 0 },
      data: { label: "Grist", gristLimit: 0 },
    });

    const settingZero = useWholeNumberSetting({
      selectedNode: nodeZero,
      updateNodeData: updateMock,
      fieldKey: "gristLimit",
      min: 1,
      allowEmpty: true,
      emptyValue: "",
      zeroAsEmpty: true,
      fieldName: "Limit",
    });

    expect(settingZero.draft.value).toBe("");
    expect(settingZero.error.value).toBeNull();
    expect(updateMock).not.toHaveBeenCalled();

    // String "0" also opens as empty
    const nodeStrZero = ref<WorkflowNode>({
      id: "node-grist-str-zero",
      type: "grist",
      position: { x: 0, y: 0 },
      data: { label: "Grist", gristLimit: "0" as unknown as number },
    });

    const settingStrZero = useWholeNumberSetting({
      selectedNode: nodeStrZero,
      updateNodeData: updateMock,
      fieldKey: "gristLimit",
      min: 1,
      allowEmpty: true,
      emptyValue: "",
      zeroAsEmpty: true,
      fieldName: "Limit",
    });

    expect(settingStrZero.draft.value).toBe("");
    expect(settingStrZero.error.value).toBeNull();

    // Typing 0 is rejected because min is 1
    settingZero.handleInput("0");
    expect(settingZero.draft.value).toBe("0");
    expect(settingZero.error.value).toBe("Limit must be empty or a whole number of 1 or more");

    // Clearing to empty string is valid and saves emptyValue
    settingZero.handleInput("");
    expect(settingZero.draft.value).toBe("");
    expect(settingZero.error.value).toBeNull();
    expect(updateMock).toHaveBeenCalledWith("gristLimit", "");
  });

  it("handles allowEmpty with emptyValue (DataTable limit)", () => {
    const node = ref<WorkflowNode>({
      id: "node-dt",
      type: "dataTable",
      position: { x: 0, y: 0 },
      data: { label: "DataTable", dataTableLimit: null },
    });
    const updateMock = vi.fn((key: string, val: unknown) => {
      (node.value.data as Record<string, unknown>)[key] = val;
    });

    const { draft, error, handleInput, handleBlur, handleFocus } = useWholeNumberSetting({
      selectedNode: node,
      updateNodeData: updateMock,
      fieldKey: "dataTableLimit",
      min: 0,
      allowEmpty: true,
      emptyValue: null,
      fieldName: "Limit",
    });

    handleFocus();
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

    // Enter 0 while typing writes 0 immediately
    handleInput("0");
    expect(draft.value).toBe("0");
    expect(error.value).toBeNull();
    expect(updateMock).toHaveBeenCalledWith("dataTableLimit", 0);

    handleBlur();
    expect(node.value.data.dataTableLimit).toBe(0);

    // Enter empty again writes null immediately
    handleInput("");
    expect(draft.value).toBe("");
    expect(error.value).toBeNull();
    expect(updateMock).toHaveBeenCalledWith("dataTableLimit", null);
  });

  it("does not write to node data on blur when draft was not changed (focus and blur without typing)", () => {
    // 1. Missing key with default value (e.g. maxToolIterations on Agent node)
    const agentNode = ref<WorkflowNode>({
      id: "agent-1",
      type: "agent",
      position: { x: 0, y: 0 },
      data: { label: "Agent" },
    });
    const agentUpdate = vi.fn();
    const agentSetting = useWholeNumberSetting({
      selectedNode: agentNode,
      updateNodeData: agentUpdate,
      fieldKey: "maxToolIterations",
      defaultValue: 30,
      min: 1,
    });

    expect(agentSetting.draft.value).toBe("30");
    agentSetting.handleFocus();
    agentSetting.handleBlur();
    expect(agentUpdate).not.toHaveBeenCalled();
    expect(agentNode.value.data.maxToolIterations).toBeUndefined();

    // 2. Grist limit saved as 0 opens as empty string, blur must not write "" or null
    const gristNode = ref<WorkflowNode>({
      id: "grist-1",
      type: "grist",
      position: { x: 0, y: 0 },
      data: { label: "Grist", gristLimit: 0 },
    });
    const gristUpdate = vi.fn();
    const gristSetting = useWholeNumberSetting({
      selectedNode: gristNode,
      updateNodeData: gristUpdate,
      fieldKey: "gristLimit",
      min: 1,
      allowEmpty: true,
      emptyValue: null,
      zeroAsEmpty: true,
    });

    expect(gristSetting.draft.value).toBe("");
    gristSetting.handleFocus();
    gristSetting.handleBlur();
    expect(gristUpdate).not.toHaveBeenCalled();
    expect(gristNode.value.data.gristLimit).toBe(0);

    // 3. MCP Call timeout where setter builds connection object
    const mcpNode = ref<WorkflowNode>({
      id: "mcp-1",
      type: "mcpCall",
      position: { x: 0, y: 0 },
      data: {
        label: "MCP",
        connection: { id: "conn-1", transport: "stdio" } as unknown as WorkflowNode["data"]["connection"],
      },
    });
    const mcpUpdate = vi.fn();
    const mcpSetting = useWholeNumberSetting({
      getter: () => (mcpNode.value.data.connection as Record<string, unknown> | undefined)?.timeoutSeconds,
      setter: (val) => {
        mcpUpdate("connection", {
          ...(mcpNode.value.data.connection as Record<string, unknown> | undefined),
          timeoutSeconds: val,
        });
      },
      nodeId: () => mcpNode.value.id,
      min: 1,
      defaultValue: 30,
      fieldName: "Timeout",
    });

    expect(mcpSetting.draft.value).toBe("30");
    mcpSetting.handleFocus();
    mcpSetting.handleBlur();
    expect(mcpUpdate).not.toHaveBeenCalled();
  });

  it("does not show an error on untouched empty required fields before typing, but still validates non-empty saved values", () => {
    const updateMock = vi.fn();
    const emptyNode = ref<WorkflowNode>({
      id: "drive-empty",
      type: "drive",
      position: { x: 0, y: 0 },
      data: { label: "Drive", driveOperation: "setTtl" },
    });

    const setting = useWholeNumberSetting({
      selectedNode: emptyNode,
      updateNodeData: updateMock,
      fieldKey: "driveTtlHours",
      min: 1,
      fieldName: "TTL (Hours)",
    });

    expect(setting.draft.value).toBe("");
    expect(setting.error.value).toBeNull();
    expect(updateMock).not.toHaveBeenCalled();

    setting.handleFocus();
    setting.handleBlur();
    expect(setting.error.value).toBeNull();
    expect(updateMock).not.toHaveBeenCalled();

    setting.handleFocus();
    setting.handleInput("0");
    expect(setting.error.value).toBe("TTL (Hours) must be a whole number of 1 or more");

    setting.handleBlur();
    expect(setting.draft.value).toBe("");
    expect(setting.error.value).toBeNull();

    // Non-empty invalid saved value still surfaces an error on open
    emptyNode.value = {
      id: "drive-invalid",
      type: "drive",
      position: { x: 0, y: 0 },
      data: { label: "Drive", driveOperation: "setTtl", driveTtlHours: 0.5 },
    };
    expect(setting.draft.value).toBe("0.5");
    expect(setting.error.value).toBe("TTL (Hours) must be a whole number of 1 or more");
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

    const { getDraft, getError, handleInput, handleBlur, handleFocus } = useIndexedWholeNumberSetting({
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

    // Focus and enter invalid 2.9 on connection 0
    handleFocus(0);
    handleInput(0, "2.9");
    expect(getDraft(0)).toBe("2.9");
    expect(getError(0)).toBe("Timeout must be a whole number of 1 or more");
    expect(updateMock).not.toHaveBeenCalled();

    // Blur on connection 0 restores 30
    handleBlur(0);
    expect(getDraft(0)).toBe("30");
    expect(getError(0)).toBeNull();

    // Focus and enter valid 45 on connection 1
    handleFocus(1);
    handleInput(1, "45");
    expect(getDraft(1)).toBe("45");
    expect(getError(1)).toBeNull();
    expect(updateMock).toHaveBeenCalledWith(1, 45);

    // Enter invalid 45.5 -> reverts to baseline 60
    handleInput(1, "45.5");
    expect(getDraft(1)).toBe("45.5");
    expect(getError(1)).toBe("Timeout must be a whole number of 1 or more");
    expect(updateMock).toHaveBeenCalledWith(1, 60);

    handleBlur(1);
    expect(getDraft(1)).toBe("60");
    expect(getError(1)).toBeNull();
  });
});
