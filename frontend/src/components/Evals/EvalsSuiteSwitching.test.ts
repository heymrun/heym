import { createPinia, setActivePinia } from "pinia";
import { createSSRApp, h, nextTick, reactive, ref, effectScope } from "vue";
import { renderToString } from "vue/server-renderer";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import EvalsLeftPanel from "@/components/Evals/EvalsLeftPanel.vue";
import EvalsTestCasesPanel from "@/components/Evals/EvalsTestCasesPanel.vue";
import {
  type CarriedRunSettings,
  createSuiteFieldAutosave,
  createTestCaseAutosave,
  useLeftPanelSuiteSync,
  useTestCasesPanelAutosave,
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
  stop: () => Promise<void>;
} {
  const emitted: Array<{ event: string; args: unknown[] }> = [];
  const holder: { setup: T | null } = { setup: null };
  let releaseRender!: () => void;
  const holdPromise = new Promise<void>((resolve) => {
    releaseRender = resolve;
  });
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
      return () => h({ async setup() { await holdPromise; return () => h("div"); } });
    },
  });
  app.use(pinia);
  const renderPromise = renderToString(app);
  if (!holder.setup) throw new Error("Failed to initialize component setup");
  return {
    setup: holder.setup,
    emitted,
    stop: async () => {
      releaseRender();
      await renderPromise;
    },
  };
}

describe("evalsAutosave helpers and composables", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    updateSuiteMock.mockReset();
    updateTestCaseMock.mockReset();
    getSuiteMock.mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("captures suiteId at schedule time and flushes pending edits to the original suite", async () => {
    const onSave = vi.fn(async () => {});
    const autosave = createSuiteFieldAutosave({ onSave });

    autosave.schedulePrompt("suite-a", "Prompt A");
    autosave.scheduleName("suite-a", "Suite A Renamed", "New Eval Suite");

    await autosave.flush("suite-a");
    expect(onSave).toHaveBeenCalledTimes(2);
    expect(onSave).toHaveBeenCalledWith("suite-a", { system_prompt: "Prompt A" });
    expect(onSave).toHaveBeenCalledWith("suite-a", { name: "Suite A Renamed" });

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
    expect(onSave).toHaveBeenCalledWith("suite-a", "tc-1", "input", "Updated input", 1);
    expect(onSave).toHaveBeenCalledWith(
      "suite-a",
      "tc-1",
      "expected_output",
      "Updated expected",
      1,
    );
  });

  it("updates suite state via onSaved callback even when flushed after scope disposal", async () => {
    const suite = ref(makeSuite({ id: "suite-a", name: "Old Name" }));
    const systemPrompt = ref("");
    const suiteName = ref("");
    const onSaved = vi.fn();
    updateSuiteMock.mockResolvedValue(makeSuite({ id: "suite-a", name: "Renamed After Switch" }));

    const scope = effectScope();
    scope.run(() => {
      useLeftPanelSuiteSync({
        getSuite: () => suite.value,
        systemPrompt,
        suiteName,
        onSaved,
      });
    });

    suiteName.value = "Renamed After Switch";
    scope.stop();
    await Promise.resolve();
    await Promise.resolve();

    expect(updateSuiteMock).toHaveBeenCalledWith("suite-a", { name: "Renamed After Switch" });
    expect(onSaved).toHaveBeenCalledWith(
      expect.objectContaining({ id: "suite-a", name: "Renamed After Switch" }),
    );
  });

  it("preserves a test case cell's typed draft across re-renders until its save refreshes", async () => {
    const suite = ref(
      makeSuite({
        id: "suite-a",
        test_cases: [
          {
            id: "tc-1",
            suite_id: "suite-a",
            input: "initial input",
            expected_output: "initial expected",
            input_mode: "text",
            expected_mode: "text",
            order_index: 0,
            created_at: "",
            updated_at: "",
          },
          {
            id: "tc-2",
            suite_id: "suite-a",
            input: "row 2 initial",
            expected_output: "",
            input_mode: "text",
            expected_mode: "text",
            order_index: 1,
            created_at: "",
            updated_at: "",
          },
        ],
      }),
    );
    const savingTestCaseId = ref<string | null>(null);
    const onSaved = vi.fn((updated: EvalSuite) => {
      suite.value = updated;
    });

    let resolveRow1Save!: () => void;
    updateTestCaseMock.mockImplementation(
      () =>
        new Promise<void>((resolve) => {
          resolveRow1Save = resolve;
        }),
    );
    getSuiteMock.mockImplementation(async () =>
      makeSuite({
        id: "suite-a",
        test_cases: [
          {
            id: "tc-1",
            suite_id: "suite-a",
            input: "row 1 saved",
            expected_output: "initial expected",
            input_mode: "text",
            expected_mode: "text",
            order_index: 0,
            created_at: "",
            updated_at: "",
          },
          {
            id: "tc-2",
            suite_id: "suite-a",
            input: "row 2 initial",
            expected_output: "",
            input_mode: "text",
            expected_mode: "text",
            order_index: 1,
            created_at: "",
            updated_at: "",
          },
        ],
      }),
    );

    const scope = effectScope();
    const api = scope.run(() =>
      useTestCasesPanelAutosave({
        getSuite: () => suite.value,
        savingTestCaseId,
        onSaved,
      }),
    )!;

    // Type in row 1 input, then wait 600ms and start typing in row 2 input
    api.debouncedSaveTc("tc-1", "input", "row 1 saved");
    await vi.advanceTimersByTimeAsync(600);
    api.debouncedSaveTc("tc-2", "input", "row 2 typing");

    // Simulate a system prompt save replacing suite.value before either test case saves
    suite.value = makeSuite({
      ...suite.value,
      system_prompt: "Updated prompt",
    });
    expect(api.getCellValue("tc-1", "input", suite.value.test_cases![0].input)).toBe("row 1 saved");
    expect(api.getCellValue("tc-2", "input", suite.value.test_cases![1].input)).toBe("row 2 typing");

    // Advance 400ms so row 1's PATCH starts while row 2 is still pending; row 2 draft stays intact
    await vi.advanceTimersByTimeAsync(400);
    resolveRow1Save();
    await Promise.resolve();
    expect(getSuiteMock).not.toHaveBeenCalled();
    expect(api.getCellValue("tc-1", "input", "initial input")).toBe("row 1 saved");
    expect(api.getCellValue("tc-2", "input", "row 2 initial")).toBe("row 2 typing");

    // Finish row 2's save; getSuite runs once and clears drafts once synced
    getSuiteMock.mockResolvedValueOnce(
      makeSuite({
        id: "suite-a",
        test_cases: [
          {
            id: "tc-1",
            suite_id: "suite-a",
            input: "row 1 saved",
            expected_output: "initial expected",
            input_mode: "text",
            expected_mode: "text",
            order_index: 0,
            created_at: "",
            updated_at: "",
          },
          {
            id: "tc-2",
            suite_id: "suite-a",
            input: "row 2 typing",
            expected_output: "",
            input_mode: "text",
            expected_mode: "text",
            order_index: 1,
            created_at: "",
            updated_at: "",
          },
        ],
      }),
    );
    await vi.advanceTimersByTimeAsync(600);
    resolveRow1Save();
    await vi.runAllTimersAsync();
    expect(getSuiteMock).toHaveBeenCalledTimes(1);
    expect(api.getCellValue("tc-2", "input", suite.value.test_cases![1].input)).toBe("row 2 typing");
    scope.stop();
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

  it("clears currentRun, showHistoryInPanel, and runs in watch(selectedSuiteId) and carries settings on createSuite", async () => {
    interface EvalsViewSetup {
      selectedSuiteId: { value: string | null };
      currentRun: { value: EvalRun | null };
      runs: { value: EvalRunListItem[] };
      showHistoryInPanel: { value: boolean };
      leftPanelRef: { value: { getRunSettingsSnapshot: () => CarriedRunSettings } | null };
      carriedSettingsForSelectedSuite: { value: CarriedRunSettings | null };
      suites: {
        value: Array<{
          id: string;
          name: string;
          description: string | null;
          created_at: string;
          suite_type: "prompt" | "agent";
        }>;
      };
      selectSuite: (id: string | null) => void;
      createSuite: () => Promise<void>;
      deleteSuite: () => Promise<void>;
      onRunCompleted: (run: EvalRun) => void;
      onRunSelected: (run: EvalRun | null) => void;
    }

    listRunsMock.mockImplementation(() => new Promise(() => {}));
    const { setup, stop } = mountSetup<EvalsViewSetup>(EvalsView, {});
    const runA = makeRun({ id: "run-a", suite_id: "suite-a" });
    setup.suites.value = [
      { id: "suite-a", name: "Suite A", description: null, created_at: "", suite_type: "prompt" },
      { id: "suite-b", name: "Suite B", description: null, created_at: "", suite_type: "prompt" },
    ];
    setup.selectedSuiteId.value = "suite-a";
    setup.currentRun.value = runA;
    setup.runs.value = [makeRunListItem({ id: "run-a" })];
    setup.showHistoryInPanel.value = true;

    // Switching suites clears currentRun, showHistoryInPanel, and stale runs immediately
    setup.selectSuite("suite-b");
    expect(setup.selectedSuiteId.value).toBe("suite-b");
    expect(setup.currentRun.value).toBeNull();
    expect(setup.showHistoryInPanel.value).toBe(false);
    expect(setup.runs.value).toEqual([]);
    expect(setup.carriedSettingsForSelectedSuite.value).toBeNull();

    // Late run events for suite-a must be ignored while suite-b is active
    setup.onRunCompleted(runA);
    setup.onRunSelected(runA);
    expect(setup.currentRun.value).toBeNull();

    // Creating a suite resets run/history/runs and carries active panel settings
    const activeSnapshot: CarriedRunSettings = {
      credential_id: "cred-1",
      models: ["gpt-4o"],
      scoring_method: "llm_judge",
      temperature: 0.3,
      reasoning_effort: "high",
      runs_per_test: 4,
      judge_credential_id: "cred-judge",
      judge_model: "gpt-4o-mini",
    };
    setup.leftPanelRef.value = { getRunSettingsSnapshot: () => activeSnapshot };
    setup.currentRun.value = makeRun({ id: "run-b", suite_id: "suite-b" });
    setup.runs.value = [makeRunListItem({ id: "run-b" })];
    setup.showHistoryInPanel.value = true;
    createSuiteMock.mockResolvedValue(makeSuite({ id: "suite-c", name: "New Eval Suite" }));
    await setup.createSuite();
    expect(setup.selectedSuiteId.value).toBe("suite-c");
    expect(setup.currentRun.value).toBeNull();
    expect(setup.showHistoryInPanel.value).toBe(false);
    expect(setup.runs.value).toEqual([]);
    expect(setup.carriedSettingsForSelectedSuite.value).toEqual(activeSnapshot);

    // Switching to another suite via picker clears carried settings
    setup.selectSuite("suite-a");
    expect(setup.carriedSettingsForSelectedSuite.value).toBeNull();

    // Deleting a suite clears run/history state
    setup.currentRun.value = makeRun({ id: "run-a", suite_id: "suite-a" });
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
    await stop();
  });
});

describe("EvalsLeftPanel suite isolation, carried settings, and debounced autosave", () => {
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

    const { setup, stop } = mountSetup<LeftPanelSetup>(EvalsLeftPanel, state);
    expect(setup.scoringMethod.value).toBe("llm_judge");
    expect(setup.temperature.value).toBe(0.2);
    expect(setup.reasoningEffort.value).toBe("high");
    expect(setup.runsPerTest.value).toBe(3);

    setup.systemPrompt.value = "Draft prompt for A";
    setup.suiteName.value = "Renamed A";

    state.suite = suiteB;
    state.lastRun = null;
    await nextTick();
    await vi.runAllTimersAsync();

    expect(updateSuiteMock).toHaveBeenCalledWith("suite-a", {
      system_prompt: "Draft prompt for A",
    });
    expect(updateSuiteMock).toHaveBeenCalledWith("suite-a", {
      name: "Renamed A",
    });
    expect(updateSuiteMock).not.toHaveBeenCalledWith("suite-b", expect.anything());

    expect(setup.systemPrompt.value).toBe("");
    expect(setup.suiteName.value).toBe("New Eval Suite");
    expect(setup.scoringMethod.value).toBe("exact_match");
    expect(setup.temperature.value).toBe(0.7);
    expect(setup.reasoningEffort.value).toBe("medium");
    expect(setup.runsPerTest.value).toBe(1);
    await stop();
  });

  it("applies carried initialSettings (credential, models, judge, temperature, effort, runs) on mount", async () => {
    listLLMMock.mockResolvedValue([{ id: "cred-1", name: "OpenAI", type: "openai" }]);
    getModelsMock.mockResolvedValue([
      { id: "gpt-4o", name: "GPT-4o" },
      { id: "gpt-4o-mini", name: "GPT-4o mini" },
    ]);

    const carried: CarriedRunSettings = {
      credential_id: "cred-1",
      models: ["gpt-4o"],
      scoring_method: "llm_judge",
      temperature: 0.3,
      reasoning_effort: "high",
      runs_per_test: 4,
      judge_credential_id: "cred-judge",
      judge_model: "gpt-4o-mini",
    };

    interface LeftPanelSetup {
      selectedCredentialId: { value: string };
      selectedModelIds: { value: Set<string> };
      scoringMethod: { value: string };
      judgeCredentialId: { value: string };
      judgeModel: { value: string };
      temperature: { value: number };
      reasoningEffort: { value: string };
      runsPerTest: { value: number };
      getRunSettingsSnapshot: () => CarriedRunSettings;
    }

    const { setup, stop } = mountSetup<LeftPanelSetup>(EvalsLeftPanel, {
      suite: makeSuite({ id: "suite-new" }),
      initialSettings: carried,
    });
    await nextTick();
    await Promise.resolve();
    await nextTick();
    await Promise.resolve();
    await vi.runAllTimersAsync();

    expect(setup.selectedCredentialId.value).toBe("cred-1");
    expect(Array.from(setup.selectedModelIds.value)).toEqual(["gpt-4o"]);
    expect(setup.scoringMethod.value).toBe("llm_judge");
    expect(setup.judgeCredentialId.value).toBe("cred-judge");
    expect(setup.judgeModel.value).toBe("gpt-4o-mini");
    expect(setup.temperature.value).toBe(0.3);
    expect(setup.reasoningEffort.value).toBe("high");
    expect(setup.runsPerTest.value).toBe(4);
    expect(setup.getRunSettingsSnapshot()).toEqual(carried);
    await stop();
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

    const { setup, stop } = mountSetup<TestCasesSetup>(EvalsTestCasesPanel, state);

    setup.debouncedSaveTc("tc-1", "input", "new input");
    setup.debouncedSaveTc("tc-1", "expected_output", "new expected");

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
    await stop();
  });
});
