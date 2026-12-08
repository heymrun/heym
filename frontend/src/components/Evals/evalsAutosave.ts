import { onScopeDispose, ref, watch, type Ref } from "vue";

import { evalsApi } from "@/services/api";
import type { EvalSuite, UpdateSuiteRequest } from "@/types/evals";

type SuiteField = "system_prompt" | "name";
export type TestCaseTextField = "input" | "expected_output";

export interface CarriedRunSettings {
  credential_id?: string | null;
  models: string[];
  scoring_method: string;
  temperature?: number | null;
  reasoning_effort?: string | null;
  runs_per_test?: number | null;
  judge_credential_id?: string | null;
  judge_model?: string | null;
}

interface PendingSuiteTask {
  suiteId: string;
  field: SuiteField;
  timer: ReturnType<typeof setTimeout>;
  run: () => Promise<void>;
}

interface PendingTcTask {
  suiteId: string;
  tcId: string;
  field: TestCaseTextField;
  value: string;
  revision: number;
  timer: ReturnType<typeof setTimeout>;
}

export interface SuiteFieldAutosaveOptions {
  promptDelayMs?: number;
  nameDelayMs?: number;
  onSave: (suiteId: string, data: UpdateSuiteRequest) => Promise<void>;
  onError?: (field: SuiteField, error: unknown) => void;
}

export interface SuiteFieldAutosave {
  schedulePrompt: (suiteId: string, systemPrompt: string) => void;
  scheduleName: (suiteId: string, rawName: string, originalName: string) => void;
  hasPendingPrompt: (suiteId: string) => boolean;
  hasPendingName: (suiteId: string) => boolean;
  flush: (suiteId?: string) => Promise<void>;
  cancel: (suiteId?: string) => void;
}

export function createSuiteFieldAutosave(options: SuiteFieldAutosaveOptions): SuiteFieldAutosave {
  const promptDelayMs = options.promptDelayMs ?? 1000;
  const nameDelayMs = options.nameDelayMs ?? 500;
  const pending = new Map<string, PendingSuiteTask>();

  function scheduleTask(key: string, delayMs: number, task: Omit<PendingSuiteTask, "timer">): void {
    const existing = pending.get(key);
    if (existing) clearTimeout(existing.timer);
    const timer = setTimeout(() => {
      pending.delete(key);
      void task.run();
    }, delayMs);
    pending.set(key, { ...task, timer });
  }

  function schedulePrompt(suiteId: string, systemPrompt: string): void {
    const key = `${suiteId}:system_prompt`;
    scheduleTask(key, promptDelayMs, {
      suiteId,
      field: "system_prompt",
      run: async () => {
        try {
          await options.onSave(suiteId, { system_prompt: systemPrompt });
        } catch (error) {
          options.onError?.("system_prompt", error);
        }
      },
    });
  }

  function scheduleName(suiteId: string, rawName: string, originalName: string): void {
    const key = `${suiteId}:name`;
    scheduleTask(key, nameDelayMs, {
      suiteId,
      field: "name",
      run: async () => {
        const trimmed = rawName.trim();
        if (!trimmed || trimmed === originalName) return;
        try {
          await options.onSave(suiteId, { name: trimmed });
        } catch (error) {
          options.onError?.("name", error);
        }
      },
    });
  }

  function hasPendingPrompt(suiteId: string): boolean {
    return pending.has(`${suiteId}:system_prompt`);
  }

  function hasPendingName(suiteId: string): boolean {
    return pending.has(`${suiteId}:name`);
  }

  async function flush(suiteId?: string): Promise<void> {
    const tasks: PendingSuiteTask[] = [];
    for (const [key, task] of pending.entries()) {
      if (suiteId !== undefined && task.suiteId !== suiteId) continue;
      clearTimeout(task.timer);
      pending.delete(key);
      tasks.push(task);
    }
    await Promise.all(tasks.map((task) => task.run()));
  }

  function cancel(suiteId?: string): void {
    for (const [key, task] of pending.entries()) {
      if (suiteId !== undefined && task.suiteId !== suiteId) continue;
      clearTimeout(task.timer);
      pending.delete(key);
    }
  }

  return {
    schedulePrompt,
    scheduleName,
    hasPendingPrompt,
    hasPendingName,
    flush,
    cancel,
  };
}

export interface TestCaseAutosaveOptions {
  delayMs?: number;
  onSave: (
    suiteId: string,
    tcId: string,
    field: TestCaseTextField,
    value: string,
    revision: number,
  ) => Promise<void>;
  onError?: (error: unknown) => void;
}

export interface TestCaseAutosave {
  schedule: (suiteId: string, tcId: string, field: TestCaseTextField, value: string) => number;
  hasPending: (suiteId?: string) => boolean;
  hasPendingKey: (suiteId: string, tcId: string, field: TestCaseTextField) => boolean;
  getRevision: (tcId: string, field: TestCaseTextField) => number;
  flush: (suiteId?: string) => Promise<void>;
  cancel: (suiteId?: string) => void;
}

export function createTestCaseAutosave(options: TestCaseAutosaveOptions): TestCaseAutosave {
  const delayMs = options.delayMs ?? 1000;
  const pending = new Map<string, PendingTcTask>();
  const revisions = new Map<string, number>();

  async function runTask(task: PendingTcTask): Promise<void> {
    try {
      await options.onSave(task.suiteId, task.tcId, task.field, task.value, task.revision);
    } catch (error) {
      options.onError?.(error);
    }
  }

  function schedule(
    suiteId: string,
    tcId: string,
    field: TestCaseTextField,
    value: string,
  ): number {
    const key = `${suiteId}:${tcId}:${field}`;
    const cellKey = `${tcId}:${field}`;
    const revision = (revisions.get(cellKey) ?? 0) + 1;
    revisions.set(cellKey, revision);
    const existing = pending.get(key);
    if (existing) clearTimeout(existing.timer);
    const task: PendingTcTask = {
      suiteId,
      tcId,
      field,
      value,
      revision,
      timer: setTimeout(() => {
        pending.delete(key);
        void runTask(task);
      }, delayMs),
    };
    pending.set(key, task);
    return revision;
  }

  function hasPending(suiteId?: string): boolean {
    if (suiteId === undefined) return pending.size > 0;
    for (const task of pending.values()) {
      if (task.suiteId === suiteId) return true;
    }
    return false;
  }

  function hasPendingKey(suiteId: string, tcId: string, field: TestCaseTextField): boolean {
    return pending.has(`${suiteId}:${tcId}:${field}`);
  }

  function getRevision(tcId: string, field: TestCaseTextField): number {
    return revisions.get(`${tcId}:${field}`) ?? 0;
  }

  async function flush(suiteId?: string): Promise<void> {
    const tasks: PendingTcTask[] = [];
    for (const [key, task] of pending.entries()) {
      if (suiteId !== undefined && task.suiteId !== suiteId) continue;
      clearTimeout(task.timer);
      pending.delete(key);
      tasks.push(task);
    }
    await Promise.all(tasks.map((task) => runTask(task)));
  }

  function cancel(suiteId?: string): void {
    for (const [key, task] of pending.entries()) {
      if (suiteId !== undefined && task.suiteId !== suiteId) continue;
      clearTimeout(task.timer);
      pending.delete(key);
    }
  }

  return {
    schedule,
    hasPending,
    hasPendingKey,
    getRevision,
    flush,
    cancel,
  };
}

export interface UseLeftPanelSuiteSyncOptions {
  getSuite: () => EvalSuite;
  systemPrompt: Ref<string>;
  suiteName: Ref<string>;
  onSaved: (updated: EvalSuite) => void;
  onSuiteSwitched?: () => void;
}

export function useLeftPanelSuiteSync(options: UseLeftPanelSuiteSyncOptions): {
  flush: (suiteId?: string) => Promise<void>;
} {
  let ignoringPromptWatch = false;
  let ignoringNameWatch = false;

  const autosave = createSuiteFieldAutosave({
    onSave: async (suiteId, data) => {
      const updated = await evalsApi.updateSuite(suiteId, data);
      options.onSaved(updated);
    },
    onError: (field, error) => {
      console.error(field === "name" ? "Failed to save suite name:" : "Failed to save prompt:", error);
    },
  });

  function setPrompt(value: string): void {
    if (options.systemPrompt.value === value) return;
    ignoringPromptWatch = true;
    options.systemPrompt.value = value;
    ignoringPromptWatch = false;
  }

  function setName(value: string): void {
    if (options.suiteName.value === value) return;
    ignoringNameWatch = true;
    options.suiteName.value = value;
    ignoringNameWatch = false;
  }

  watch(
    () => options.getSuite().system_prompt,
    (v) => {
      if (autosave.hasPendingPrompt(options.getSuite().id)) return;
      setPrompt(v ?? "");
    },
    { immediate: true, flush: "sync" },
  );

  watch(
    () => options.getSuite().name,
    (v) => {
      if (autosave.hasPendingName(options.getSuite().id)) return;
      setName(v ?? "");
    },
    { immediate: true, flush: "sync" },
  );

  watch(
    options.systemPrompt,
    () => {
      if (ignoringPromptWatch) return;
      autosave.schedulePrompt(options.getSuite().id, options.systemPrompt.value);
    },
    { flush: "sync" },
  );

  watch(
    options.suiteName,
    () => {
      if (ignoringNameWatch) return;
      const suite = options.getSuite();
      autosave.scheduleName(suite.id, options.suiteName.value, suite.name);
    },
    { flush: "sync" },
  );

  watch(
    () => options.getSuite().id,
    (newId, oldId) => {
      if (oldId && newId !== oldId) {
        void autosave.flush(oldId);
        const suite = options.getSuite();
        setPrompt(suite.system_prompt ?? "");
        setName(suite.name ?? "");
      }
      options.onSuiteSwitched?.();
    },
    { immediate: true, flush: "sync" },
  );

  onScopeDispose(() => {
    void autosave.flush();
  });

  return { flush: autosave.flush };
}

export interface UseTestCasesPanelAutosaveOptions {
  getSuite: () => EvalSuite;
  savingTestCaseId: Ref<string | null>;
  onSaved: (updated: EvalSuite) => void;
}

export function useTestCasesPanelAutosave(options: UseTestCasesPanelAutosaveOptions): {
  debouncedSaveTc: (tcId: string, field: TestCaseTextField, value: string) => void;
  getCellValue: (tcId: string, field: TestCaseTextField, serverValue: string) => string;
  flush: (suiteId?: string) => Promise<void>;
} {
  const drafts = ref<Record<string, string>>({});
  const inFlightBySuite = new Map<string, number>();
  const inFlightCells = new Map<string, number>();
  const savedCellsPendingRefresh = new Map<string, number>();
  let isUnmounted = false;

  const tcAutosave = createTestCaseAutosave({
    onSave: async (suiteId, tcId, field, value, revision) => {
      const cellKey = `${suiteId}:${tcId}:${field}`;
      inFlightBySuite.set(suiteId, (inFlightBySuite.get(suiteId) ?? 0) + 1);
      inFlightCells.set(cellKey, (inFlightCells.get(cellKey) ?? 0) + 1);
      options.savingTestCaseId.value = tcId;
      let saved = false;
      try {
        await evalsApi.updateTestCase(suiteId, tcId, { [field]: value });
        saved = true;
      } catch (e) {
        console.error("Save failed:", e);
      } finally {
        const suiteRemaining = (inFlightBySuite.get(suiteId) ?? 1) - 1;
        if (suiteRemaining <= 0) inFlightBySuite.delete(suiteId);
        else inFlightBySuite.set(suiteId, suiteRemaining);

        const cellRemaining = (inFlightCells.get(cellKey) ?? 1) - 1;
        if (cellRemaining <= 0) inFlightCells.delete(cellKey);
        else inFlightCells.set(cellKey, cellRemaining);

        if (options.savingTestCaseId.value === tcId) {
          options.savingTestCaseId.value = null;
        }
      }

      if (saved) {
        savedCellsPendingRefresh.set(`${tcId}:${field}`, revision);
      }

      if (saved && !isUnmounted && !tcAutosave.hasPending(suiteId) && !inFlightBySuite.has(suiteId)) {
        try {
          const updated = await evalsApi.getSuite(suiteId);
          if (!isUnmounted) options.onSaved(updated);
          if (options.getSuite().id === suiteId) {
            const nextDrafts = { ...drafts.value };
            for (const [draftKey, savedRev] of savedCellsPendingRefresh.entries()) {
              const [dTcId, dField] = draftKey.split(":") as [string, TestCaseTextField];
              const fullKey = `${suiteId}:${dTcId}:${dField}`;
              if (
                tcAutosave.getRevision(dTcId, dField) === savedRev &&
                !tcAutosave.hasPendingKey(suiteId, dTcId, dField) &&
                !inFlightCells.has(fullKey)
              ) {
                delete nextDrafts[draftKey];
                savedCellsPendingRefresh.delete(draftKey);
              }
            }
            drafts.value = nextDrafts;
          }
        } catch (e) {
          console.error("Refresh after save failed:", e);
        }
      }
    },
  });

  watch(
    () => options.getSuite().id,
    (newId, oldId) => {
      if (oldId && newId !== oldId) {
        void tcAutosave.flush(oldId);
        drafts.value = {};
        savedCellsPendingRefresh.clear();
      }
    },
    { flush: "sync" },
  );

  onScopeDispose(() => {
    isUnmounted = true;
    void tcAutosave.flush();
  });

  function debouncedSaveTc(tcId: string, field: TestCaseTextField, value: string): void {
    const suiteId = options.getSuite().id;
    drafts.value = { ...drafts.value, [`${tcId}:${field}`]: value };
    tcAutosave.schedule(suiteId, tcId, field, value);
  }

  function getCellValue(tcId: string, field: TestCaseTextField, serverValue: string): string {
    const draft = drafts.value[`${tcId}:${field}`];
    return draft !== undefined ? draft : serverValue;
  }

  return {
    debouncedSaveTc,
    getCellValue,
    flush: tcAutosave.flush,
  };
}
