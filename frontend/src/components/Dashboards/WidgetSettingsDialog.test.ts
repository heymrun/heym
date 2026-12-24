import { nextTick } from "vue";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { DashboardWidget } from "@/types/dashboard";
import { useWidgetSettingsForm } from "@/components/Dashboards/useWidgetSettingsForm";

const { updateWidgetMock } = vi.hoisted(() => ({
  updateWidgetMock: vi.fn(),
}));

vi.mock("@/services/api", () => ({
  dashboardApi: {
    updateWidget: updateWidgetMock,
  },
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

describe("WidgetSettingsDialog cache_ttl_seconds validation", () => {
  beforeEach(() => {
    updateWidgetMock.mockReset();
    updateWidgetMock.mockImplementation(async (_id, payload) =>
      makeWidget({ ...payload }),
    );
  });

  it("shows an inline error and does not send a request for -60", async () => {
    const onSaved = vi.fn();
    const form = useWidgetSettingsForm({
      widget: makeWidget(),
      dashboards: [],
      onSaved,
    });

    form.cacheTtlSeconds.value = "-60";

    expect(form.cacheTtlError.value).toContain("Cache duration");
    expect(form.canSave.value).toBe(false);

    await form.save();

    expect(updateWidgetMock).not.toHaveBeenCalled();
    expect(onSaved).not.toHaveBeenCalled();
  });

  it("shows an inline error and does not send a request for 1.9", async () => {
    const onSaved = vi.fn();
    const form = useWidgetSettingsForm({
      widget: makeWidget(),
      dashboards: [],
      onSaved,
    });

    form.cacheTtlSeconds.value = "1.9";

    expect(form.cacheTtlError.value).toContain("Cache duration");
    expect(form.canSave.value).toBe(false);

    await form.save();

    expect(updateWidgetMock).not.toHaveBeenCalled();
    expect(onSaved).not.toHaveBeenCalled();
  });

  it("saves 0 when cache duration is 0", async () => {
    const onSaved = vi.fn();
    const form = useWidgetSettingsForm({
      widget: makeWidget(),
      dashboards: [],
      onSaved,
    });

    form.cacheTtlSeconds.value = "0";

    expect(form.cacheTtlError.value).toBeNull();
    expect(form.canSave.value).toBe(true);

    await form.save();

    expect(updateWidgetMock).toHaveBeenCalledWith("w-1", {
      title: "Revenue",
      cache_ttl_seconds: 0,
    });
    expect(onSaved).toHaveBeenCalledTimes(1);
  });

  it("saves 0 when cache duration is empty", async () => {
    const onSaved = vi.fn();
    const form = useWidgetSettingsForm({
      widget: makeWidget(),
      dashboards: [],
      onSaved,
    });

    form.cacheTtlSeconds.value = "";

    expect(form.cacheTtlError.value).toBeNull();
    expect(form.canSave.value).toBe(true);

    await form.save();

    expect(updateWidgetMock).toHaveBeenCalledWith("w-1", {
      title: "Revenue",
      cache_ttl_seconds: 0,
    });
    expect(onSaved).toHaveBeenCalledTimes(1);
  });

  it("displays stored negative cache_ttl_seconds as 0 so renaming still saves", async () => {
    const onSaved = vi.fn();
    const form = useWidgetSettingsForm({
      widget: makeWidget({ cache_ttl_seconds: -60 }),
      dashboards: [],
      onSaved,
    });

    expect(form.cacheTtlSeconds.value).toBe("0");
    expect(form.cacheTtlError.value).toBeNull();
    expect(form.canSave.value).toBe(true);

    form.title.value = "Renamed widget";
    await form.save();

    expect(updateWidgetMock).toHaveBeenCalledWith("w-1", {
      title: "Renamed widget",
      cache_ttl_seconds: 0,
    });
    expect(onSaved).toHaveBeenCalledTimes(1);
  });

  it("omits description when renaming a widget without editing its description", async () => {
    const onSaved = vi.fn();
    const form = useWidgetSettingsForm({
      widget: makeWidget({ description: "Tracks daily gross revenue" }),
      dashboards: [],
      onSaved,
    });

    form.title.value = "Daily revenue";
    await form.save();

    expect(updateWidgetMock).toHaveBeenCalledWith("w-1", {
      title: "Daily revenue",
      cache_ttl_seconds: 300,
    });
    expect(onSaved).toHaveBeenCalledTimes(1);
  });

  it("omits description when stored description has surrounding whitespace and is untouched", async () => {
    const onSaved = vi.fn();
    const form = useWidgetSettingsForm({
      widget: makeWidget({ description: "  Tracks daily gross revenue  " }),
      dashboards: [],
      onSaved,
    });

    form.title.value = "Daily revenue";
    await form.save();

    expect(updateWidgetMock).toHaveBeenCalledWith("w-1", {
      title: "Daily revenue",
      cache_ttl_seconds: 300,
    });
    expect(onSaved).toHaveBeenCalledTimes(1);
  });

  it("sends description: null when clearing an existing description", async () => {
    const onSaved = vi.fn();
    const form = useWidgetSettingsForm({
      widget: makeWidget({ description: "Tracks daily gross revenue" }),
      dashboards: [],
      onSaved,
    });

    form.description.value = "   ";
    await form.save();

    expect(updateWidgetMock).toHaveBeenCalledWith("w-1", {
      title: "Revenue",
      description: null,
      cache_ttl_seconds: 300,
    });
    expect(onSaved).toHaveBeenCalledTimes(1);
  });

  it("sends trimmed description when the description changes", async () => {
    const onSaved = vi.fn();
    const form = useWidgetSettingsForm({
      widget: makeWidget({ description: "Old description" }),
      dashboards: [],
      onSaved,
    });

    form.description.value = "  New description  ";
    await form.save();

    expect(updateWidgetMock).toHaveBeenCalledWith("w-1", {
      title: "Revenue",
      description: "New description",
      cache_ttl_seconds: 300,
    });
    expect(onSaved).toHaveBeenCalledTimes(1);
  });
});

describe("WidgetSettingsDialog with reviews from several sources", () => {
  const first = { workflow_id: "wf-1", node_id: "ask" };
  const second = { workflow_id: "wf-2", node_id: null };
  const widget = makeWidget({
    chart_type: "hitl",
    hitl_filter: first,
    hitl_sources: [first, second],
  });

  beforeEach(() => {
    updateWidgetMock.mockReset();
    updateWidgetMock.mockResolvedValue(widget);
  });

  it("keeps the sources when nobody touches them", async () => {
    const form = useWidgetSettingsForm({ widget, dashboards: [], onSaved: vi.fn() });

    form.title.value = "Waiting";
    await form.save();

    expect(updateWidgetMock).toHaveBeenCalledWith("w-1", { title: "Waiting", cache_ttl_seconds: 300 });
  });

  it("replaces them with a pick, also when it is the first one again", async () => {
    const form = useWidgetSettingsForm({ widget, dashboards: [], onSaved: vi.fn() });

    form.hitlFilter.value = null;
    await nextTick();
    form.hitlFilter.value = { ...first };
    await nextTick();
    await form.save();

    expect(updateWidgetMock).toHaveBeenCalledWith("w-1", expect.objectContaining({ hitl_filter: first }));
  });
});
