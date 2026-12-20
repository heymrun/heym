import { createPinia, setActivePinia } from "pinia";
import { createSSRApp, defineComponent, h, type Component } from "vue";
import { renderToString } from "vue/server-renderer";
import { beforeEach, describe, expect, it, vi } from "vitest";

import EvalsTestCasesPanel from "@/components/Evals/EvalsTestCasesPanel.vue";
import ImportFromHistoryDialog from "@/components/Evals/ImportFromHistoryDialog.vue";
import type { EvalSuite, HistoryCasePreviewPage, HistorySourceNode } from "@/types/evals";

const {
  listHistorySourcesMock,
  previewHistoryCasesMock,
  addTestCaseMock,
  getSuiteMock,
} = vi.hoisted(() => ({
  listHistorySourcesMock: vi.fn<() => Promise<HistorySourceNode[]>>(),
  previewHistoryCasesMock: vi.fn<() => Promise<HistoryCasePreviewPage>>(),
  addTestCaseMock: vi.fn(),
  getSuiteMock: vi.fn(),
}));

vi.mock("@/services/api", () => ({
  evalsApi: {
    listHistorySources: listHistorySourcesMock,
    previewHistoryCases: previewHistoryCasesMock,
    addTestCase: addTestCaseMock,
    getSuite: getSuiteMock,
    updateTestCase: vi.fn(),
    deleteTestCase: vi.fn(),
    generateTestData: vi.fn(),
    getRun: vi.fn(),
  },
  credentialsApi: {
    getModels: vi.fn(async () => []),
  },
}));

vi.mock("@/composables/useOverlayBackHandler", () => ({
  pushOverlayState: vi.fn(),
  onDismissOverlays: vi.fn(() => () => {}),
}));

vi.mock("@/components/ui/Dialog.vue", () => ({
  default: defineComponent({
    name: "DialogStub",
    props: {
      open: { type: Boolean, default: false },
      title: { type: String, default: "" },
      size: { type: String, default: "md" },
    },
    setup(props, { slots }) {
      return () =>
        props.open
          ? h("div", { "data-testid": "dialog", "data-title": props.title }, slots.default?.())
          : null;
    },
  }),
}));

vi.mock("@/stores/theme", () => ({
  useThemeStore: () => ({
    isDark: false,
  }),
}));

const baseSuite: EvalSuite = {
  id: "suite-1",
  name: "Support",
  description: null,
  system_prompt: "You are helpful.",
  scoring_method: "exact_match",
  created_at: "2026-12-01T00:00:00Z",
  updated_at: "2026-12-01T00:00:00Z",
  test_cases: [
    {
      id: "tc-1",
      suite_id: "suite-1",
      input: "existing prompt",
      expected_output: "existing answer",
      input_mode: "text",
      expected_mode: "text",
      order_index: 0,
      created_at: "2026-12-01T00:00:00Z",
      updated_at: "2026-12-01T00:00:00Z",
    },
  ],
};

function stubComponent(name: string): Component {
  return defineComponent({
    name,
    inheritAttrs: false,
    setup(_props, { slots, attrs }) {
      return () => h("div", { "data-stub": name, ...attrs }, slots.default?.());
    },
  });
}

describe("ImportFromHistoryDialog", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    vi.clearAllMocks();
    listHistorySourcesMock.mockResolvedValue([
      {
        workflow_id: "wf-1",
        workflow_name: "Support Flow",
        node_id: "agent-1",
        node_label: "Support Agent",
        node_type: "agent",
      },
    ]);
    previewHistoryCasesMock.mockResolvedValue({
      items: [],
      skipped_count: 0,
      has_more: false,
      limit: 20,
      offset: 0,
    });
  });

  it("renders Import from History button beside Generate Test Data", async () => {
    const app = createSSRApp({
      render: () => h(EvalsTestCasesPanel, { suite: baseSuite, credentialId: "cred-1" }),
    });
    app.use(createPinia());
    app.component("apexchart", stubComponent("ApexChartStub"));

    const html = await renderToString(app);
    expect(html).toContain("Import from History");
    expect(html).toContain("Generate Test Data");
    expect(html).toContain("import-from-history-btn");
    expect(html.indexOf("Import from History")).toBeLessThan(html.indexOf("Generate Test Data"));
  });

  it("renders dialog workflow and node pickers when open", async () => {
    const app = createSSRApp({
      render: () => h(ImportFromHistoryDialog, { open: true, suiteId: baseSuite.id }),
    });

    const html = await renderToString(app);
    expect(html).toContain("Workflow");
    expect(html).toContain("Node");
    expect(html).toContain("import-history-workflow");
    expect(html).toContain("import-history-node");
    expect(html).toContain("import-history-confirm");
  });

  it("does not render Import from History button while viewing a historical run", async () => {
    const app = createSSRApp({
      render: () =>
        h(EvalsTestCasesPanel, {
          suite: baseSuite,
          credentialId: "cred-1",
          currentRun: {
            id: "run-1",
            suite_id: baseSuite.id,
            name: "Run 1",
            system_prompt_snapshot: "You are helpful.",
            models: ["gpt-4o-mini"],
            scoring_method: "exact_match",
            temperature: 0,
            max_tokens: null,
            status: "completed",
            created_at: "2026-12-01T00:00:00Z",
            completed_at: "2026-12-01T00:01:00Z",
            results: [],
          },
        }),
    });
    app.use(createPinia());
    app.component("apexchart", stubComponent("ApexChartStub"));

    const html = await renderToString(app);
    expect(html).not.toContain("import-from-history-btn");
  });
});
