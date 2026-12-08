import { createSSRApp, h, reactive } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import AgentSuiteChecksStep from "@/components/Evals/AgentSuite/AgentSuiteChecksStep.vue";
import type { AgentThresholds } from "@/types/evals";

interface ChecksStepSetup {
  THRESHOLD_FIELDS: Array<{
    key: keyof AgentThresholds;
    label: string;
    integer: boolean;
    positive: boolean;
  }>;
  fieldErrors: { value: Partial<Record<keyof AgentThresholds, string>> };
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
    suggested: { latency_ms: 500, cost_usd: 0.05, total_tokens: 1000, tool_calls: 3 },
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
  it("accepts fractional and scientific notation latency_ms without truncation", () => {
    const { setup, emittedThresholds, emittedValid } = createHarness({
      latency_ms: 500,
      cost_usd: null,
      total_tokens: null,
      tool_calls: null,
    });
    const latencyField = setup.THRESHOLD_FIELDS.find((f) => f.key === "latency_ms")!;
    expect(latencyField.integer).toBe(false);

    setup.setThreshold(latencyField, "250.5");
    expect(emittedThresholds.at(-1)?.latency_ms).toBe(250.5);
    expect(setup.fieldErrors.value.latency_ms).toBeUndefined();

    setup.setThreshold(latencyField, "1e3");
    expect(emittedThresholds.at(-1)?.latency_ms).toBe(1000);
    expect(emittedValid.at(-1)).toBe(true);
  });

  it("rejects 0 on gt=0 fields (latency_ms and total_tokens) and emits update:valid=false", () => {
    const { setup, emittedThresholds, emittedValid } = createHarness({
      latency_ms: 500,
      cost_usd: 0.05,
      total_tokens: 1000,
      tool_calls: 2,
    });
    const latencyField = setup.THRESHOLD_FIELDS.find((f) => f.key === "latency_ms")!;
    const tokensField = setup.THRESHOLD_FIELDS.find((f) => f.key === "total_tokens")!;

    setup.setThreshold(latencyField, "0");
    expect(setup.fieldErrors.value.latency_ms).toContain("greater than 0");
    expect(emittedThresholds).toHaveLength(0);
    expect(emittedValid.at(-1)).toBe(false);

    setup.setThreshold(tokensField, "0");
    expect(setup.fieldErrors.value.total_tokens).toContain("1 or more");
    expect(emittedThresholds).toHaveLength(0);

    // Turning the field off clears its error and restores validity once the other is fixed
    setup.toggleThreshold("latency_ms", false);
    expect(setup.fieldErrors.value.latency_ms).toBeUndefined();
    setup.setThreshold(tokensField, "250");
    expect(setup.fieldErrors.value.total_tokens).toBeUndefined();
    expect(emittedValid.at(-1)).toBe(true);
  });

  it("rejects decimals and scientific notation on integer fields while allowing 0 on ge=0 fields", () => {
    const { setup, emittedThresholds } = createHarness({
      latency_ms: null,
      cost_usd: 0.1,
      total_tokens: 100,
      tool_calls: 2,
    });
    const costField = setup.THRESHOLD_FIELDS.find((f) => f.key === "cost_usd")!;
    const tokensField = setup.THRESHOLD_FIELDS.find((f) => f.key === "total_tokens")!;
    const callsField = setup.THRESHOLD_FIELDS.find((f) => f.key === "tool_calls")!;

    setup.setThreshold(tokensField, "10.5");
    expect(setup.fieldErrors.value.total_tokens).toContain("whole number");
    setup.setThreshold(tokensField, "1e3");
    expect(setup.fieldErrors.value.total_tokens).toContain("whole number");
    setup.setThreshold(callsField, "2.5");
    expect(setup.fieldErrors.value.tool_calls).toContain("whole number");
    expect(emittedThresholds).toHaveLength(0);

    setup.setThreshold(costField, "0");
    setup.setThreshold(callsField, "0");
    expect(setup.fieldErrors.value.cost_usd).toBeUndefined();
    expect(setup.fieldErrors.value.tool_calls).toBeUndefined();
    expect(emittedThresholds.map((t) => [t.cost_usd, t.tool_calls])).toEqual([
      [0, 2],
      [0, 0],
    ]);
  });
});
