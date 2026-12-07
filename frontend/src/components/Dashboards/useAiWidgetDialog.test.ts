import { beforeEach, describe, expect, it, vi } from "vitest";

import { useAiWidgetDialog } from "@/components/Dashboards/useAiWidgetDialog";
import type { DashboardWidget } from "@/types/dashboard";

const { aiGenerateWidgetMock, aiRefineWidgetMock, addWidgetMock, replaceWidgetMock } = vi.hoisted(
  () => ({
    aiGenerateWidgetMock: vi.fn(),
    aiRefineWidgetMock: vi.fn(),
    addWidgetMock: vi.fn(),
    replaceWidgetMock: vi.fn(),
  }),
);

vi.mock("@/services/api", () => ({
  dashboardApi: {
    aiGenerateWidget: aiGenerateWidgetMock,
    aiRefineWidget: aiRefineWidgetMock,
  },
}));

vi.mock("@/stores/dashboard", () => ({
  useDashboardStore: () => ({
    activeDashboard: { id: "dash-1", name: "Main" },
    addWidget: addWidgetMock,
    replaceWidget: replaceWidgetMock,
  }),
}));

vi.mock("@/utils/audio", () => ({
  playSuccessSound: vi.fn(),
}));

function makeWidget(overrides: Partial<DashboardWidget> = {}): DashboardWidget {
  return {
    id: "w-1",
    workflow_id: "wf-1",
    title: "Revenue",
    description: null,
    chart_type: "bar",
    layout: { x: 0, y: 0, w: 6, h: 4 },
    cache_ttl_seconds: 300,
    position: 0,
    link_dashboard_id: null,
    link_record_field: null,
    link_label_field: null,
    link_accessible: true,
    updated_at: "2026-12-06T00:00:00Z",
    ...overrides,
  };
}

function makeAxios422(detail: string): Error {
  return Object.assign(new Error("Request failed with status code 422"), {
    isAxiosError: true,
    response: {
      status: 422,
      data: { detail },
    },
  });
}

describe("useAiWidgetDialog", () => {
  beforeEach(() => {
    aiGenerateWidgetMock.mockReset();
    aiRefineWidgetMock.mockReset();
    addWidgetMock.mockReset();
    replaceWidgetMock.mockReset();
  });

  it("clears generateBusy and shows detail when aiGenerateWidget fails", async () => {
    aiGenerateWidgetMock.mockRejectedValueOnce(makeAxios422("Try again or pick another model"));
    const dialog = useAiWidgetDialog(vi.fn());

    dialog.openGenerate();
    await dialog.handleGenerate({
      prompt: "Show errors",
      credentialId: "cred-1",
      model: "gpt-4o",
    });

    expect(dialog.showGenerate.value).toBe(true);
    expect(dialog.generateBusy.value).toBe(false);
    expect(dialog.generateError.value).toBe("Try again or pick another model");
  });

  it("clears refineBusy and shows detail when aiRefineWidget fails", async () => {
    aiRefineWidgetMock.mockRejectedValueOnce(makeAxios422("Try again or pick another model"));
    const dialog = useAiWidgetDialog(vi.fn());

    dialog.openRefine(makeWidget());
    await dialog.handleRefine({
      prompt: "Make it a line chart",
      credentialId: "cred-1",
      model: "gpt-4o",
    });

    expect(dialog.refineWidget.value).not.toBeNull();
    expect(dialog.refineBusy.value).toBe(false);
    expect(dialog.refineError.value).toBe("Try again or pick another model");
  });

  it("resets busy immediately on close-and-reopen and ignores stale failure", async () => {
    let rejectFirst!: (reason?: unknown) => void;
    aiGenerateWidgetMock.mockImplementationOnce(
      () =>
        new Promise((_resolve, reject) => {
          rejectFirst = reject;
        }),
    );

    const dialog = useAiWidgetDialog(vi.fn());
    dialog.openGenerate();
    const firstPromise = dialog.handleGenerate({
      prompt: "First attempt",
      credentialId: "cred-1",
      model: "gpt-4o",
    });
    expect(dialog.generateBusy.value).toBe(true);

    dialog.closeGenerate();
    dialog.openGenerate();
    expect(dialog.showGenerate.value).toBe(true);
    expect(dialog.generateBusy.value).toBe(false);
    expect(dialog.generateError.value).toBeNull();

    rejectFirst(makeAxios422("Old failure"));
    await firstPromise;

    expect(dialog.generateBusy.value).toBe(false);
    expect(dialog.generateError.value).toBeNull();
  });
});
