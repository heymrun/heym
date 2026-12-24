<script setup lang="ts">
import { onMounted, onUnmounted } from "vue";
import { X } from "lucide-vue-next";

import type { DashboardSummary, DashboardWidget } from "@/types/dashboard";
import HitlFilterFields from "@/components/Dashboards/HitlFilterFields.vue";
import {
  CACHE_TTL_MAX_SECONDS,
  useWidgetSettingsForm,
} from "@/components/Dashboards/useWidgetSettingsForm";
import Button from "@/components/ui/Button.vue";
import Input from "@/components/ui/Input.vue";
import Select from "@/components/ui/Select.vue";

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

const {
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
} = useWidgetSettingsForm({
  widget: props.widget,
  dashboards: props.dashboards,
  onSaved: (saved) => emit("saved", saved),
});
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
              v-model="cacheTtlSeconds"
              type="number"
              min="0"
              :max="CACHE_TTL_MAX_SECONDS"
              step="1"
              aria-label="Cache duration (seconds)"
              :error="Boolean(cacheTtlError)"
            />
            <p
              v-if="cacheTtlError"
              role="alert"
              class="text-xs text-destructive"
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
            :source-count="widget.hitl_sources?.length"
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
