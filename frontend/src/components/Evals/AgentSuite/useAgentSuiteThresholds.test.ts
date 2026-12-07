import { ref, type Ref } from "vue";
import { describe, expect, it } from "vitest";

import type { AgentThresholds } from "@/types/evals";
import {
  useAgentSuiteThresholds,
  type UseAgentSuiteThresholdsResult,
} from "./useAgentSuiteThresholds";

const EMPTY: AgentThresholds = {
  latency_ms: null,
  cost_usd: null,
  total_tokens: null,
  tool_calls: null,
};

function setup(initial: AgentThresholds): {
  thresholds: Ref<AgentThresholds>;
  emitted: AgentThresholds[];
  validity: boolean[];
  field: UseAgentSuiteThresholdsResult;
} {
  const thresholds = ref<AgentThresholds>({ ...initial });
  const emitted: AgentThresholds[] = [];
  const validity: boolean[] = [];
  const field = useAgentSuiteThresholds({
    thresholds,
    onThresholds: (value) => {
      emitted.push(value);
      thresholds.value = value;
    },
    onValid: (valid) => validity.push(valid),
  });
  return { thresholds, emitted, validity, field };
}

describe("AgentSuiteChecksStep thresholds", () => {
  it("starts valid and emits nothing until the user types", () => {
    const { emitted, validity, field } = setup({
      ...EMPTY,
      latency_ms: 250,
      total_tokens: 100,
    });

    expect(field.isValid.value).toBe(true);
    expect(field.errors.value).toEqual({
      latency_ms: null,
      cost_usd: null,
      total_tokens: null,
      tool_calls: null,
    });
    expect(emitted).toEqual([]);
    expect(validity).toEqual([true]);
  });

  it("rejects 0 on Latency with an inline error and blocks saving", () => {
    const { emitted, validity, field } = setup({ ...EMPTY, latency_ms: 250 });

    field.setThreshold("latency_ms", "0");

    expect(field.drafts.latency_ms).toBe("0");
    expect(field.errors.value.latency_ms).toBe("Latency must be a whole number of 1 or more");
    expect(field.isValid.value).toBe(false);
    expect(emitted).toEqual([]);
    expect(validity[validity.length - 1]).toBe(false);
  });

  it("rejects 0 on Total tokens with an inline error and blocks saving", () => {
    const { emitted, field } = setup({ ...EMPTY, total_tokens: 100 });

    field.setThreshold("total_tokens", "0");

    expect(field.drafts.total_tokens).toBe("0");
    expect(field.errors.value.total_tokens).toBe(
      "Total tokens must be a whole number of 1 or more",
    );
    expect(field.isValid.value).toBe(false);
    expect(emitted).toEqual([]);
  });

  it("rejects decimals and 1e3 on whole-number fields", () => {
    const { emitted, field } = setup({
      ...EMPTY,
      latency_ms: 250,
      total_tokens: 100,
      tool_calls: 2,
    });

    for (const [key, bad] of [
      ["latency_ms", "250.5"],
      ["latency_ms", "1e3"],
      ["total_tokens", "1.5"],
      ["tool_calls", "2.9"],
    ] as const) {
      field.setThreshold(key, bad);
      expect(field.errors.value[key]).not.toBeNull();
      expect(field.isValid.value).toBe(false);
    }
    expect(emitted).toEqual([]);
  });

  it("treats an empty box as invalid instead of keeping the last digit", () => {
    const { emitted, field } = setup({ ...EMPTY, latency_ms: 250 });

    // Clearing the Latency box with Backspace used to save the last digit left.
    field.setThreshold("latency_ms", "");

    expect(field.drafts.latency_ms).toBe("");
    expect(field.errors.value.latency_ms).toBe("Latency must be a whole number of 1 or more");
    expect(field.isValid.value).toBe(false);
    expect(emitted).toEqual([]);
  });

  it("keeps a stored fractional latency saveable without the user typing", () => {
    const { thresholds, emitted, validity, field } = setup({
      ...EMPTY,
      latency_ms: 250.5,
      cost_usd: 0.000123,
    });

    expect(field.drafts.latency_ms).toBe("250.5");
    expect(field.errors.value.latency_ms).toBeNull();
    expect(field.isValid.value).toBe(true);
    expect(emitted).toEqual([]);
    expect(validity).toEqual([true]);

    // The same stored value arriving again (e.g. after a reload) stays valid.
    thresholds.value = { ...thresholds.value, latency_ms: 250.5 };
    expect(field.isValid.value).toBe(true);
  });

  it("accepts Tool calls 0 and Cost 0", () => {
    const { emitted, field } = setup({ ...EMPTY, tool_calls: 2, cost_usd: 0.01 });

    field.setThreshold("tool_calls", "0");
    expect(field.errors.value.tool_calls).toBeNull();
    expect(emitted[emitted.length - 1].tool_calls).toBe(0);

    field.setThreshold("cost_usd", "0");
    expect(field.errors.value.cost_usd).toBeNull();
    expect(emitted[emitted.length - 1].cost_usd).toBe(0);
    expect(field.isValid.value).toBe(true);
  });

  it("emits valid whole numbers and clears the error once fixed", () => {
    const { emitted, validity, field } = setup({ ...EMPTY, latency_ms: 250 });

    field.setThreshold("latency_ms", "0");
    expect(field.isValid.value).toBe(false);

    field.setThreshold("latency_ms", "300");
    expect(field.errors.value.latency_ms).toBeNull();
    expect(field.isValid.value).toBe(true);
    expect(emitted[emitted.length - 1].latency_ms).toBe(300);
    expect(validity[validity.length - 1]).toBe(true);
  });

  it("never validates a disabled field", () => {
    const { emitted, field } = setup(EMPTY);

    field.setThreshold("latency_ms", "0");

    expect(field.errors.value.latency_ms).toBeNull();
    expect(field.isValid.value).toBe(true);
    expect(emitted).toEqual([]);
  });

  it("keeps a fractional suggested value saveable when the field is toggled on", () => {
    const { thresholds, field } = setup(EMPTY);

    // Toggling Latency on with a fractional suggestion is not typing.
    thresholds.value = { ...thresholds.value, latency_ms: 250.5 };

    expect(field.drafts.latency_ms).toBe("250.5");
    expect(field.errors.value.latency_ms).toBeNull();
    expect(field.isValid.value).toBe(true);
  });
});
