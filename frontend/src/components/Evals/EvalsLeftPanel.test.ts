import { createSSRApp, h } from "vue";
import { renderToString } from "vue/server-renderer";
import { beforeEach, describe, expect, it, vi } from "vitest";

import EvalsLeftPanel from "@/components/Evals/EvalsLeftPanel.vue";
import type { EvalSuite } from "@/types/evals";

vi.mock("@/services/api", () => ({
  credentialsApi: {
    listLLM: vi.fn().mockResolvedValue([]),
    getModels: vi.fn().mockResolvedValue([]),
  },
  evalsApi: {
    updateSuite: vi.fn(),
    optimizePrompt: vi.fn(),
    runEvals: vi.fn(),
    getRun: vi.fn(),
  },
}));

vi.mock("@/composables/useAiDefaults", () => ({
  useAiDefaults: () => ({
    resolveCredentialId: (): string | null => null,
    resolveModel: (): string | null => null,
    preferredStatus: (): string => "unset",
  }),
}));

vi.mock("@/composables/useOverlayBackHandler", () => ({
  pushOverlayState: vi.fn(),
  onDismissOverlays: vi.fn(() => () => {}),
}));

const SUITE: EvalSuite = {
  id: "suite-1",
  name: "My suite",
  description: null,
  system_prompt: "Be helpful.",
  scoring_method: "exact_match",
  created_at: "2026-12-07T00:00:00Z",
  updated_at: "2026-12-07T00:00:00Z",
  test_cases: [],
};

describe("EvalsLeftPanel suite name input", () => {
  beforeEach(() => {
    (globalThis as unknown as { window: unknown }).window = {
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    };
    (globalThis as unknown as { document: unknown }).document = {
      body: { style: { overflow: "" } },
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    };
  });

  it("stops the prompt suite name at 255 characters", async () => {
    const app = createSSRApp({
      render: () => h(EvalsLeftPanel, { suite: SUITE }),
    });
    const html = await renderToString(app);

    const input = html.match(/<input[^>]*data-testid="eval-suite-name"[^>]*>/);
    expect(input).not.toBeNull();
    expect(input?.[0]).toContain('maxlength="255"');
  });
});
