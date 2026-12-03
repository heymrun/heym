import { ref } from "vue";
import { describe, expect, it, vi } from "vitest";

import type { WorkflowNode } from "@/types/workflow";

import {
  DEFAULT_TEMPERATURE,
  TEMPERATURE_ERROR_MESSAGE,
  handleTemperatureInput,
  parseTemperatureInput,
  useTemperatureSetting,
  validateTemperatureInput,
} from "./nodeTemperature";

describe("parseTemperatureInput and validateTemperatureInput", () => {
  it("accepts the 0 and 2 boundaries", () => {
    expect(parseTemperatureInput("0")).toBe(0);
    expect(parseTemperatureInput(0)).toBe(0);
    expect(parseTemperatureInput("0.0")).toBe(0);
    expect(parseTemperatureInput("2")).toBe(2);
    expect(parseTemperatureInput(2)).toBe(2);
    expect(parseTemperatureInput("2.0")).toBe(2);
    expect(validateTemperatureInput("0")).toEqual({ isValid: true, value: 0, error: null });
    expect(validateTemperatureInput("2")).toEqual({ isValid: true, value: 2, error: null });
  });

  it("parses valid decimal temperatures within 0 to 2", () => {
    expect(parseTemperatureInput("0.2")).toBe(0.2);
    expect(parseTemperatureInput("1.0")).toBe(1.0);
    expect(parseTemperatureInput("1.5")).toBe(1.5);
    expect(parseTemperatureInput(0.8)).toBe(0.8);
  });

  it("rejects out-of-range and scientific-notation inputs", () => {
    for (const bad of ["3", 3, "2.01", 2.01, "-1", -1, "-0.1", -0.1, "1e1", "1e0"]) {
      expect(parseTemperatureInput(bad)).toBeNull();
      expect(validateTemperatureInput(bad)).toEqual({
        isValid: false,
        value: null,
        error: TEMPERATURE_ERROR_MESSAGE,
      });
    }
  });

  it("returns null when input is empty or whitespace", () => {
    expect(parseTemperatureInput("")).toBeNull();
    expect(parseTemperatureInput("   ")).toBeNull();
    expect(parseTemperatureInput(null)).toBeNull();
    expect(parseTemperatureInput(undefined)).toBeNull();
  });

  it("returns null on NaN, Infinity, or non-numeric input", () => {
    expect(parseTemperatureInput("abc")).toBeNull();
    expect(parseTemperatureInput("1.5abc")).toBeNull();
    expect(parseTemperatureInput(NaN)).toBeNull();
    expect(parseTemperatureInput(Infinity)).toBeNull();
    expect(parseTemperatureInput(-Infinity)).toBeNull();
  });
});

describe("handleTemperatureInput", () => {
  it("updates node data with valid number including 0, decimals, and 2", () => {
    const updateMock = vi.fn();

    handleTemperatureInput("0", updateMock);
    expect(updateMock).toHaveBeenCalledWith("temperature", 0);

    updateMock.mockClear();
    handleTemperatureInput("0.2", updateMock);
    expect(updateMock).toHaveBeenCalledWith("temperature", 0.2);

    updateMock.mockClear();
    handleTemperatureInput("2", updateMock);
    expect(updateMock).toHaveBeenCalledWith("temperature", 2);
  });

  it("ignores empty, invalid, or out-of-range input without updating node data", () => {
    const updateMock = vi.fn();

    for (const bad of ["", "   ", "abc", NaN, "3", "2.01", "-1", "-0.1", "1e1"]) {
      handleTemperatureInput(bad, updateMock);
      expect(updateMock).not.toHaveBeenCalled();
    }
  });
});

describe("useTemperatureSetting composable", () => {
  it("initializes draft with default 0.7 when undefined without rewriting node data", () => {
    const updateMock = vi.fn();
    const node = ref<WorkflowNode>({
      id: "llm-1",
      type: "llm",
      position: { x: 0, y: 0 },
      data: { label: "LLM" },
    });

    const { draft, error } = useTemperatureSetting({
      selectedNode: node,
      updateNodeData: updateMock,
    });

    expect(draft.value).toBe(String(DEFAULT_TEMPERATURE));
    expect(error.value).toBeNull();
    expect(updateMock).not.toHaveBeenCalled();
  });

  it("allows 0 and 2 boundaries and key-by-key 0.2 typing", () => {
    const node = ref<WorkflowNode>({
      id: "agent-1",
      type: "agent",
      position: { x: 0, y: 0 },
      data: { label: "Agent", temperature: 0.7 },
    });
    const updateMock = vi.fn((key: string, val: unknown) => {
      (node.value.data as Record<string, unknown>)[key] = val;
    });

    const { draft, error, handleFocus, handleInput, handleBlur } = useTemperatureSetting({
      selectedNode: node,
      updateNodeData: updateMock,
    });

    handleFocus();
    handleInput("0");
    expect(draft.value).toBe("0");
    expect(error.value).toBeNull();
    expect(node.value.data.temperature).toBe(0);

    // Intermediate empty string from <input type="number"> at "0." reverts temporarily to focus baseline
    // and then commits 0.2 cleanly when "2" arrives.
    handleInput("");
    expect(error.value).toBe(TEMPERATURE_ERROR_MESSAGE);
    handleInput("0.2");
    expect(draft.value).toBe("0.2");
    expect(error.value).toBeNull();
    expect(node.value.data.temperature).toBe(0.2);
    handleBlur();

    handleFocus();
    handleInput("2");
    expect(draft.value).toBe("2");
    expect(error.value).toBeNull();
    expect(node.value.data.temperature).toBe(2);
    handleBlur();
  });

  it("does not leave 2 saved when typing 25 and restores baseline on blur", () => {
    const node = ref<WorkflowNode>({
      id: "llm-1",
      type: "llm",
      position: { x: 0, y: 0 },
      data: { label: "LLM", temperature: 0.7 },
    });
    const updateMock = vi.fn((key: string, val: unknown) => {
      (node.value.data as Record<string, unknown>)[key] = val;
    });

    const { draft, error, handleFocus, handleInput, handleBlur } = useTemperatureSetting({
      selectedNode: node,
      updateNodeData: updateMock,
    });

    handleFocus();

    // First keystroke '2' is valid and writes 2
    handleInput("2");
    expect(draft.value).toBe("2");
    expect(error.value).toBeNull();
    expect(node.value.data.temperature).toBe(2);

    // Second keystroke '5' makes '25' -> invalid; node immediately reverts to focused baseline 0.7
    handleInput("25");
    expect(draft.value).toBe("25");
    expect(error.value).toBe(TEMPERATURE_ERROR_MESSAGE);
    expect(node.value.data.temperature).toBe(0.7);

    // Blur restores '0.7' in the field and clears the error
    handleBlur();
    expect(draft.value).toBe("0.7");
    expect(error.value).toBeNull();
    expect(node.value.data.temperature).toBe(0.7);
  });

  it("rejects 3, 2.01, -1, -0.1, and 1e1 while retaining baseline and restoring on blur", () => {
    const node = ref<WorkflowNode>({
      id: "llm-1",
      type: "llm",
      position: { x: 0, y: 0 },
      data: { label: "LLM", temperature: 0.5 },
    });
    const updateMock = vi.fn((key: string, val: unknown) => {
      (node.value.data as Record<string, unknown>)[key] = val;
    });

    const { draft, error, handleFocus, handleInput, handleBlur } = useTemperatureSetting({
      selectedNode: node,
      updateNodeData: updateMock,
    });

    for (const bad of ["3", "2.01", "-1", "-0.1", "1e1"]) {
      handleFocus();
      handleInput(bad);
      expect(draft.value).toBe(bad);
      expect(error.value).toBe(TEMPERATURE_ERROR_MESSAGE);
      expect(node.value.data.temperature).toBe(0.5);

      handleBlur();
      expect(draft.value).toBe("0.5");
      expect(error.value).toBeNull();
      expect(node.value.data.temperature).toBe(0.5);
    }
    expect(updateMock).not.toHaveBeenCalled();
  });

  it("preserves a pre-existing saved temperature above 2 without marking workflow dirty", () => {
    const updateMock = vi.fn();
    const node = ref<WorkflowNode>({
      id: "imported-llm",
      type: "llm",
      position: { x: 0, y: 0 },
      data: { label: "Imported LLM", temperature: 3 },
    });

    const { draft, error, handleFocus, handleInput, handleBlur } = useTemperatureSetting({
      selectedNode: node,
      updateNodeData: updateMock,
    });

    expect(draft.value).toBe("3");
    expect(error.value).toBe(TEMPERATURE_ERROR_MESSAGE);
    expect(updateMock).not.toHaveBeenCalled();
    expect(node.value.data.temperature).toBe(3);

    // Focus and blur without editing must not rewrite saved 3
    handleFocus();
    handleBlur();
    expect(draft.value).toBe("3");
    expect(updateMock).not.toHaveBeenCalled();
    expect(node.value.data.temperature).toBe(3);

    // Typing another invalid value and blurring restores saved 3 without rewriting
    handleFocus();
    handleInput("4");
    expect(updateMock).not.toHaveBeenCalled();
    handleBlur();
    expect(draft.value).toBe("3");
    expect(node.value.data.temperature).toBe(3);
    expect(updateMock).not.toHaveBeenCalled();
  });
});
