<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import { X } from "lucide-vue-next";

import type {
  DashboardSummary,
  DashboardWidget,
  HitlFilter,
  WidgetUpdateRequest,
} from "@/types/dashboard";
import HitlFilterFields from "@/components/Dashboards/HitlFilterFields.vue";
import { displayCacheTtl, parseCacheTtl } from "@/components/Dashboards/cacheTtl";
import { sameFilter } from "@/components/Dashboards/hitlFilter";
import Button from "@/components/ui/Button.vue";
import Input from "@/components/ui/Input.vue";
import Select from "@/components/ui/Select.vue";
import { responseDetail } from "@/lib/responseDetail";
import { dashboardApi } from "@/services/api";

const props = defineProps<{
  widget: DashboardWidget;
  /** Dashboards a table widget's rows can link to. */
  dashboards: DashboardSummary[];
}>();

const emit = defineEmits<{
  (e: "close"): void;
  (e: "saved", widget: DashboardWidget): void;
}>();

function onKeydown(event: KeyboardEvent): void {
  if (event.key === "Escape") {
    event.stopPropagation();
    emit("close");
  }
}

// Capture phase so Escape reaches us before any ancestor keydown handler can
// stopPropagation (several exist in the dashboard view) and swallow the event.
onMounted(() => window.addEventListener("keydown", onKeydown, true));
onUnmounted(() => window.removeEventListener("keydown", onKeydown, true));

const title = ref(props.widget.title);
const description = ref(props.widget.description ?? "");
const cacheTtlSeconds = ref<number | string>(displayCacheTtl(props.widget.cache_ttl_seconds));
const cacheTtlError = computed<string | null>(() => parseCacheTtl(cacheTtlSeconds.value).error);

const isTable = computed<boolean>(() => props.widget.chart_type === "table");
const isHitl = computed<boolean>(() => props.widget.chart_type === "hitl");
const hitlFilter = ref<HitlFilter | null>(props.widget.hitl_filter ?? null);
const saving = ref(false);
const saveError = ref<string | null>(null);
const linkDashboardId = ref<string | undefined>(props.widget.link_dashboard_id ?? undefined);
const linkRecordField = ref(props.widget.link_record_field ?? "");
const linkLabelField = ref(props.widget.link_label_field ?? "");
const linkOptions = computed(() => {
  const options = props.dashboards.map((dashboard) => ({ value: dashboard.id, label: dashboard.name }));
  const current = props.widget.link_dashboard_id;
  // Keep a link to a dashboard the editor can no longer open visible, so it can be removed.
  if (current && !options.some((option) => option.value === current)) {
    options.push({ value: current, label: "A dashboard you cannot open" });
  }
  return options;
});
const canSave = computed<boolean>(
  () =>
    cacheTtlError.value === null &&
    (!isTable.value || !linkDashboardId.value || Boolean(linkRecordField.value.trim())),
);

function linkUpdate(): WidgetUpdateRequest {
  if (!isTable.value) return {};
  if (!linkDashboardId.value) {
    return props.widget.link_dashboard_id ? { link_dashboard_id: null } : {};
  }
  return {
    link_dashboard_id: linkDashboardId.value,
    link_record_field: linkRecordField.value.trim(),
    link_label_field: linkLabelField.value.trim() || null,
  };
}

// Sent only when it changed, so an editor who cannot see the chosen workflow can save the rest.
function hitlUpdate(): WidgetUpdateRequest {
  if (!isHitl.value || sameFilter(hitlFilter.value, props.widget.hitl_filter ?? null)) return {};
  return { hitl_filter: hitlFilter.value };
}

async function save(): Promise<void> {
  if (!canSave.value || saving.value) return;
  saving.value = true;
  saveError.value = null;
  try {
    const saved = await dashboardApi.updateWidget(props.widget.id, {
      title: title.value.trim() || "Untitled",
      description: description.value.trim() ? description.value.trim() : null,
      cache_ttl_seconds: parseCacheTtl(cacheTtlSeconds.value).value ?? 0,
      ...linkUpdate(),
      ...hitlUpdate(),
    });
    emit("saved", saved);
  } catch (error: unknown) {
    saveError.value = responseDetail(error) ?? "The widget settings could not be saved.";
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <Teleport to="body">
    <div
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40"
      @click.self="emit('close')"
    >
      <div class="w-full max-w-md rounded-lg border bg-card p-5 shadow-lg">
        <div class="mb-4 flex items-center justify-between">
          <h2 class="text-base font-semibold">
            Widget settings
          </h2>
          <button
            class="rounded p-1 text-muted-foreground hover:bg-accent"
            @click="emit('close')"
          >
            <X class="h-4 w-4" />
          </button>
        </div>

        <div class="space-y-3">
          <div class="space-y-1">
            <label class="text-sm font-medium">Title</label>
            <Input
              v-model="title"
              maxlength="255"
            />
          </div>
          <div class="space-y-1">
            <label class="text-sm font-medium">Description</label>
            <textarea
              v-model="description"
              rows="2"
              class="w-full rounded-md border bg-background px-3 py-2 text-sm outline-none focus:ring-1 focus:ring-ring"
              placeholder="Shown on the canvas; not displayed on the dashboard grid."
            />
          </div>
          <div class="space-y-1">
            <label class="text-sm font-medium">Cache duration (seconds)</label>
            <Input
              v-model.number="cacheTtlSeconds"
              type="number"
              min="0"
              max="2147483647"
              step="1"
            />
            <p
              v-if="cacheTtlError"
              class="text-xs text-destructive"
              data-testid="cache-ttl-error"
            >
              {{ cacheTtlError }}
            </p>
            <p class="text-xs text-muted-foreground">
              How long a computed result is reused before the workflow runs again. Use the widget's
              Refresh button to bypass the cache.
            </p>
          </div>
          <div
            v-if="isTable"
            class="space-y-2 border-t pt-3"
            data-testid="widget-row-link"
          >
            <label class="text-sm font-medium">Row link</label>
            <Select
              v-model="linkDashboardId"
              :options="linkOptions"
              placeholder="No link"
              clearable
              clear-aria-label="Remove row link"
            />
            <template v-if="linkDashboardId">
              <Input
                v-model="linkRecordField"
                aria-label="Record column"
                placeholder="Column that holds the record, e.g. id"
              />
              <Input
                v-model="linkLabelField"
                aria-label="Label column"
                placeholder="Column that names it (optional)"
              />
            </template>
            <p class="text-xs text-muted-foreground">
              Clicking a row opens that dashboard for the row's record. Its widgets read the record
              as $page.record.
            </p>
          </div>
          <HitlFilterFields
            v-if="isHitl"
            v-model="hitlFilter"
            class="border-t pt-3"
          />
        </div>

        <p
          v-if="saveError"
          role="alert"
          class="mt-3 text-xs text-destructive"
        >
          {{ saveError }}
        </p>

        <div class="mt-5 flex justify-end gap-2">
          <Button
            variant="ghost"
            @click="emit('close')"
          >
            Cancel
          </Button>
          <Button
            :disabled="!canSave || saving"
            @click="save"
          >
            Save
          </Button>
        </div>
      </div>
    </div>
  </Teleport>
</template>
