import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EvalSuite, EvalTestCase } from "@/types/evals";

import { evalsApi } from "@/services/api";

import { useEvalSuiteAutosave } from "./useEvalSuiteAutosave";

vi.mock("@/services/api", () => ({
  evalsApi: {
    updateSuite: vi.fn(),
    updateTestCase: vi.fn(),
    getSuite: vi.fn(),
  },
}));

function suite(id: string, systemPrompt = ""): EvalSuite {
  return {
    id,
    name: id,
    description: null,
    system_prompt: systemPrompt,
    scoring_method: "exact_match",
    created_at: "",
    updated_at: "",
  };
}

function testCase(id: string): EvalTestCase {
  return {
    id,
    suite_id: "suite-a",
    input: "",
    expected_output: "",
    input_mode: "text",
    expected_mode: "text",
    order_index: 0,
    created_at: "",
    updated_at: "",
  };
}

describe("useEvalSuiteAutosave", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.clearAllMocks();
    vi.mocked(evalsApi.updateSuite).mockImplementation(async (id) =>
      suite(id),
    );
    vi.mocked(evalsApi.updateTestCase).mockImplementation(async (_suiteId, tcId) =>
      testCase(tcId),
    );
    vi.mocked(evalsApi.getSuite).mockImplementation(async (id) => suite(id));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("saves a suite field to the suite id captured when scheduled", async () => {
    const updated: EvalSuite[] = [];
    const autosave = useEvalSuiteAutosave({
      onSuiteUpdated: (s) => updated.push(s),
    });
    autosave.scheduleSuiteSave("suite-a", "system_prompt", "hello", "");
    await vi.advanceTimersByTimeAsync(1000);
    expect(evalsApi.updateSuite).toHaveBeenCalledWith("suite-a", {
      system_prompt: "hello",
    });
    expect(updated).toHaveLength(1);
    expect(updated[0].id).toBe("suite-a");
  });

  it("keeps the name and prompt saves on their own delays", async () => {
    const autosave = useEvalSuiteAutosave({ onSuiteUpdated: () => {} });
    autosave.scheduleSuiteSave("suite-a", "system_prompt", "hello", "");
    autosave.scheduleSuiteSave("suite-a", "name", "Renamed", "Old name");
    await vi.advanceTimersByTimeAsync(500);
    expect(evalsApi.updateSuite).toHaveBeenCalledTimes(1);
    expect(evalsApi.updateSuite).toHaveBeenCalledWith("suite-a", {
      name: "Renamed",
    });
    await vi.advanceTimersByTimeAsync(500);
    expect(evalsApi.updateSuite).toHaveBeenCalledTimes(2);
    expect(evalsApi.updateSuite).toHaveBeenCalledWith("suite-a", {
      system_prompt: "hello",
    });
  });

  it("drops a pending save when the value is typed back to the server value", async () => {
    const autosave = useEvalSuiteAutosave({ onSuiteUpdated: () => {} });
    autosave.scheduleSuiteSave("suite-a", "system_prompt", "hello", "");
    autosave.scheduleSuiteSave("suite-a", "system_prompt", "", "");
    await vi.advanceTimersByTimeAsync(1000);
    expect(evalsApi.updateSuite).not.toHaveBeenCalled();
  });

  it("flushAll sends pending saves immediately and still notifies", async () => {
    const updated: EvalSuite[] = [];
    const autosave = useEvalSuiteAutosave({
      onSuiteUpdated: (s) => updated.push(s),
    });
    autosave.scheduleSuiteSave("suite-a", "system_prompt", "hello", "");
    autosave.scheduleSuiteSave("suite-a", "name", "Renamed", "Old name");
    await autosave.flushAll();
    expect(evalsApi.updateSuite).toHaveBeenCalledTimes(2);
    expect(updated).toHaveLength(2);
    await vi.advanceTimersByTimeAsync(2000);
    expect(evalsApi.updateSuite).toHaveBeenCalledTimes(2);
  });

  it("saves input and expected_output of the same row independently", async () => {
    const autosave = useEvalSuiteAutosave({ onSuiteUpdated: () => {} });
    autosave.scheduleTestCaseSave("suite-a", "tc-1", "input", "hello input");
    autosave.scheduleTestCaseSave("suite-a", "tc-1", "expected_output", "hello expected");
    await vi.advanceTimersByTimeAsync(1000);
    expect(evalsApi.updateTestCase).toHaveBeenCalledTimes(2);
    expect(evalsApi.updateTestCase).toHaveBeenCalledWith("suite-a", "tc-1", {
      input: "hello input",
    });
    expect(evalsApi.updateTestCase).toHaveBeenCalledWith("suite-a", "tc-1", {
      expected_output: "hello expected",
    });
    // The follow-up detail fetch also uses the captured suite id.
    expect(evalsApi.getSuite).toHaveBeenCalledWith("suite-a");
  });

  it("a later edit replaces the pending save for the same cell", async () => {
    const autosave = useEvalSuiteAutosave({ onSuiteUpdated: () => {} });
    autosave.scheduleTestCaseSave("suite-a", "tc-1", "input", "a");
    autosave.scheduleTestCaseSave("suite-a", "tc-1", "input", "ab");
    await vi.advanceTimersByTimeAsync(1000);
    expect(evalsApi.updateTestCase).toHaveBeenCalledTimes(1);
    expect(evalsApi.updateTestCase).toHaveBeenCalledWith("suite-a", "tc-1", {
      input: "ab",
    });
  });

  it("keeps the typed draft until its save returns, then clears it", async () => {
    const autosave = useEvalSuiteAutosave({ onSuiteUpdated: () => {} });
    let resolveUpdate!: (value: EvalTestCase) => void;
    vi.mocked(evalsApi.updateTestCase).mockImplementation(
      () =>
        new Promise<EvalTestCase>((resolve) => {
          resolveUpdate = resolve;
        }),
    );
    autosave.setDraft("tc-1", "input", "hello");
    autosave.scheduleTestCaseSave("suite-a", "tc-1", "input", "hello");
    await vi.advanceTimersByTimeAsync(1000);
    expect(evalsApi.updateTestCase).toHaveBeenCalledTimes(1);
    expect(autosave.draftValue("tc-1", "input", "")).toBe("hello");
    resolveUpdate(testCase("tc-1"));
    await vi.advanceTimersByTimeAsync(0);
    await vi.advanceTimersByTimeAsync(0);
    expect(autosave.draftValue("tc-1", "input", "")).toBe("");
  });

  it("does not clear a draft the user kept typing in while saving", async () => {
    const autosave = useEvalSuiteAutosave({ onSuiteUpdated: () => {} });
    let resolveUpdate!: (value: EvalTestCase) => void;
    vi.mocked(evalsApi.updateTestCase).mockImplementation(
      () =>
        new Promise<EvalTestCase>((resolve) => {
          resolveUpdate = resolve;
        }),
    );
    autosave.setDraft("tc-1", "input", "ab");
    autosave.scheduleTestCaseSave("suite-a", "tc-1", "input", "ab");
    await vi.advanceTimersByTimeAsync(1000);
    autosave.setDraft("tc-1", "input", "abc");
    autosave.scheduleTestCaseSave("suite-a", "tc-1", "input", "abc");
    resolveUpdate(testCase("tc-1"));
    await vi.advanceTimersByTimeAsync(0);
    await vi.advanceTimersByTimeAsync(0);
    expect(autosave.draftValue("tc-1", "input", "")).toBe("abc");
  });
});
