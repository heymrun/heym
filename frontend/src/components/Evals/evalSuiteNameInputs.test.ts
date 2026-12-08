import { createSSRApp, h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it, vi } from "vitest";

import type { EvalSuite } from "@/types/evals";

import AgentSuiteHeader from "@/components/Evals/AgentSuite/AgentSuiteHeader.vue";
import EvalsLeftPanel from "@/components/Evals/EvalsLeftPanel.vue";

vi.mock("@/services/api", () => ({
  credentialsApi: {
    list: vi.fn().mockResolvedValue([]),
  },
  evalsApi: {
    updateSuite: vi.fn(),
  },
}));

vi.mock("@/composables/useAiDefaults", () => ({
  useAiDefaults: () => ({
    defaults: { value: null },
    load: vi.fn(),
  }),
}));

vi.mock("@/composables/useOverlayBackHandler", () => ({
  onDismissOverlays: () => () => {},
  pushOverlayState: vi.fn(),
}));

vi.mock("@/components/ui/Dialog.vue", () => ({
  default: { render: () => null },
}));

describe("Eval suite name inputs", () => {
  it("sets maxlength='255' on AgentSuiteHeader suite name input", async () => {
    const app = createSSRApp({
      render: () =>
        h(AgentSuiteHeader, {
          name: "My Agent Suite",
          workflowId: "",
        }),
    });
    app.component("RouterLink", { render: () => null });
    const html = await renderToString(app);

    expect(html).toContain('data-testid="agent-suite-name"');
    expect(html).toContain('maxlength="255"');
  });

  it("sets maxlength='255' on EvalsLeftPanel suite name input", async () => {
    const suite: EvalSuite = {
      id: "suite-1",
      name: "My Prompt Suite",
      description: null,
      system_prompt: "You are helpful.",
      scoring_method: "exact_match",
      created_at: "2026-12-07T00:00:00Z",
      updated_at: "2026-12-07T00:00:00Z",
    };

    const app = createSSRApp({
      render: () => h(EvalsLeftPanel, { suite }),
    });
    const html = await renderToString(app);

    expect(html).toContain('data-testid="eval-suite-name"');
    expect(html).toContain('maxlength="255"');
  });
});
