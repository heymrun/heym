import { getCurrentInstance, onUnmounted, ref } from "vue";

import type {
  EvalSuite,
  UpdateSuiteRequest,
  UpdateTestCaseRequest,
} from "@/types/evals";

import { evalsApi } from "@/services/api";

export type EvalTestCaseField = "input" | "expected_output";

type SuiteField = "system_prompt" | "name";

const SUITE_SAVE_DELAY_MS: Record<SuiteField, number> = {
  system_prompt: 1000,
  name: 500,
};

const TEST_CASE_SAVE_DELAY_MS = 1000;

export interface EvalSuiteAutosaveOptions {
  /**
   * Called with the saved suite after every save. A plain callback, not a
   * component emit: an emit does nothing once the owning panel unmounted in
   * Vue 3.5, but a flushed save still has to update the suite list.
   */
  onSuiteUpdated: (suite: EvalSuite) => void;
}

export interface EvalSuiteAutosave {
  scheduleSuiteSave(
    suiteId: string,
    field: SuiteField,
    value: string,
    serverValue: string,
  ): void;
  scheduleTestCaseSave(
    suiteId: string,
    tcId: string,
    field: EvalTestCaseField,
    value: string,
  ): void;
  setDraft(tcId: string, field: EvalTestCaseField, value: string): void;
  draftValue(tcId: string, field: EvalTestCaseField, fallback: string): string;
  flushSuiteSaves(): Promise<void>;
  flushTestCaseSaves(): Promise<void>;
  flushAll(): Promise<void>;
}

interface PendingSuiteSave {
  suiteId: string;
  field: SuiteField;
  value: string;
  serverValue: string;
  timer: ReturnType<typeof setTimeout>;
}

interface PendingTestCaseSave {
  suiteId: string;
  tcId: string;
  field: EvalTestCaseField;
  value: string;
  timer: ReturnType<typeof setTimeout>;
}

function testCaseDraftKey(tcId: string, field: EvalTestCaseField): string {
  return `${tcId}:${field}`;
}

/**
 * Debounced autosaves for Prompt Evals, shared by the left and test-cases
 * panels. Every save captures the suite id when it is scheduled, so switching
 * suites inside the debounce window can never retarget it, and pending saves
 * are flushed (not dropped) when the panel unmounts.
 */
export function useEvalSuiteAutosave(
  options: EvalSuiteAutosaveOptions,
): EvalSuiteAutosave {
  const drafts = ref(new Map<string, string>());
  const pendingSuiteSaves = new Map<string, PendingSuiteSave>();
  const pendingTestCaseSaves = new Map<string, PendingTestCaseSave>();

  async function runSuiteSave(save: PendingSuiteSave): Promise<void> {
    if (save.value === save.serverValue) return;
    try {
      const patch: UpdateSuiteRequest =
        save.field === "name"
          ? { name: save.value }
          : { system_prompt: save.value };
      const updated = await evalsApi.updateSuite(save.suiteId, patch);
      options.onSuiteUpdated(updated);
    } catch (e) {
      console.error("Failed to save suite:", e);
    }
  }

  function scheduleSuiteSave(
    suiteId: string,
    field: SuiteField,
    value: string,
    serverValue: string,
  ): void {
    const previous = pendingSuiteSaves.get(field);
    if (previous) {
      clearTimeout(previous.timer);
      pendingSuiteSaves.delete(field);
    }
    // Typing back to what the server already has cancels the pending save.
    if (value === serverValue) return;
    const save: PendingSuiteSave = {
      suiteId,
      field,
      value,
      serverValue,
      timer: setTimeout(() => {
        pendingSuiteSaves.delete(field);
        void runSuiteSave(save);
      }, SUITE_SAVE_DELAY_MS[field]),
    };
    pendingSuiteSaves.set(field, save);
  }

  async function flushSuiteSaves(): Promise<void> {
    const saves = [...pendingSuiteSaves.values()];
    pendingSuiteSaves.clear();
    for (const save of saves) {
      clearTimeout(save.timer);
      await runSuiteSave(save);
    }
  }

  async function runTestCaseSave(save: PendingTestCaseSave): Promise<void> {
    try {
      const patch: UpdateTestCaseRequest =
        save.field === "input"
          ? { input: save.value }
          : { expected_output: save.value };
      await evalsApi.updateTestCase(save.suiteId, save.tcId, patch);
      const updated = await evalsApi.getSuite(save.suiteId);
      options.onSuiteUpdated(updated);
      // Only drop the draft when nothing newer was typed while saving.
      const key = testCaseDraftKey(save.tcId, save.field);
      if (drafts.value.get(key) === save.value) drafts.value.delete(key);
    } catch (e) {
      console.error("Failed to save test case:", e);
    }
  }

  function scheduleTestCaseSave(
    suiteId: string,
    tcId: string,
    field: EvalTestCaseField,
    value: string,
  ): void {
    const key = testCaseDraftKey(tcId, field);
    const previous = pendingTestCaseSaves.get(key);
    if (previous) {
      clearTimeout(previous.timer);
      pendingTestCaseSaves.delete(key);
    }
    const save: PendingTestCaseSave = {
      suiteId,
      tcId,
      field,
      value,
      timer: setTimeout(() => {
        pendingTestCaseSaves.delete(key);
        void runTestCaseSave(save);
      }, TEST_CASE_SAVE_DELAY_MS),
    };
    pendingTestCaseSaves.set(key, save);
  }

  async function flushTestCaseSaves(): Promise<void> {
    const saves = [...pendingTestCaseSaves.values()];
    pendingTestCaseSaves.clear();
    for (const save of saves) {
      clearTimeout(save.timer);
      await runTestCaseSave(save);
    }
  }

  async function flushAll(): Promise<void> {
    await flushSuiteSaves();
    await flushTestCaseSaves();
  }

  function setDraft(tcId: string, field: EvalTestCaseField, value: string): void {
    drafts.value.set(testCaseDraftKey(tcId, field), value);
  }

  function draftValue(
    tcId: string,
    field: EvalTestCaseField,
    fallback: string,
  ): string {
    return drafts.value.get(testCaseDraftKey(tcId, field)) ?? fallback;
  }

  // Inside a component setup the unmount flush keeps an edit made right
  // before switching suites; outside setup (unit tests) there is no owner.
  if (getCurrentInstance()) {
    onUnmounted(() => {
      void flushAll();
    });
  }

  return {
    scheduleSuiteSave,
    scheduleTestCaseSave,
    setDraft,
    draftValue,
    flushSuiteSaves,
    flushTestCaseSaves,
    flushAll,
  };
}
