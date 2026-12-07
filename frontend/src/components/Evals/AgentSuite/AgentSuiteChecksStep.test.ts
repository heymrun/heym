import { createSSRApp, h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import AgentSuiteChecksStep from "./AgentSuiteChecksStep.vue";
import { EMPTY_THRESHOLDS } from "./agentSuiteFormat";

describe("AgentSuiteChecksStep component", () => {
  it("renders a stored fractional latency without an error", async () => {
    const app = createSSRApp({
      render: () =>
        h(AgentSuiteChecksStep, {
          tools: [],
          runCount: 0,
          assertions: [],
          thresholds: { ...EMPTY_THRESHOLDS, latency_ms: 250.5, cost_usd: 0.000123 },
          suggested: EMPTY_THRESHOLDS,
          baseline: null,
        }),
    });
    const html = await renderToString(app);

    expect(html).toContain('value="250.5"');
    expect(html).not.toContain("agent-suite-threshold-error-latency_ms");
  });

  it("requires at least 1 on Latency and Total tokens, 0 on Tool calls and Cost", async () => {
    const app = createSSRApp({
      render: () =>
        h(AgentSuiteChecksStep, {
          tools: [],
          runCount: 0,
          assertions: [],
          thresholds: { ...EMPTY_THRESHOLDS, latency_ms: 250, cost_usd: 0.01, total_tokens: 100, tool_calls: 2 },
          suggested: EMPTY_THRESHOLDS,
          baseline: null,
        }),
    });
    const html = await renderToString(app);

    expect(html).toMatch(/<input[^>]*min="1"[^>]*data-testid="agent-suite-threshold-input-latency_ms"/);
    expect(html).toMatch(/<input[^>]*min="1"[^>]*data-testid="agent-suite-threshold-input-total_tokens"/);
    expect(html).toMatch(/<input[^>]*min="0"[^>]*data-testid="agent-suite-threshold-input-tool_calls"/);
    expect(html).toMatch(/<input[^>]*min="0"[^>]*data-testid="agent-suite-threshold-input-cost_usd"/);
  });
});
