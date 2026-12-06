import { ref } from "vue";
import { describe, expect, it, vi } from "vitest";

import type { PlaywrightStep, WorkflowNode } from "@/types/workflow";
import { WAIT_MAX_DURATION_MS } from "@/lib/waitNode";
import { useIndexedWholeNumberSetting, useWholeNumberSetting } from "../wholeNumberSetting";
import { usePlaywrightWholeNumberFields } from "./usePlaywrightWholeNumberFields";
import { S3_LIST_OBJECTS_MAX_KEYS, useS3MaxKeysField } from "./useS3MaxKeysField";

function makeNode(type: string, data: Record<string, unknown>, id = `${type}-1`): WorkflowNode {
  return {
    id,
    type,
    position: { x: 0, y: 0 },
    data: { label: type, ...data },
  } as WorkflowNode;
}

describe("Redis, RabbitMQ, and Wait whole-number fields", () => {
  it("Redis TTL allows empty and 0 (visible), rejects 1e3, 12.9, -1", () => {
    const node = ref<WorkflowNode | null>(makeNode("redis", { redisTtl: 0 }));
    const updateNodeData = vi.fn((key: string, value: unknown) => {
      node.value = makeNode("redis", { ...node.value?.data, [key]: value });
    });

    const field = useWholeNumberSetting<number | null>({
      selectedNode: node,
      updateNodeData,
      fieldKey: "redisTtl",
      min: 0,
      allowEmpty: true,
      emptyValue: null,
      fieldName: "TTL (seconds)",
    });

    expect(field.draft.value).toBe("0");
    expect(field.error.value).toBeNull();
    expect(updateNodeData).not.toHaveBeenCalled();

    for (const bad of ["1e3", "12.9", "-1"]) {
      field.handleFocus();
      field.handleInput(bad);
      expect(field.error.value).toBe("TTL (seconds) must be empty or a whole number of 0 or more");
      field.handleBlur();
      expect(field.draft.value).toBe("0");
    }

    field.handleFocus();
    field.handleInput("");
    expect(field.error.value).toBeNull();
    expect(updateNodeData).toHaveBeenCalledWith("redisTtl", null);
  });

  it("RabbitMQ Delay allows empty and 0 (visible), rejects 1e3, 12.9, -1", () => {
    const node = ref<WorkflowNode | null>(makeNode("rabbitmq", { rabbitmqDelayMs: 0 }));
    const updateNodeData = vi.fn((key: string, value: unknown) => {
      node.value = makeNode("rabbitmq", { ...node.value?.data, [key]: value });
    });

    const field = useWholeNumberSetting<number | null>({
      selectedNode: node,
      updateNodeData,
      fieldKey: "rabbitmqDelayMs",
      min: 0,
      allowEmpty: true,
      emptyValue: null,
      fieldName: "Delay (ms)",
    });

    expect(field.draft.value).toBe("0");
    expect(field.error.value).toBeNull();

    for (const bad of ["1e3", "12.9", "-1"]) {
      field.handleFocus();
      field.handleInput(bad);
      expect(field.error.value).toBe("Delay (ms) must be empty or a whole number of 0 or more");
      field.handleBlur();
      expect(field.draft.value).toBe("0");
    }
  });

  it("Wait Duration validates 1 to WAIT_MAX_DURATION_MS and does not write fallback when empty", () => {
    const node = ref<WorkflowNode | null>(makeNode("wait", { duration: 2000 }));
    const updateNodeData = vi.fn((key: string, value: unknown) => {
      node.value = makeNode("wait", { ...node.value?.data, [key]: value });
    });

    const field = useWholeNumberSetting<number>({
      selectedNode: node,
      updateNodeData,
      fieldKey: "duration",
      min: 1,
      max: WAIT_MAX_DURATION_MS,
      allowEmpty: false,
      defaultValue: 1000,
      fieldName: "Duration (ms)",
    });

    field.handleFocus();
    field.handleInput("");
    expect(field.draft.value).toBe("");
    expect(field.error.value).toBe(`Duration (ms) must be a whole number from 1 to ${WAIT_MAX_DURATION_MS}`);
    expect(updateNodeData).not.toHaveBeenCalled();

    field.handleInput("3000");
    expect(field.error.value).toBeNull();
    expect(updateNodeData).toHaveBeenCalledWith("duration", 3000);

    field.handleFocus();
    field.handleInput(String(WAIT_MAX_DURATION_MS + 1));
    expect(field.error.value).toBe(`Duration (ms) must be a whole number from 1 to ${WAIT_MAX_DURATION_MS}`);
    field.handleBlur();
    expect(field.draft.value).toBe("3000");
  });
});

describe("useS3MaxKeysField", () => {
  it("opens saved out-of-range '5000' unchanged with an error and persists valid edits as strings", () => {
    const node = ref<WorkflowNode | null>(makeNode("s3", { s3Operation: "listObjects", s3MaxKeys: "5000" }));
    const updateNodeData = vi.fn((key: string, value: unknown) => {
      node.value = makeNode("s3", { ...node.value?.data, [key]: value });
    });

    const field = useS3MaxKeysField(node, updateNodeData);

    expect(field.s3MaxKeysDraft.value).toBe("5000");
    expect(field.s3MaxKeysError.value).toBe(
      `Max Keys must be a whole number from 1 to ${S3_LIST_OBJECTS_MAX_KEYS}`,
    );
    expect(updateNodeData).not.toHaveBeenCalled();

    field.handleS3MaxKeysFocus();
    field.handleS3MaxKeysBlur();
    expect(updateNodeData).not.toHaveBeenCalled();

    field.handleS3MaxKeysFocus();
    field.handleS3MaxKeysInput("250");
    expect(field.s3MaxKeysError.value).toBeNull();
    expect(updateNodeData).toHaveBeenCalledWith("s3MaxKeys", "250");
  });
});

describe("usePlaywrightWholeNumberFields", () => {
  function setupPlaywright(data: Record<string, unknown>) {
    const node = ref<WorkflowNode | null>(makeNode("playwright", data));
    const updateNodeData = vi.fn((key: string, value: unknown) => {
      node.value = makeNode("playwright", { ...node.value?.data, [key]: value });
    });
    const updatePlaywrightStep = vi.fn(
      (listKey: "playwrightSteps" | "playwrightAuthFallbackSteps", index: number, field: keyof PlaywrightStep, value: unknown) => {
        const list = [...((node.value?.data?.[listKey] as PlaywrightStep[] | undefined) ?? [])];
        list[index] = { ...list[index], [field]: value };
        updateNodeData(listKey, list);
      },
    );
    const movePlaywrightStepUp = vi.fn(
      (listKey: "playwrightSteps" | "playwrightAuthFallbackSteps", index: number) => {
        const list = [...((node.value?.data?.[listKey] as PlaywrightStep[] | undefined) ?? [])];
        [list[index - 1], list[index]] = [list[index], list[index - 1]];
        updateNodeData(listKey, list);
      },
    );
    const movePlaywrightStepDown = vi.fn(
      (listKey: "playwrightSteps" | "playwrightAuthFallbackSteps", index: number) => {
        const list = [...((node.value?.data?.[listKey] as PlaywrightStep[] | undefined) ?? [])];
        [list[index], list[index + 1]] = [list[index + 1], list[index]];
        updateNodeData(listKey, list);
      },
    );
    const removePlaywrightStep = vi.fn(
      (listKey: "playwrightSteps" | "playwrightAuthFallbackSteps", index: number) => {
        const list = [...((node.value?.data?.[listKey] as PlaywrightStep[] | undefined) ?? [])];
        list.splice(index, 1);
        updateNodeData(listKey, list);
      },
    );

    const fields = usePlaywrightWholeNumberFields({
      selectedNode: node,
      updateNodeData,
      updatePlaywrightStep,
      movePlaywrightStepUp,
      movePlaywrightStepDown,
      removePlaywrightStep,
    });

    return { node, updateNodeData, fields };
  }

  it("opens legacy out-of-range timeouts unchanged with inline errors", () => {
    const { updateNodeData, fields } = setupPlaywright({
      playwrightAuthCheckTimeout: 0,
      playwrightTimeout: 3000060000,
      playwrightSteps: [{ action: "aiStep", aiStepTimeout: 3000060000 }],
    });

    expect(fields.authCheckTimeoutDraft.value).toBe("0");
    expect(fields.authCheckTimeoutError.value).toBe(
      "Auth check timeout must be a whole number of 1 or more",
    );
    expect(fields.playwrightTimeoutDraft.value).toBe("3000060000");
    expect(fields.playwrightTimeoutError.value).toBe(
      "Timeout must be a whole number from 5000 to 120000",
    );
    expect(fields.getAiStepTimeoutDraft("playwrightSteps", 0)).toBe("3000060000");
    expect(fields.getAiStepTimeoutError("playwrightSteps", 0)).toBe(
      "Timeout must be a whole number from 5000 to 300000",
    );
    expect(updateNodeData).not.toHaveBeenCalled();
  });

  it("keeps aiStepTimeout drafts following the step after moveStepUp, moveStepDown, and removeStep", () => {
    const { fields } = setupPlaywright({
      playwrightSteps: [
        { action: "aiStep", aiStepTimeout: 30000 },
        { action: "aiStep", aiStepTimeout: 30000 },
      ],
      playwrightAuthFallbackSteps: [
        { action: "aiStep", aiStepTimeout: 30000 },
        { action: "aiStep", aiStepTimeout: 45000 },
      ],
    });

    // Edit step 0 to 60000 (or invalid 100) then move step 1 up above step 0
    fields.handleAiStepTimeoutFocus("playwrightSteps", 0);
    fields.handleAiStepTimeoutInput("playwrightSteps", 0, "60000");
    fields.moveStepUp("playwrightSteps", 1);

    // Step B (now at index 0) still shows 30000; Step A (now at index 1) shows 60000
    expect(fields.getAiStepTimeoutDraft("playwrightSteps", 0)).toBe("30000");
    expect(fields.getAiStepTimeoutDraft("playwrightSteps", 1)).toBe("60000");

    // Same for auth fallback steps: edit index 0 to invalid "100", move index 1 up, then remove index 0
    fields.handleAiStepTimeoutFocus("playwrightAuthFallbackSteps", 0);
    fields.handleAiStepTimeoutInput("playwrightAuthFallbackSteps", 0, "100");
    fields.moveStepUp("playwrightAuthFallbackSteps", 1);

    expect(fields.getAiStepTimeoutDraft("playwrightAuthFallbackSteps", 0)).toBe("45000");
    expect(fields.getAiStepTimeoutError("playwrightAuthFallbackSteps", 0)).toBeNull();
    expect(fields.getAiStepTimeoutDraft("playwrightAuthFallbackSteps", 1)).toBe("100");
    expect(fields.getAiStepTimeoutError("playwrightAuthFallbackSteps", 1)).toBe(
      "Timeout must be a whole number from 5000 to 300000",
    );

    fields.removeStep("playwrightAuthFallbackSteps", 0);
    expect(fields.getAiStepTimeoutDraft("playwrightAuthFallbackSteps", 0)).toBe("100");
  });

  it("useIndexedWholeNumberSetting moveItem and removeItem shift drafts cleanly", () => {
    const items = ref([{ v: 10 }, { v: 20 }, { v: 30 }]);
    const setting = useIndexedWholeNumberSetting({
      getItems: () => items.value,
      getItemValue: (item) => item.v,
      updateItemValue: (idx, val) => {
        if (val !== null) items.value[idx].v = val;
      },
      min: 1,
    });

    setting.handleFocus(0);
    setting.handleInput(0, "abc");
    expect(setting.getError(0)).not.toBeNull();

    setting.moveItem(0, 1, () => {
      [items.value[0], items.value[1]] = [items.value[1], items.value[0]];
    });
    expect(setting.getDraft(0)).toBe("20");
    expect(setting.getDraft(1)).toBe("abc");

    setting.removeItem(0, () => {
      items.value.splice(0, 1);
    });
    expect(setting.getDraft(0)).toBe("abc");
  });

  it("syncs aiStepTimeout draft when stored value changes externally (Undo/Redo/collab)", () => {
    const { node, fields } = setupPlaywright({
      playwrightSteps: [{ action: "aiStep", aiStepTimeout: 45000 }],
    });

    expect(fields.getAiStepTimeoutDraft("playwrightSteps", 0)).toBe("45000");

    // Edit to 60000
    fields.handleAiStepTimeoutFocus("playwrightSteps", 0);
    fields.handleAiStepTimeoutInput("playwrightSteps", 0, "60000");
    fields.handleAiStepTimeoutBlur("playwrightSteps", 0);
    expect(fields.getAiStepTimeoutDraft("playwrightSteps", 0)).toBe("60000");

    // External Undo restores 45000
    node.value = makeNode("playwright", {
      playwrightSteps: [{ action: "aiStep", aiStepTimeout: 45000 }],
    });
    expect(fields.getAiStepTimeoutDraft("playwrightSteps", 0)).toBe("45000");
    expect(fields.getAiStepTimeoutError("playwrightSteps", 0)).toBeNull();

    // External Redo restores 60000
    node.value = makeNode("playwright", {
      playwrightSteps: [{ action: "aiStep", aiStepTimeout: 60000 }],
    });
    expect(fields.getAiStepTimeoutDraft("playwrightSteps", 0)).toBe("60000");
    expect(fields.getAiStepTimeoutError("playwrightSteps", 0)).toBeNull();
  });
});
