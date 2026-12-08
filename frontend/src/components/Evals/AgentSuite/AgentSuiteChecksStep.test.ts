import { createSSRApp, h, reactive } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import AgentSuiteChecksStep from "@/components/Evals/AgentSuite/AgentSuiteChecksStep.vue";
import type { AgentThresholds } from "@/types/evals";

interface ChecksStepSetup {
  THRESHOLD_FIELDS: Array<{
    key: keyof AgentThresholds;
    label: string;
    wholeNumber: boolean;
    min: number;
    step: string;
  }>;
  fieldErrors: { value: Partial<Record<keyof AgentThresholds, string>> };
  inputDisplayValue: (key: keyof AgentThresholds) => string;
  setThreshold: (field: unknown, raw: string) => void;
  toggleThreshold: (key: keyof AgentThresholds, enabled: boolean) => void;
}

function createHarness(initialThresholds: AgentThresholds): {
  setup: ChecksStepSetup;
  emittedThresholds: AgentThresholds[];
  emittedValid: boolean[];
  state: { thresholds: AgentThresholds };
} {
  const emittedThresholds: AgentThresholds[] = [];
  const emittedValid: boolean[] = [];
  const state = reactive({
    tools: [],
    runCount: 0,
    assertions: [],
    thresholds: { ...initialThresholds },
    suggested: { latency_ms: 500, cost_usd: 0.000123, total_tokens: 1000, tool_calls: 3 },
    baseline: null,
  });

  const holder: { setup: ChecksStepSetup | null } = { setup: null };
  const app = createSSRApp({
    setup() {
      holder.setup = (
        AgentSuiteChecksStep as unknown as {
          setup: (
            props: unknown,
            ctx: {
              emit: (event: string, val: unknown) => void;
              expose: () => void;
              attrs: Record<string, unknown>;
              slots: Record<string, unknown>;
            },
          ) => ChecksStepSetup;
        }
      ).setup(state, {
        emit: (event: string, value: unknown) => {
          if (event === "update:thresholds") {
            const next = value as AgentThresholds;
            emittedThresholds.push(next);
            state.thresholds = next;
          } else if (event === "update:valid") {
            emittedValid.push(value as boolean);
          }
        },
        expose: () => {},
        attrs: {},
        slots: {},
      });
      return () => h("div");
    },
  });

  void renderToString(app);
  if (!holder.setup) throw new Error("Failed to initialize AgentSuiteChecksStep setup");
  return { setup: holder.setup, emittedThresholds, emittedValid, state };
}

describe("AgentSuiteChecksStep thresholds validation", () => {
  it("enforces whole milliseconds (step 1, >= 1) on Latency and rejects decimals, 1e3, 0, and empty box", () => {
    const { setup, emittedThresholds, emittedValid, state } = createHarness({
      latency_ms: 500,
      cost_usd: null,
      total_tokens: null,
      tool_calls: null,
    });
    const latencyField = setup.THRESHOLD_FIELDS.find((f) => f.key === "latency_ms")!;
    expect(latencyField.wholeNumber).toBe(true);
    expect(latencyField.min).toBe(1);
    expect(latencyField.step).toBe("1");

    for (const invalid of ["0", "250.5", "1e3", ""]) {
      setup.setThreshold(latencyField, invalid);
      expect(setup.fieldErrors.value.latency_ms).toContain("Latency must be a whole number of 1 or more");
      expect(setup.inputDisplayValue("latency_ms")).toBe(invalid);
      expect(emittedThresholds).toHaveLength(0);
      expect(emittedValid.at(-1)).toBe(false);
    }

    setup.setThreshold(latencyField, "250");
    expect(setup.fieldErrors.value.latency_ms).toBeUndefined();
    expect(state.thresholds.latency_ms).toBe(250);
    expect(emittedValid.at(-1)).toBe(true);
  });

  it("keeps an already-stored fractional latency (e.g. 1234.5 saved through Chat) valid and saveable untouched", () => {
    const { setup, emittedValid, state } = createHarness({
      latency_ms: 1234.5,
      cost_usd: 0.000123,
      total_tokens: 1000,
      tool_calls: 2,
    });

    expect(setup.fieldErrors.value).toEqual({});
    expect(emittedValid.at(-1)).toBe(true);
    expect(setup.inputDisplayValue("latency_ms")).toBe("1234.5");
    expect(state.thresholds.latency_ms).toBe(1234.5);
  });

  it("rejects 0, decimals, 1e3, and empty on Total tokens, and allows 0 on Tool calls and Cost", () => {
    const { setup, emittedThresholds, emittedValid } = createHarness({
      latency_ms: 500,
      cost_usd: 0.1,
      total_tokens: 100,
      tool_calls: 2,
    });
    const costField = setup.THRESHOLD_FIELDS.find((f) => f.key === "cost_usd")!;
    const tokensField = setup.THRESHOLD_FIELDS.find((f) => f.key === "total_tokens")!;
    const callsField = setup.THRESHOLD_FIELDS.find((f) => f.key === "tool_calls")!;

    for (const invalid of ["0", "10.5", "1e3", ""]) {
      setup.setThreshold(tokensField, invalid);
      expect(setup.fieldErrors.value.total_tokens).toContain("Total tokens must be a whole number of 1 or more");
      expect(emittedValid.at(-1)).toBe(false);
    }

    setup.setThreshold(callsField, "2.5");
    expect(setup.fieldErrors.value.tool_calls).toContain("Tool calls must be a whole number of 0 or more");
    setup.setThreshold(callsField, "1e3");
    expect(setup.fieldErrors.value.tool_calls).toContain("Tool calls must be a whole number of 0 or more");
    expect(emittedThresholds).toHaveLength(0);

    // Fix total_tokens and set Cost=0 / Tool calls=0
    setup.setThreshold(tokensField, "250");
    setup.setThreshold(costField, "0");
    setup.setThreshold(callsField, "0");
    expect(setup.fieldErrors.value).toEqual({});
    expect(emittedValid.at(-1)).toBe(true);
    expect(emittedThresholds.at(-1)).toEqual({
      latency_ms: 500,
      cost_usd: 0,
      total_tokens: 250,
      tool_calls: 0,
    });

    // Empty cost disables Save/Create; unchecking clears the error
    setup.setThreshold(costField, "");
    expect(setup.fieldErrors.value.cost_usd).toContain("Cost must be 0 or more");
    expect(emittedValid.at(-1)).toBe(false);
    setup.toggleThreshold("cost_usd", false);
    expect(setup.fieldErrors.value.cost_usd).toBeUndefined();
    expect(emittedValid.at(-1)).toBe(true);
  });

  it("keeps typed decimal Cost text (e.g. 0.0) while typing 0.05 one step at a time", () => {
    const { setup, emittedValid, state } = createHarness({
      latency_ms: 500,
      cost_usd: 0.01,
      total_tokens: 1000,
      tool_calls: 2,
    });
    const costField = setup.THRESHOLD_FIELDS.find((f) => f.key === "cost_usd")!;

    setup.setThreshold(costField, "0");
    expect(setup.inputDisplayValue("cost_usd")).toBe("0");
    expect(state.thresholds.cost_usd).toBe(0);

    setup.setThreshold(costField, "0.");
    expect(setup.inputDisplayValue("cost_usd")).toBe("0.");
    expect(state.thresholds.cost_usd).toBe(0);

    setup.setThreshold(costField, "0.0");
    expect(setup.inputDisplayValue("cost_usd")).toBe("0.0");
    expect(state.thresholds.cost_usd).toBe(0);

    setup.setThreshold(costField, "0.05");
    expect(setup.inputDisplayValue("cost_usd")).toBe("0.05");
    expect(state.thresholds.cost_usd).toBe(0.05);
    expect(setup.fieldErrors.value.cost_usd).toBeUndefined();
    expect(emittedValid.at(-1)).toBe(true);
  });
});
