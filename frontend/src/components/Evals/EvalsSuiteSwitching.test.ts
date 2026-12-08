import { createPinia, setActivePinia } from "pinia";
import { createSSRApp, h, nextTick, reactive } from "vue";
import { renderToString } from "vue/server-renderer";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import EvalsLeftPanel from "@/components/Evals/EvalsLeftPanel.vue";
import EvalsTestCasesPanel from "@/components/Evals/EvalsTestCasesPanel.vue";
import {
  createSuiteFieldAutosave,
  createTestCaseAutosave,
} from "@/components/Evals/evalsAutosave";
import EvalsView from "@/views/EvalsView.vue";
import type { EvalRun, EvalRunListItem, EvalSuite } from "@/types/evals";

const {
  updateSuiteMock,
  getSuiteMock,
  updateTestCaseMock,
  listSuitesMock,
  createSuiteMock,
  deleteSuiteMock,
  listRunsMock,
  listLLMMock,
  getModelsMock,
} = vi.hoisted(() => ({
  updateSuiteMock: vi.fn(),
  getSuiteMock: vi.fn(),
  updateTestCaseMock: vi.fn(),
  listSuitesMock: vi.fn(),
  createSuiteMock: vi.fn(),
  deleteSuiteMock: vi.fn(),
  listRunsMock: vi.fn(),
  listLLMMock: vi.fn(),
  getModelsMock: vi.fn(),
}));

vi.mock("@/services/api", () => ({
  evalsApi: {
    listSuites: listSuitesMock,
    createSuite: createSuiteMock,
    getSuite: getSuiteMock,
    updateSuite: updateSuiteMock,
    deleteSuite: deleteSuiteMock,
    listRuns: listRunsMock,
    updateTestCase: updateTestCaseMock,
    addTestCase: vi.fn(),
    deleteTestCase: vi.fn(),
    generateTestData: vi.fn(),
    optimizePrompt: vi.fn(),
    runEvals: vi.fn(),
    getRun: vi.fn(),
  },
  credentialsApi: {
    listLLM: listLLMMock,
    getModels: getModelsMock,
  },
  workflowApi: {
    list: vi.fn(async () => []),
  },
}));

vi.mock("@/composables/useOverlayBackHandler", () => ({
  pushOverlayState: vi.fn(),
  onDismissOverlays: vi.fn(() => () => {}),
}));

vi.mock("@/composables/useDialogStack", () => ({
  addToDialogStack: vi.fn(),
  removeFromDialogStack: vi.fn(),
  isTopmostDialog: (): boolean => true,
  isBottommostDialog: (): boolean => true,
  dialogStackPosition: (): number => 0,
  hasOpenDialog: (): boolean => false,
  overlayZIndex: (): number => 50,
}));

vi.mock("@/composables/useDialogBackHistory", () => ({
  useDialogBackHistory: () => ({
    pushDialogHistoryEntry: vi.fn(),
    removeDialogHistoryEntry: vi.fn(),
  }),
}));

vi.mock("@/composables/useAiDefaults", () => ({
  useAiDefaults: () => ({
    resolveCredentialId: vi.fn(() => null),
  }),
}));

vi.mock("@/composables/useRecentWorkflows", () => ({
  useRecentWorkflows: () => ({
    addRecent: vi.fn(),
  }),
}));

vi.mock("@/stores/auth", () => ({
  useAuthStore: () => ({
    fetchUser: vi.fn(async () => {}),
  }),
}));

vi.mock("@/stores/theme", () => ({
  useThemeStore: () => ({
    isDark: false,
  }),
}));

vi.mock("vue-router", () => ({
  useRoute: () => ({ path: "/evals", query: {} }),
  useRouter: () => ({
    push: vi.fn(),
    replace: vi.fn(),
    resolve: vi.fn(() => ({ href: "/editor/wf-1" })),
  }),
}));

function makeSuite(overrides: Partial<EvalSuite> = {}): EvalSuite {
  return {
    id: "suite-a",
    name: "New Eval Suite",
    description: null,
    system_prompt: "",
    scoring_method: "exact_match",
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    test_cases: [],
    ...overrides,
  };
}

function makeRun(overrides: Partial<EvalRun> = {}): EvalRun {
  return {
    id: "run-1",
    suite_id: "suite-a",
    name: "Run 1",
    system_prompt_snapshot: "Snapshot A",
    models: ["gpt-4o"],
    scoring_method: "llm_judge",
    temperature: 0.2,
    reasoning_effort: "high",
    max_tokens: null,
    runs_per_test: 3,
    credential_id: "cred-1",
    judge_credential_id: "cred-judge",
    judge_model: "gpt-4o-mini",
    status: "completed",
    created_at: "2026-12-01T00:00:00Z",
    completed_at: "2026-12-01T00:01:00Z",
    results: [],
    ...overrides,
  };
}

function makeRunListItem(overrides: Partial<EvalRunListItem> = {}): EvalRunListItem {
  return {
    id: "run-1",
    name: "Run 1",
    models: ["gpt-4o"],
    credential_id: "cred-1",
    temperature: 0.2,
    reasoning_effort: "high",
    runs_per_test: 3,
    judge_credential_id: "cred-judge",
    judge_model: "gpt-4o-mini",
    status: "completed",
    scoring_method: "llm_judge",
    created_at: "2026-12-01T00:00:00Z",
    completed_at: "2026-12-01T00:01:00Z",
    pass_count: 1,
    total_count: 1,
    ...overrides,
  };
}

function mountSetup<T>(component: unknown, props: Record<string, unknown>): {
  setup: T;
  emitted: Array<{ event: string; args: unknown[] }>;
} {
  const emitted: Array<{ event: string; args: unknown[] }> = [];
  const holder: { setup: T | null } = { setup: null };
  const pinia = createPinia();
  setActivePinia(pinia);
  const app = createSSRApp({
    setup() {
      holder.setup = (
        component as {
          setup: (
            p: Record<string, unknown>,
            ctx: {
              emit: (event: string, ...args: unknown[]) => void;
              expose: () => void;
              attrs: Record<string, unknown>;
              slots: Record<string, unknown>;
            },
          ) => T;
        }
      ).setup(props, {
        emit: (event: string, ...args: unknown[]) => {
          emitted.push({ event, args });
        },
        expose: () => {},
        attrs: {},
        slots: {},
      });
      return () => h("div");
    },
  });
  app.use(pinia);
  void renderToString(app);
  if (!holder.setup) throw new Error("Failed to initialize component setup");
  return { setup: holder.setup, emitted };
}

describe("evalsAutosave helpers", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("captures suiteId at schedule time and flushes pending edits to the original suite", async () => {
    const onSave = vi.fn(async () => {});
    const autosave = createSuiteFieldAutosave({ onSave });

    autosave.schedulePrompt("suite-a", "Prompt A");
    autosave.scheduleName("suite-a", "Suite A Renamed", "New Eval Suite");

    // Switching to suite-b and flushing suite-a saves to suite-a, not suite-b
    await autosave.flush("suite-a");
    expect(onSave).toHaveBeenCalledTimes(2);
    expect(onSave).toHaveBeenCalledWith("suite-a", { system_prompt: "Prompt A" });
    expect(onSave).toHaveBeenCalledWith("suite-a", { name: "Suite A Renamed" });

    // Advancing timers afterwards does not re-fire
    await vi.advanceTimersByTimeAsync(2000);
    expect(onSave).toHaveBeenCalledTimes(2);
  });

  it("keeps concurrent input and expected_output edits on the same test case row", async () => {
    const onSave = vi.fn(async () => {});
    const tcAutosave = createTestCaseAutosave({ onSave });

    tcAutosave.schedule("suite-a", "tc-1", "input", "Updated input");
    await vi.advanceTimersByTimeAsync(200);
    tcAutosave.schedule("suite-a", "tc-1", "expected_output", "Updated expected");

    await vi.advanceTimersByTimeAsync(1000);
    expect(onSave).toHaveBeenCalledTimes(2);
    expect(onSave).toHaveBeenCalledWith("suite-a", "tc-1", "input", "Updated input");
    expect(onSave).toHaveBeenCalledWith(
      "suite-a",
      "tc-1",
      "expected_output",
      "Updated expected",
    );
  });
});

describe("EvalsView suite switching", () => {
  beforeEach(() => {
    listSuitesMock.mockReset();
    createSuiteMock.mockReset();
    deleteSuiteMock.mockReset();
    getSuiteMock.mockReset();
    listRunsMock.mockReset();
  });

  it("resets currentRun and showHistoryInPanel on suite switch, create, and delete", async () => {
    interface EvalsViewSetup {
      selectedSuiteId: { value: string | null };
      currentRun: { value: EvalRun | null };
      showHistoryInPanel: { value: boolean };
      suites: { value: Array<{ id: string; name: string; description: string | null; created_at: string; suite_type: "prompt" | "agent" }> };
      selectSuite: (id: string | null) => void;
      createSuite: () => Promise<void>;
      deleteSuite: () => Promise<void>;
      onRunCompleted: (run: EvalRun) => void;
      onRunSelected: (run: EvalRun | null) => void;
    }

    const { setup } = mountSetup<EvalsViewSetup>(EvalsView, {});
    const runA = makeRun({ id: "run-a", suite_id: "suite-a" });
    setup.suites.value = [
      { id: "suite-a", name: "Suite A", description: null, created_at: "", suite_type: "prompt" },
      { id: "suite-b", name: "Suite B", description: null, created_at: "", suite_type: "prompt" },
    ];
    setup.selectedSuiteId.value = "suite-a";
    setup.currentRun.value = runA;
    setup.showHistoryInPanel.value = true;

    // Switching suites clears currentRun and showHistoryInPanel
    setup.selectSuite("suite-b");
    expect(setup.selectedSuiteId.value).toBe("suite-b");
    expect(setup.currentRun.value).toBeNull();
    expect(setup.showHistoryInPanel.value).toBe(false);

    // Late run events for suite-a must be ignored while suite-b is active
    setup.onRunCompleted(runA);
    setup.onRunSelected(runA);
    expect(setup.currentRun.value).toBeNull();

    // Creating a suite also resets run/history state
    setup.currentRun.value = makeRun({ id: "run-b", suite_id: "suite-b" });
    setup.showHistoryInPanel.value = true;
    createSuiteMock.mockResolvedValue(makeSuite({ id: "suite-c", name: "New Eval Suite" }));
    await setup.createSuite();
    expect(setup.selectedSuiteId.value).toBe("suite-c");
    expect(setup.currentRun.value).toBeNull();
    expect(setup.showHistoryInPanel.value).toBe(false);

    // Deleting a suite clears run/history state even when another suite is auto-selected
    setup.currentRun.value = makeRun({ id: "run-c", suite_id: "suite-c" });
    setup.showHistoryInPanel.value = true;
    const origConfirm = globalThis.confirm;
    globalThis.confirm = () => true;
    deleteSuiteMock.mockResolvedValue(undefined);
    try {
      await setup.deleteSuite();
    } finally {
      globalThis.confirm = origConfirm;
    }
    expect(setup.currentRun.value).toBeNull();
    expect(setup.showHistoryInPanel.value).toBe(false);
  });
});

describe("EvalsLeftPanel suite isolation and debounced autosave", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    updateSuiteMock.mockReset();
    listLLMMock.mockReset();
    getModelsMock.mockReset();
    listLLMMock.mockResolvedValue([]);
    getModelsMock.mockResolvedValue([]);
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("saves pending prompt/name to the original suiteId and resets settings when switching to a suite with no runs", async () => {
    const suiteA = makeSuite({ id: "suite-a", name: "New Eval Suite", system_prompt: "" });
    const suiteB = makeSuite({ id: "suite-b", name: "New Eval Suite", system_prompt: "" });
    updateSuiteMock.mockImplementation(async (id: string, data: Partial<EvalSuite>) =>
      makeSuite({ id, ...data }),
    );

    const state = reactive<{
      suite: EvalSuite;
      currentRun: EvalRun | null;
      lastRun: EvalRunListItem | null;
    }>({
      suite: suiteA,
      currentRun: null,
      lastRun: makeRunListItem(),
    });

    interface LeftPanelSetup {
      systemPrompt: { value: string };
      suiteName: { value: string };
      scoringMethod: { value: string };
      temperature: { value: number };
      reasoningEffort: { value: string };
      runsPerTest: { value: number };
    }

    const { setup } = mountSetup<LeftPanelSetup>(EvalsLeftPanel, state);
    expect(setup.scoringMethod.value).toBe("llm_judge");
    expect(setup.temperature.value).toBe(0.2);
    expect(setup.reasoningEffort.value).toBe("high");
    expect(setup.runsPerTest.value).toBe(3);

    // Edit Suite A's system prompt and name within the 1s debounce window
    setup.systemPrompt.value = "Draft prompt for A";
    setup.suiteName.value = "Renamed A";

    // Switch to Suite B (which has identical initial system_prompt="" and name="New Eval Suite", and no runs)
    state.suite = suiteB;
    state.lastRun = null;
    await nextTick();
    await vi.runAllTimersAsync();

    // Pending edits must target suite-a, never suite-b
    expect(updateSuiteMock).toHaveBeenCalledWith("suite-a", {
      system_prompt: "Draft prompt for A",
    });
    expect(updateSuiteMock).toHaveBeenCalledWith("suite-a", {
      name: "Renamed A",
    });
    expect(updateSuiteMock).not.toHaveBeenCalledWith("suite-b", expect.anything());

    // Suite B starts clean with default settings and empty prompt
    expect(setup.systemPrompt.value).toBe("");
    expect(setup.suiteName.value).toBe("New Eval Suite");
    expect(setup.scoringMethod.value).toBe("exact_match");
    expect(setup.temperature.value).toBe(0.7);
    expect(setup.reasoningEffort.value).toBe("medium");
    expect(setup.runsPerTest.value).toBe(1);
  });
});

describe("EvalsTestCasesPanel dual-field and suite-switch autosave", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    updateTestCaseMock.mockReset();
    getSuiteMock.mockReset();
    getModelsMock.mockReset();
    getModelsMock.mockResolvedValue([]);
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("saves both input and expected_output when edited within 1s and targets captured suiteId on switch", async () => {
    const suiteA = makeSuite({
      id: "suite-a",
      test_cases: [
        {
          id: "tc-1",
          suite_id: "suite-a",
          input: "in-0",
          expected_output: "out-0",
          input_mode: "text",
          expected_mode: "text",
          order_index: 0,
          created_at: "",
          updated_at: "",
        },
      ],
    });
    const suiteB = makeSuite({ id: "suite-b", test_cases: [] });
    updateTestCaseMock.mockResolvedValue({});
    getSuiteMock.mockResolvedValue(suiteA);

    const state = reactive<{ suite: EvalSuite }>({ suite: suiteA });

    interface TestCasesSetup {
      debouncedSaveTc: (tcId: string, field: "input" | "expected_output", value: string) => void;
    }

    const { setup } = mountSetup<TestCasesSetup>(EvalsTestCasesPanel, state);

    setup.debouncedSaveTc("tc-1", "input", "new input");
    setup.debouncedSaveTc("tc-1", "expected_output", "new expected");

    // Switch suites before the 1s debounce expires
    state.suite = suiteB;
    await nextTick();
    await vi.runAllTimersAsync();

    expect(updateTestCaseMock).toHaveBeenCalledTimes(2);
    expect(updateTestCaseMock).toHaveBeenCalledWith("suite-a", "tc-1", {
      input: "new input",
    });
    expect(updateTestCaseMock).toHaveBeenCalledWith("suite-a", "tc-1", {
      expected_output: "new expected",
    });
    expect(updateTestCaseMock).not.toHaveBeenCalledWith("suite-b", expect.anything(), expect.anything());
  });
});
