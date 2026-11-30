import { ref } from "vue";
import { describe, expect, it, vi } from "vitest";

import type { WorkflowNode } from "@/types/workflow";
import {
  RETRY_ATTEMPTS_DEFAULT,
  RETRY_ATTEMPTS_MAX,
  RETRY_ATTEMPTS_MIN,
  RETRY_WAIT_DEFAULT,
  RETRY_WAIT_MAX,
  RETRY_WAIT_MIN,
  useNodeRetrySettings,
  validateRetrySetting,
} from "./nodeRetrySettings";

describe("validateRetrySetting", () => {
  it("rejects empty and whitespace-only input", () => {
    expect(
      validateRetrySetting("", RETRY_ATTEMPTS_MIN, RETRY_ATTEMPTS_MAX, "Max attempts"),
    ).toEqual({
      isValid: false,
      value: null,
      error: "Max attempts must be a whole number from 1 to 10",
    });
    expect(
      validateRetrySetting("   ", RETRY_WAIT_MIN, RETRY_WAIT_MAX, "Wait"),
    ).toEqual({
      isValid: false,
      value: null,
      error: "Wait must be a whole number from 1 to 60",
    });
  });

  it("rejects decimals including intermediate typing values", () => {
    expect(
      validateRetrySetting("2.5", RETRY_ATTEMPTS_MIN, RETRY_ATTEMPTS_MAX, "Max attempts"),
    ).toEqual({
      isValid: false,
      value: null,
      error: "Max attempts must be a whole number from 1 to 10",
    });
    expect(
      validateRetrySetting("2.", RETRY_ATTEMPTS_MIN, RETRY_ATTEMPTS_MAX, "Max attempts"),
    ).toEqual({
      isValid: false,
      value: null,
      error: "Max attempts must be a whole number from 1 to 10",
    });
    expect(
      validateRetrySetting("0.5", RETRY_WAIT_MIN, RETRY_WAIT_MAX, "Wait"),
    ).toEqual({
      isValid: false,
      value: null,
      error: "Wait must be a whole number from 1 to 60",
    });
    expect(
      validateRetrySetting("5.9", RETRY_WAIT_MIN, RETRY_WAIT_MAX, "Wait"),
    ).toEqual({
      isValid: false,
      value: null,
      error: "Wait must be a whole number from 1 to 60",
    });
  });

  it("rejects zero and negative numbers", () => {
    expect(
      validateRetrySetting("0", RETRY_ATTEMPTS_MIN, RETRY_ATTEMPTS_MAX, "Max attempts"),
    ).toEqual({
      isValid: false,
      value: null,
      error: "Max attempts must be a whole number from 1 to 10",
    });
    expect(
      validateRetrySetting("-1", RETRY_ATTEMPTS_MIN, RETRY_ATTEMPTS_MAX, "Max attempts"),
    ).toEqual({
      isValid: false,
      value: null,
      error: "Max attempts must be a whole number from 1 to 10",
    });
    expect(
      validateRetrySetting("0", RETRY_WAIT_MIN, RETRY_WAIT_MAX, "Wait"),
    ).toEqual({
      isValid: false,
      value: null,
      error: "Wait must be a whole number from 1 to 60",
    });
    expect(
      validateRetrySetting("-5", RETRY_WAIT_MIN, RETRY_WAIT_MAX, "Wait"),
    ).toEqual({
      isValid: false,
      value: null,
      error: "Wait must be a whole number from 1 to 60",
    });
  });

  it("rejects values above maximum", () => {
    expect(
      validateRetrySetting("11", RETRY_ATTEMPTS_MIN, RETRY_ATTEMPTS_MAX, "Max attempts"),
    ).toEqual({
      isValid: false,
      value: null,
      error: "Max attempts must be a whole number from 1 to 10",
    });
    expect(
      validateRetrySetting("61", RETRY_WAIT_MIN, RETRY_WAIT_MAX, "Wait"),
    ).toEqual({
      isValid: false,
      value: null,
      error: "Wait must be a whole number from 1 to 60",
    });
  });

  it("rejects non-numeric characters and exponential notations", () => {
    expect(
      validateRetrySetting("abc", RETRY_ATTEMPTS_MIN, RETRY_ATTEMPTS_MAX, "Max attempts"),
    ).toEqual({
      isValid: false,
      value: null,
      error: "Max attempts must be a whole number from 1 to 10",
    });
    expect(
      validateRetrySetting("1e2", RETRY_WAIT_MIN, RETRY_WAIT_MAX, "Wait"),
    ).toEqual({
      isValid: false,
      value: null,
      error: "Wait must be a whole number from 1 to 60",
    });
  });

  it("accepts valid positive integers within range", () => {
    expect(
      validateRetrySetting("1", RETRY_ATTEMPTS_MIN, RETRY_ATTEMPTS_MAX, "Max attempts"),
    ).toEqual({
      isValid: true,
      value: 1,
      error: null,
    });
    expect(
      validateRetrySetting("10", RETRY_ATTEMPTS_MIN, RETRY_ATTEMPTS_MAX, "Max attempts"),
    ).toEqual({
      isValid: true,
      value: 10,
      error: null,
    });
    expect(
      validateRetrySetting("+5", RETRY_WAIT_MIN, RETRY_WAIT_MAX, "Wait"),
    ).toEqual({
      isValid: true,
      value: 5,
      error: null,
    });
    expect(
      validateRetrySetting("60", RETRY_WAIT_MIN, RETRY_WAIT_MAX, "Wait"),
    ).toEqual({
      isValid: true,
      value: 60,
      error: null,
    });
  });
});

describe("useNodeRetrySettings composable", () => {
  function createTestNode(
    id: string,
    retryMaxAttempts?: unknown,
    retryWaitSeconds?: unknown,
  ): WorkflowNode {
    return {
      id,
      type: "http",
      position: { x: 0, y: 0 },
      data: {
        label: "Http Node",
        retryEnabled: true,
        ...(retryMaxAttempts !== undefined ? { retryMaxAttempts } : {}),
        ...(retryWaitSeconds !== undefined ? { retryWaitSeconds } : {}),
      },
    } as WorkflowNode;
  }

  it("initializes drafts with defaults when settings are unset", () => {
    const node = ref<WorkflowNode | null>(createTestNode("node-1"));
    const updateMock = vi.fn();

    const { attemptsDraft, attemptsError, waitDraft, waitError } = useNodeRetrySettings(
      node,
      updateMock,
    );

    expect(attemptsDraft.value).toBe(String(RETRY_ATTEMPTS_DEFAULT));
    expect(attemptsError.value).toBeNull();
    expect(waitDraft.value).toBe(String(RETRY_WAIT_DEFAULT));
    expect(waitError.value).toBeNull();
    expect(updateMock).not.toHaveBeenCalled();
  });

  it("initializes drafts with stored values and validates existing invalid zero without fallback replacement", () => {
    const node = ref<WorkflowNode | null>(createTestNode("node-zero", 0, 0));
    const updateMock = vi.fn();

    const { attemptsDraft, attemptsError, waitDraft, waitError } = useNodeRetrySettings(
      node,
      updateMock,
    );

    expect(attemptsDraft.value).toBe("0");
    expect(attemptsError.value).toBe("Max attempts must be a whole number from 1 to 10");
    expect(waitDraft.value).toBe("0");
    expect(waitError.value).toBe("Wait must be a whole number from 1 to 60");
    expect(updateMock).not.toHaveBeenCalled();
  });

  it("updates stored values on valid integer input", () => {
    const node = ref<WorkflowNode | null>(createTestNode("node-1", 3, 5));
    const updateMock = vi.fn((key: string, val: unknown) => {
      (node.value!.data as Record<string, unknown>)[key] = val;
    });

    const {
      attemptsDraft,
      attemptsError,
      waitDraft,
      waitError,
      handleAttemptsInput,
      handleWaitInput,
    } = useNodeRetrySettings(node, updateMock);

    handleAttemptsInput("7");
    expect(attemptsDraft.value).toBe("7");
    expect(attemptsError.value).toBeNull();
    expect(updateMock).toHaveBeenCalledWith("retryMaxAttempts", 7);

    handleWaitInput("30");
    expect(waitDraft.value).toBe("30");
    expect(waitError.value).toBeNull();
    expect(updateMock).toHaveBeenCalledWith("retryWaitSeconds", 30);
  });

  it("rejects zero, negative and decimal input without updating stored workflow data", () => {
    const node = ref<WorkflowNode | null>(createTestNode("node-1", 3, 5));
    const updateMock = vi.fn((key: string, val: unknown) => {
      (node.value!.data as Record<string, unknown>)[key] = val;
    });

    const {
      attemptsDraft,
      attemptsError,
      waitDraft,
      waitError,
      handleAttemptsInput,
      handleWaitInput,
    } = useNodeRetrySettings(node, updateMock);

    // Zero
    handleAttemptsInput("0");
    expect(attemptsDraft.value).toBe("0");
    expect(attemptsError.value).toBe("Max attempts must be a whole number from 1 to 10");
    expect(updateMock).not.toHaveBeenCalled();
    expect(node.value?.data.retryMaxAttempts).toBe(3);

    // Negative
    handleWaitInput("-2");
    expect(waitDraft.value).toBe("-2");
    expect(waitError.value).toBe("Wait must be a whole number from 1 to 60");
    expect(updateMock).not.toHaveBeenCalled();
    expect(node.value?.data.retryWaitSeconds).toBe(5);

    // Decimal
    handleAttemptsInput("2.5");
    expect(attemptsDraft.value).toBe("2.5");
    expect(attemptsError.value).toBe("Max attempts must be a whole number from 1 to 10");
    expect(updateMock).not.toHaveBeenCalled();
    expect(node.value?.data.retryMaxAttempts).toBe(3);

    // Intermediate empty
    handleWaitInput("");
    expect(waitDraft.value).toBe("");
    expect(waitError.value).toBe("Wait must be a whole number from 1 to 60");
    expect(updateMock).not.toHaveBeenCalled();
    expect(node.value?.data.retryWaitSeconds).toBe(5);
  });

  it("restores the last valid value on blur when input is invalid or incomplete", () => {
    const node = ref<WorkflowNode | null>(createTestNode("node-1", 4, 10));
    const updateMock = vi.fn();

    const {
      attemptsDraft,
      attemptsError,
      waitDraft,
      waitError,
      handleAttemptsInput,
      handleAttemptsBlur,
      handleWaitInput,
      handleWaitBlur,
    } = useNodeRetrySettings(node, updateMock);

    // Type invalid attempts and blur
    handleAttemptsInput("0");
    expect(attemptsDraft.value).toBe("0");
    expect(attemptsError.value).toBe("Max attempts must be a whole number from 1 to 10");

    handleAttemptsBlur();
    expect(attemptsDraft.value).toBe("4");
    expect(attemptsError.value).toBeNull();

    // Type empty wait and blur
    handleWaitInput("");
    expect(waitDraft.value).toBe("");
    expect(waitError.value).toBe("Wait must be a whole number from 1 to 60");

    handleWaitBlur();
    expect(waitDraft.value).toBe("10");
    expect(waitError.value).toBeNull();
  });

  it("synchronizes local input state when selected node changes", () => {
    const node = ref<WorkflowNode | null>(createTestNode("node-1", 3, 5));
    const updateMock = vi.fn();

    const {
      attemptsDraft,
      attemptsError,
      waitDraft,
      waitError,
      handleAttemptsInput,
    } = useNodeRetrySettings(node, updateMock);

    handleAttemptsInput("0");
    expect(attemptsDraft.value).toBe("0");
    expect(attemptsError.value).toBe("Max attempts must be a whole number from 1 to 10");

    // Switch selected node to node-2
    node.value = createTestNode("node-2", 8, 20);

    expect(attemptsDraft.value).toBe("8");
    expect(attemptsError.value).toBeNull();
    expect(waitDraft.value).toBe("20");
    expect(waitError.value).toBeNull();
  });

  it("reverts intermediate prefix to focused baseline value when input becomes invalid", () => {
    const node = ref<WorkflowNode | null>(createTestNode("node-1", 3, 5));
    const updateMock = vi.fn((key: string, val: unknown) => {
      (node.value!.data as Record<string, unknown>)[key] = val;
    });

    const {
      attemptsDraft,
      attemptsError,
      waitDraft,
      waitError,
      handleAttemptsInput,
      handleAttemptsBlur,
      handleAttemptsFocus,
      handleWaitInput,
      handleWaitBlur,
      handleWaitFocus,
    } = useNodeRetrySettings(node, updateMock);

    handleAttemptsFocus();
    handleWaitFocus();

    // Type valid '7' -> immediately saved
    handleAttemptsInput("7");
    expect(attemptsDraft.value).toBe("7");
    expect(attemptsError.value).toBeNull();
    expect(updateMock).toHaveBeenCalledWith("retryMaxAttempts", 7);
    expect(node.value?.data.retryMaxAttempts).toBe(7);

    // Type invalid '7.' -> immediately reverts to baseline 3
    handleAttemptsInput("7.");
    expect(attemptsDraft.value).toBe("7.");
    expect(attemptsError.value).toBe("Max attempts must be a whole number from 1 to 10");
    expect(updateMock).toHaveBeenCalledWith("retryMaxAttempts", 3);
    expect(node.value?.data.retryMaxAttempts).toBe(3);

    handleAttemptsBlur();
    expect(attemptsDraft.value).toBe("3");
    expect(attemptsError.value).toBeNull();
    expect(node.value?.data.retryMaxAttempts).toBe(3);

    // Wait duration: type '12' -> saved, then '12.5' -> reverts to baseline 5
    handleWaitInput("12");
    expect(waitDraft.value).toBe("12");
    expect(waitError.value).toBeNull();
    expect(updateMock).toHaveBeenCalledWith("retryWaitSeconds", 12);
    expect(node.value?.data.retryWaitSeconds).toBe(12);

    handleWaitInput("12.5");
    expect(waitDraft.value).toBe("12.5");
    expect(waitError.value).toBe("Wait must be a whole number from 1 to 60");
    expect(updateMock).toHaveBeenCalledWith("retryWaitSeconds", 5);
    expect(node.value?.data.retryWaitSeconds).toBe(5);

    handleWaitBlur();
    expect(waitDraft.value).toBe("5");
    expect(waitError.value).toBeNull();
    expect(node.value?.data.retryWaitSeconds).toBe(5);
  });

  it("does not write to node data on blur when draft was not changed (focus and blur without typing)", () => {
    // Node with unset retry settings (both undefined)
    const node = ref<WorkflowNode | null>(createTestNode("node-1", undefined, undefined));
    const updateMock = vi.fn();

    const {
      attemptsDraft,
      waitDraft,
      handleAttemptsBlur,
      handleAttemptsFocus,
      handleWaitBlur,
      handleWaitFocus,
    } = useNodeRetrySettings(node, updateMock);

    expect(attemptsDraft.value).toBe("3");
    expect(waitDraft.value).toBe("5");

    handleAttemptsFocus();
    handleAttemptsBlur();
    expect(updateMock).not.toHaveBeenCalled();
    expect(node.value?.data.retryMaxAttempts).toBeUndefined();

    handleWaitFocus();
    handleWaitBlur();
    expect(updateMock).not.toHaveBeenCalled();
    expect(node.value?.data.retryWaitSeconds).toBeUndefined();
  });
});
