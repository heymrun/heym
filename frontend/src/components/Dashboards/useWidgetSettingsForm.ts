import { computed, ref, watch, type ComputedRef, type Ref } from "vue";

import type {
  DashboardSummary,
  DashboardWidget,
  HitlFilter,
  WidgetUpdateRequest,
} from "@/types/dashboard";
import { sameFilter } from "@/components/Dashboards/hitlFilter";
import { validateWholeNumber } from "@/components/Panels/propertiesPanel/wholeNumberSetting";
import { responseDetail } from "@/lib/responseDetail";
import { dashboardApi } from "@/services/api";

export const CACHE_TTL_MAX_SECONDS = 2_147_483_647;

export interface UseWidgetSettingsFormOptions {
  widget: DashboardWidget;
  dashboards: DashboardSummary[];
  onSaved: (widget: DashboardWidget) => void;
}

export interface UseWidgetSettingsFormResult {
  title: Ref<string>;
  description: Ref<string>;
  cacheTtlSeconds: Ref<string>;
  cacheTtlError: ComputedRef<string | null>;
  isTable: ComputedRef<boolean>;
  isHitl: ComputedRef<boolean>;
  hitlFilter: Ref<HitlFilter | null>;
  saving: Ref<boolean>;
  saveError: Ref<string | null>;
  linkDashboardId: Ref<string | undefined>;
  linkRecordField: Ref<string>;
  linkLabelField: Ref<string>;
  linkOptions: ComputedRef<{ value: string; label: string }[]>;
  canSave: ComputedRef<boolean>;
  save: () => Promise<void>;
}

/**
 * Form state, whole-number cache TTL validation, and save handler for WidgetSettingsDialog.
 */
export function useWidgetSettingsForm(
  options: UseWidgetSettingsFormOptions,
): UseWidgetSettingsFormResult {
  const title = ref(options.widget.title);
  const description = ref(options.widget.description ?? "");
  // Negative stored TTLs already behave like 0 (no caching); display 0 so saving remains valid.
  const cacheTtlSeconds = ref<string>(String(Math.max(0, options.widget.cache_ttl_seconds)));
  const cacheTtlValidation = computed(() =>
    validateWholeNumber<number>(cacheTtlSeconds.value, {
      min: 0,
      max: CACHE_TTL_MAX_SECONDS,
      allowEmpty: true,
      emptyValue: 0,
      fieldName: "Cache duration",
    }),
  );
  const cacheTtlError = computed<string | null>(() => cacheTtlValidation.value.error);

  const isTable = computed<boolean>(() => options.widget.chart_type === "table");
  const isHitl = computed<boolean>(() => options.widget.chart_type === "hitl");
  const hitlFilter = ref<HitlFilter | null>(options.widget.hitl_filter ?? null);
  // Of several sources the form shows the first; a pick replaces them all, that one included.
  let replacesSources = false;
  if ((options.widget.hitl_sources?.length ?? 0) > 1) {
    watch(hitlFilter, () => {
      replacesSources = true;
    });
  }
  const saving = ref(false);
  const saveError = ref<string | null>(null);
  const linkDashboardId = ref<string | undefined>(options.widget.link_dashboard_id ?? undefined);
  const linkRecordField = ref(options.widget.link_record_field ?? "");
  const linkLabelField = ref(options.widget.link_label_field ?? "");
  const linkOptions = computed(() => {
    const opts = options.dashboards.map((dashboard) => ({
      value: dashboard.id,
      label: dashboard.name,
    }));
    const current = options.widget.link_dashboard_id;
    // Keep a link to a dashboard the editor can no longer open visible, so it can be removed.
    if (current && !opts.some((option) => option.value === current)) {
      opts.push({ value: current, label: "A dashboard you cannot open" });
    }
    return opts;
  });
  const canSave = computed<boolean>(
    () =>
      cacheTtlValidation.value.isValid &&
      (!isTable.value || !linkDashboardId.value || Boolean(linkRecordField.value.trim())),
  );

  function linkUpdate(): WidgetUpdateRequest {
    if (!isTable.value) return {};
    if (!linkDashboardId.value) {
      return options.widget.link_dashboard_id ? { link_dashboard_id: null } : {};
    }
    return {
      link_dashboard_id: linkDashboardId.value,
      link_record_field: linkRecordField.value.trim(),
      link_label_field: linkLabelField.value.trim() || null,
    };
  }

  // Sent only when it changed, so saving other fields from a stale tab keeps a teammate's edit.
  function descriptionUpdate(): WidgetUpdateRequest {
    const next = description.value.trim() || null;
    const previous = options.widget.description?.trim() || null;
    if (next === previous) return {};
    return { description: next };
  }

  // Sent only when it changed, so an editor who cannot see the chosen workflow can save the rest.
  function hitlUpdate(): WidgetUpdateRequest {
    const isSame = sameFilter(hitlFilter.value, options.widget.hitl_filter ?? null);
    if (!isHitl.value || (isSame && !replacesSources)) return {};
    return { hitl_filter: hitlFilter.value };
  }

  async function save(): Promise<void> {
    if (!canSave.value || !cacheTtlValidation.value.isValid || saving.value) return;
    saving.value = true;
    saveError.value = null;
    try {
      const saved = await dashboardApi.updateWidget(options.widget.id, {
        title: title.value.trim() || "Untitled",
        ...descriptionUpdate(),
        cache_ttl_seconds: cacheTtlValidation.value.value,
        ...linkUpdate(),
        ...hitlUpdate(),
      });
      options.onSaved(saved);
    } catch (error: unknown) {
      saveError.value = responseDetail(error) ?? "The widget settings could not be saved.";
    } finally {
      saving.value = false;
    }
  }

  return {
    title,
    description,
    cacheTtlSeconds,
    cacheTtlError,
    isTable,
    isHitl,
    hitlFilter,
    saving,
    saveError,
    linkDashboardId,
    linkRecordField,
    linkLabelField,
    linkOptions,
    canSave,
    save,
  };
}
