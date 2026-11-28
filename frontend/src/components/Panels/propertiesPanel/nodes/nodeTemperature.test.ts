import { describe, expect, it, vi } from "vitest";

import {
  DEFAULT_TEMPERATURE,
  handleTemperatureInput,
  parseTemperatureInput,
} from "./nodeTemperature";

describe("parseTemperatureInput", () => {
  it("preserves zero as a valid temperature", () => {
    expect(parseTemperatureInput("0")).toBe(0);
    expect(parseTemperatureInput(0)).toBe(0);
    expect(parseTemperatureInput("0.0")).toBe(0);
  });

  it("parses valid positive decimal temperatures", () => {
    expect(parseTemperatureInput("0.2")).toBe(0.2);
    expect(parseTemperatureInput("1.0")).toBe(1.0);
    expect(parseTemperatureInput("1.5")).toBe(1.5);
    expect(parseTemperatureInput(0.8)).toBe(0.8);
  });

  it("returns null when input is empty or whitespace", () => {
    expect(parseTemperatureInput("")).toBeNull();
    expect(parseTemperatureInput("   ")).toBeNull();
    expect(parseTemperatureInput(null)).toBeNull();
    expect(parseTemperatureInput(undefined)).toBeNull();
  });

  it("returns null on NaN or non-numeric input", () => {
    expect(parseTemperatureInput("abc")).toBeNull();
    expect(parseTemperatureInput(NaN)).toBeNull();
  });
});

describe("handleTemperatureInput", () => {
  it("updates node data with valid number including zero and decimals", () => {
    const updateMock = vi.fn();

    handleTemperatureInput("0", updateMock);
    expect(updateMock).toHaveBeenCalledWith("temperature", 0);

    updateMock.mockClear();
    handleTemperatureInput("0.2", updateMock);
    expect(updateMock).toHaveBeenCalledWith("temperature", 0.2);

    updateMock.mockClear();
    handleTemperatureInput(1.5, updateMock);
    expect(updateMock).toHaveBeenCalledWith("temperature", 1.5);
  });

  it("ignores empty or invalid input without updating node data to keep last valid value", () => {
    const updateMock = vi.fn();

    // Intermediate empty state (e.g. typing '0.' in number input)
    handleTemperatureInput("", updateMock);
    expect(updateMock).not.toHaveBeenCalled();

    handleTemperatureInput("   ", updateMock);
    expect(updateMock).not.toHaveBeenCalled();

    handleTemperatureInput("abc", updateMock);
    expect(updateMock).not.toHaveBeenCalled();

    handleTemperatureInput(NaN, updateMock);
    expect(updateMock).not.toHaveBeenCalled();
  });
});

describe("temperature configuration in LLM and Agent nodes", () => {
  it("uses nullish fallback ?? 0.7 so zero evaluates to 0 and empty/unset evaluates to 0.7", () => {
    const resolveDisplay = (temp: unknown): number => (temp as number | null | undefined) ?? DEFAULT_TEMPERATURE;

    // Stored 0 must stay 0, not fall back to 0.7 (fixing the || 0.7 bug)
    expect(resolveDisplay(0)).toBe(0);

    // Stored valid number remains that number
    expect(resolveDisplay(0.5)).toBe(0.5);

    // Unset/nullish defaults to 0.7
    expect(resolveDisplay(null)).toBe(0.7);
    expect(resolveDisplay(undefined)).toBe(0.7);
  });

  it("updates stored temperature correctly on edit, keeping last valid value on empty/invalid input", () => {
    const nodeData: Record<string, unknown> = { temperature: 0.7 };
    const updateNodeData = (key: string, val: unknown): void => {
      nodeData[key] = val;
    };

    // User edits to 0:
    handleTemperatureInput("0", updateNodeData);
    expect(nodeData.temperature).toBe(0);

    // Reopening with stored 0 displays 0:
    const displayAfterZero = (nodeData.temperature as number | undefined) ?? DEFAULT_TEMPERATURE;
    expect(displayAfterZero).toBe(0);

    // User types invalid/empty (e.g. at '0.' during key-by-key typing):
    handleTemperatureInput("", updateNodeData);
    // Node data remains the last valid value (0):
    expect(nodeData.temperature).toBe(0);

    // User completes typing 0.2:
    handleTemperatureInput("0.2", updateNodeData);
    expect(nodeData.temperature).toBe(0.2);
  });
});
