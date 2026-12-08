import type { UpdateSuiteRequest } from "@/types/evals";

type SuiteField = "system_prompt" | "name";
export type TestCaseTextField = "input" | "expected_output";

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
  ) => Promise<void>;
  onError?: (error: unknown) => void;
}

export interface TestCaseAutosave {
  schedule: (suiteId: string, tcId: string, field: TestCaseTextField, value: string) => void;
  hasPending: (suiteId?: string) => boolean;
  flush: (suiteId?: string) => Promise<void>;
  cancel: (suiteId?: string) => void;
}

export function createTestCaseAutosave(options: TestCaseAutosaveOptions): TestCaseAutosave {
  const delayMs = options.delayMs ?? 1000;
  const pending = new Map<string, PendingTcTask>();

  async function runTask(task: PendingTcTask): Promise<void> {
    try {
      await options.onSave(task.suiteId, task.tcId, task.field, task.value);
    } catch (error) {
      options.onError?.(error);
    }
  }

  function schedule(
    suiteId: string,
    tcId: string,
    field: TestCaseTextField,
    value: string,
  ): void {
    const key = `${suiteId}:${tcId}:${field}`;
    const existing = pending.get(key);
    if (existing) clearTimeout(existing.timer);
    const task: PendingTcTask = {
      suiteId,
      tcId,
      field,
      value,
      timer: setTimeout(() => {
        pending.delete(key);
        void runTask(task);
      }, delayMs),
    };
    pending.set(key, task);
  }

  function hasPending(suiteId?: string): boolean {
    if (suiteId === undefined) return pending.size > 0;
    for (const task of pending.values()) {
      if (task.suiteId === suiteId) return true;
    }
    return false;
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
    flush,
    cancel,
  };
}
