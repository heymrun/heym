import { type App, createRenderer, h, ssrContextKey } from "vue";
import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { AlertPreview, AlertScope, RenotifyMode } from "@/types/alerts";

const { previewMock } = vi.hoisted(() => ({
  previewMock: vi.fn(),
}));

vi.mock("@/services/api", () => ({
  alertsApi: {
    preview: previewMock,
  },
}));

import StepReview from "@/components/Alerts/wizard/StepReview.vue";

const { createApp } = createRenderer<object, object>({
  createElement: () => ({}),
  insert: () => {},
  remove: () => {},
  setElementText: () => {},
  createText: () => ({}),
  createComment: () => ({}),
  setText: () => {},
  patchProp: () => {},
  parentNode: () => null,
  nextSibling: () => null,
});

const EMPTY_PREVIEW: AlertPreview = {
  observed_value: 0,
  threshold_value: 5,
  would_fire_now: false,
  window_start: "2026-12-13T00:00:00Z",
  window_end: "2026-12-13T00:15:00Z",
  context: {},
  backtest_fire_count: 0,
  backtest_max_observed: 0,
  lookback_hours: 24,
};

let mountedApps: App<object>[] = [];

function mountStepReview(overrides: {
  scope?: AlertScope;
  workflowId?: string | null;
  renotifyMode?: RenotifyMode;
  cooldownMinutes?: number | null;
} = {}): void {
  const pinia = createPinia();
  setActivePinia(pinia);
  const app = createApp({
    render: () =>
      h(StepReview, {
        name: "Invoice failures",
        description: null,
        alertType: "error_threshold",
        scope: overrides.scope ?? "workflow",
        workflowId: overrides.workflowId === undefined ? "wf-1" : overrides.workflowId,
        workflowName: "Invoice Sync",
        config: { window_minutes: 15, threshold_count: 5 },
        renotifyMode: overrides.renotifyMode ?? "on_recovery",
        cooldownMinutes: overrides.cooldownMinutes === undefined ? null : overrides.cooldownMinutes,
        notifyWorkflowName: null,
        notifyMode: "create",
        aiFilledFields: [],
      }),
  });
  app.use(pinia);
  app.provide(ssrContextKey, { modules: new Set() });
  app.mount({});
  mountedApps.push(app);
}

describe("StepReview backtest request payload", () => {
  beforeEach(() => {
    previewMock.mockReset();
    previewMock.mockResolvedValue(EMPTY_PREVIEW);
  });

  afterEach(() => {
    mountedApps.forEach((app) => app.unmount());
    mountedApps = [];
  });

  it("sends workflow_id as null when scope is system even if a stale workflowId prop remains", async () => {
    mountStepReview({
      scope: "system",
      workflowId: "wf-stale",
      renotifyMode: "on_recovery",
      cooldownMinutes: null,
    });
    await Promise.resolve();

    expect(previewMock).toHaveBeenCalledTimes(1);
    expect(previewMock).toHaveBeenCalledWith({
      alert_type: "error_threshold",
      scope: "system",
      workflow_id: null,
      config: { window_minutes: 15, threshold_count: 5 },
      lookback_hours: 24,
      renotify_mode: "on_recovery",
      cooldown_minutes: null,
    });
  });

  it("preserves workflow_id when scope is workflow", async () => {
    mountStepReview({
      scope: "workflow",
      workflowId: "wf-1",
    });
    await Promise.resolve();

    expect(previewMock).toHaveBeenCalledTimes(1);
    expect(previewMock).toHaveBeenCalledWith(
      expect.objectContaining({
        scope: "workflow",
        workflow_id: "wf-1",
      }),
    );
  });

  it("defaults cooldown_minutes to 60 for cooldown mode and sends null for on_recovery", async () => {
    mountStepReview({
      scope: "system",
      workflowId: null,
      renotifyMode: "cooldown",
      cooldownMinutes: null,
    });
    await Promise.resolve();

    expect(previewMock).toHaveBeenLastCalledWith(
      expect.objectContaining({
        renotify_mode: "cooldown",
        cooldown_minutes: 60,
      }),
    );

    mountStepReview({
      scope: "system",
      workflowId: null,
      renotifyMode: "on_recovery",
      cooldownMinutes: 30,
    });
    await Promise.resolve();

    expect(previewMock).toHaveBeenLastCalledWith(
      expect.objectContaining({
        renotify_mode: "on_recovery",
        cooldown_minutes: null,
      }),
    );
  });
});
