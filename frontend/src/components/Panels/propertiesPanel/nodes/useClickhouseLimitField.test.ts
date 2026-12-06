import { ref } from "vue";
import { describe, expect, it, vi } from "vitest";

import type { WorkflowNode } from "@/types/workflow";
import { useClickhouseLimitField } from "./useClickhouseLimitField";

function makeClickhouseNode(clickhouseLimit: unknown): WorkflowNode {
  return {
    id: "ch-1",
    type: "clickhouse",
    position: { x: 0, y: 0 },
    data: {
      label: "ClickHouse",
      clickhouseOperation: "getAll",
      ...(clickhouseLimit !== undefined ? { clickhouseLimit } : {}),
    },
  } as WorkflowNode;
}

describe("useClickhouseLimitField", () => {
  it("opens saved values without rewriting them and keeps focus+blur clean", () => {
    const node = ref<WorkflowNode | null>(makeClickhouseNode("100"));
    const updateNodeData = vi.fn();

    const field = useClickhouseLimitField(node, updateNodeData);

    expect(field.clickhouseLimitDraft.value).toBe("100");
    expect(field.clickhouseLimitError.value).toBeNull();

    field.handleClickhouseLimitFocus();
    field.handleClickhouseLimitBlur();
    expect(updateNodeData).not.toHaveBeenCalled();
  });

  it("keeps saved 0 visible and writes valid values as strings", () => {
    const node = ref<WorkflowNode | null>(makeClickhouseNode("100"));
    const updateNodeData = vi.fn((key: string, value: unknown) => {
      node.value = makeClickhouseNode(value);
      void key;
    });

    const field = useClickhouseLimitField(node, updateNodeData);

    field.handleClickhouseLimitFocus();
    field.handleClickhouseLimitInput("0");

    expect(field.clickhouseLimitDraft.value).toBe("0");
    expect(field.clickhouseLimitError.value).toBeNull();
    expect(updateNodeData).toHaveBeenCalledWith("clickhouseLimit", "0");

    field.handleClickhouseLimitInput("");
    expect(updateNodeData).toHaveBeenCalledWith("clickhouseLimit", "");
  });

  it("shows an inline error for -5, 2.9, and 1e2 and reverts on blur", () => {
    const node = ref<WorkflowNode | null>(makeClickhouseNode("50"));
    const updateNodeData = vi.fn((_key: string, value: unknown) => {
      node.value = makeClickhouseNode(value);
    });

    const field = useClickhouseLimitField(node, updateNodeData);

    for (const invalid of ["-5", "2.9", "1e2"]) {
      field.handleClickhouseLimitFocus();
      field.handleClickhouseLimitInput(invalid);

      expect(field.clickhouseLimitDraft.value).toBe(invalid);
      expect(field.clickhouseLimitError.value).toBe(
        "Limit must be empty or a whole number of 0 or more",
      );

      field.handleClickhouseLimitBlur();
      expect(field.clickhouseLimitDraft.value).toBe("50");
      expect(field.clickhouseLimitError.value).toBeNull();
    }
  });

  it("shows an error on open for saved invalid values without modifying them", () => {
    const node = ref<WorkflowNode | null>(makeClickhouseNode("-5"));
    const updateNodeData = vi.fn();

    const field = useClickhouseLimitField(node, updateNodeData);

    expect(field.clickhouseLimitDraft.value).toBe("-5");
    expect(field.clickhouseLimitError.value).toBe(
      "Limit must be empty or a whole number of 0 or more",
    );
    expect(updateNodeData).not.toHaveBeenCalled();

    field.handleClickhouseLimitFocus();
    field.handleClickhouseLimitBlur();
    expect(updateNodeData).not.toHaveBeenCalled();
  });
});
