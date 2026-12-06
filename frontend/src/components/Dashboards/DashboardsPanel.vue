<script setup lang="ts">
import { onMounted, ref } from "vue";
import axios from "axios";
import { useRouter } from "vue-router";
import { Loader2, Plus, Sparkles } from "lucide-vue-next";

import AddWidgetDialog from "@/components/Dashboards/AddWidgetDialog.vue";
import AiWidgetDialog from "@/components/Dashboards/AiWidgetDialog.vue";
import { withBusy } from "@/components/Dashboards/aiWidgetBusy";
import DashboardCreateDialog from "@/components/Dashboards/DashboardCreateDialog.vue";
import DashboardGrid from "@/components/Dashboards/DashboardGrid.vue";
import DashboardHeader from "@/components/Dashboards/DashboardHeader.vue";
import DashboardRecordBar from "@/components/Dashboards/DashboardRecordBar.vue";
import DashboardSettingsDialog from "@/components/Dashboards/DashboardSettingsDialog.vue";
import WidgetSettingsDialog from "@/components/Dashboards/WidgetSettingsDialog.vue";
import type { DashboardPage } from "@/components/Dashboards/dashboardRoute";
import { useDashboardRefresh } from "@/components/Dashboards/useDashboardRefresh";
import { useDashboardRoute } from "@/components/Dashboards/useDashboardRoute";
import { useWidgetRevert } from "@/components/Dashboards/useWidgetRevert";
import Button from "@/components/ui/Button.vue";
import { tidyLayouts } from "@/lib/dashboardTidy";
import { dashboardApi } from "@/services/api";
import { useDashboardStore } from "@/stores/dashboard";
import type {
  DashboardWidget,
  WidgetCreateRequest,
  WidgetLayout,
} from "@/types/dashboard";
import { playSuccessSound } from "@/utils/audio";

const router = useRouter();
const dashboardStore = useDashboardStore();
const { page, loadError, loadDashboards, openDashboard, openRecord, clearRecord } =
  useDashboardRoute();
const { revertibleIds, revertingId, offerFromRefine, revert: revertWidget } = useWidgetRevert();

const editMode = ref(false);
const showAdd = ref(false);
const showAi = ref(false);
const aiBusy = ref(false);
const showCreate = ref(false);
const showSettings = ref(false);
const refineWidget = ref<DashboardWidget | null>(null);
const settingsWidget = ref<DashboardWidget | null>(null);
const { reloadKey, forceRefresh, refreshWidgets } = useDashboardRefresh();
const cloningWidgetId = ref<string | null>(null);
const cloneError = ref<string | null>(null);

async function openDashboardWithUrl(dashboardId: string): Promise<void> {
  editMode.value = false;
  await openDashboard(dashboardId);
}

async function onOpenRecord(dashboardId: string, nextPage: DashboardPage): Promise<void> {
  editMode.value = false;
  await openRecord(dashboardId, nextPage);
}

function openEditor(workflowId: string): void {
  void router.push({ name: "editor", params: { id: workflowId } });
}

async function handleCreate(body: WidgetCreateRequest): Promise<void> {
  showAdd.value = false;
  const dashboard = dashboardStore.activeDashboard;
  if (!dashboard) return;
  const widget = await dashboardApi.createWidget(dashboard.id, body);
  dashboardStore.addWidget(widget);
  // A file-run widget runs an existing workflow; there is no new graph to build.
  if (widget.chart_type !== "fileRun") openEditor(widget.workflow_id);
}

async function handleGenerate(payload: {
  prompt: string;
  credentialId: string;
  model: string;
}): Promise<void> {
  const dashboard = dashboardStore.activeDashboard;
  if (!dashboard) return;
  await withBusy(aiBusy, async () => {
    const widget = await dashboardApi.aiGenerateWidget(
      dashboard.id,
      payload.prompt,
      payload.credentialId,
      payload.model,
    );
    dashboardStore.addWidget(widget);
    showAi.value = false;
    playSuccessSound();
  });
}

async function handleDelete(widgetId: string): Promise<void> {
  await dashboardApi.deleteWidget(widgetId);
  dashboardStore.removeWidget(widgetId);
}

async function handleClone(widgetId: string): Promise<void> {
  if (cloningWidgetId.value) return;
  cloningWidgetId.value = widgetId;
  cloneError.value = null;
  try {
    await dashboardApi.cloneWidget(widgetId);
    await dashboardStore.reloadActiveDashboard();
    playSuccessSound();
  } catch (error: unknown) {
    if (axios.isAxiosError(error) && typeof error.response?.data?.detail === "string") {
      cloneError.value = error.response.data.detail;
    } else {
      cloneError.value = error instanceof Error ? error.message : "Failed to clone widget";
    }
  } finally {
    cloningWidgetId.value = null;
  }
}

async function handleRefine(payload: {
  prompt: string;
  credentialId: string;
  model: string;
}): Promise<void> {
  const target = refineWidget.value;
  if (!target) return;
  await withBusy(aiBusy, async () => {
    const updated = await dashboardApi.aiRefineWidget(
      target.id,
      payload.prompt,
      payload.credentialId,
      payload.model,
    );
    dashboardStore.replaceWidget(updated);
    offerFromRefine(updated);
    refineWidget.value = null;
    playSuccessSound();
  });
}

function handleSettingsSaved(widget: DashboardWidget): void {
  dashboardStore.replaceWidget(widget);
  settingsWidget.value = null;
}

async function handleTitleChange(payload: { id: string; title: string }): Promise<void> {
  dashboardStore.replaceWidget(
    await dashboardApi.updateWidget(payload.id, { title: payload.title }),
  );
}

async function handleLayoutChange(updates: { id: string; layout: WidgetLayout }[]): Promise<void> {
  dashboardStore.applyLayouts(Object.fromEntries(updates.map((u) => [u.id, u.layout])));
  await Promise.all(updates.map((u) => dashboardApi.updateWidget(u.id, { layout: u.layout })));
}

async function tidyUp(): Promise<void> {
  if (dashboardStore.widgets.length === 0) return;
  const updates = tidyLayouts(dashboardStore.widgets);
  // Replacing the layouts triggers DashboardGrid's deep watch, which repositions
  // the items reactively (no remount, so widgets keep their already-loaded data).
  dashboardStore.applyLayouts(Object.fromEntries(updates.map((u) => [u.id, u.layout])));
  await Promise.all(updates.map((u) => dashboardApi.updateWidget(u.id, { layout: u.layout })));
}

async function onDashboardDeleted(): Promise<void> {
  const next = dashboardStore.defaultDashboardId(null);
  if (next) await openDashboardWithUrl(next);
}

onMounted(() => {
  void loadDashboards();
});
</script>

<template>
  <div class="flex h-full flex-col">
    <DashboardHeader
      :edit-mode="editMode"
      :has-widgets="dashboardStore.widgets.length > 0"
      @select="openDashboardWithUrl"
      @create="showCreate = true"
      @settings="showSettings = true"
      @refresh="refreshWidgets"
      @tidy="tidyUp"
      @toggle-edit="editMode = !editMode"
      @ai="showAi = true"
      @add="showAdd = true"
    />

    <div class="flex-1 overflow-auto p-4">
      <div
        v-if="cloneError"
        class="mb-3 rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive"
        role="alert"
      >
        {{ cloneError }}
      </div>
      <DashboardRecordBar
        v-if="page && dashboardStore.activeDashboard"
        :dashboard-name="dashboardStore.activeDashboard.name"
        :label="page.label"
        @clear="clearRecord"
      />
      <div
        v-if="loadError"
        class="flex h-full items-center justify-center text-sm text-destructive"
        role="alert"
      >
        {{ loadError }}
      </div>
      <div
        v-else-if="!dashboardStore.activeDashboard || dashboardStore.dashboardLoading"
        class="flex h-full items-center justify-center text-muted-foreground"
      >
        <Loader2 class="h-6 w-6 animate-spin" />
      </div>
      <div
        v-else-if="dashboardStore.widgets.length === 0"
        class="flex h-full flex-col items-center justify-center gap-3 text-center text-muted-foreground"
      >
        <p>No widgets yet.</p>
        <div
          v-if="dashboardStore.canWrite"
          class="flex gap-2"
        >
          <Button
            size="sm"
            @click="showAdd = true"
          >
            <Plus class="mr-1 h-4 w-4" /> Add widget
          </Button>
          <Button
            variant="ghost"
            size="sm"
            @click="showAi = true"
          >
            <Sparkles class="mr-1 h-4 w-4" /> Generate with AI
          </Button>
        </div>
      </div>
      <DashboardGrid
        v-else
        :key="`${dashboardStore.activeDashboard.id}-${reloadKey}-${page?.record ?? ''}`"
        :widgets="dashboardStore.widgets"
        :edit-mode="editMode"
        :cloning-widget-id="cloningWidgetId"
        :can-write="dashboardStore.canWrite"
        :record="page?.record ?? null"
        :force-refresh="forceRefresh"
        :revertible-ids="revertibleIds"
        :reverting-id="revertingId"
        @open-record="onOpenRecord"
        @edit="openEditor"
        @delete="handleDelete"
        @clone="handleClone"
        @refine="refineWidget = $event"
        @revert="revertWidget"
        @settings="settingsWidget = $event"
        @title-change="handleTitleChange"
        @layout-change="handleLayoutChange"
      />
    </div>

    <AddWidgetDialog
      v-if="showAdd"
      @close="showAdd = false"
      @create="handleCreate"
    />
    <AiWidgetDialog
      v-if="showAi"
      :busy="aiBusy"
      @close="showAi = false"
      @generate="handleGenerate"
    />
    <AiWidgetDialog
      v-if="refineWidget"
      :busy="aiBusy"
      heading="Fine-tune widget with AI"
      placeholder="e.g. Make it a horizontal bar chart and only show the top 5"
      submit-label="Apply"
      @close="refineWidget = null"
      @generate="handleRefine"
    />
    <WidgetSettingsDialog
      v-if="settingsWidget"
      :widget="settingsWidget"
      :dashboards="dashboardStore.dashboards"
      @close="settingsWidget = null"
      @saved="handleSettingsSaved"
    />
    <DashboardCreateDialog
      :open="showCreate"
      @close="showCreate = false"
      @created="openDashboardWithUrl"
    />
    <DashboardSettingsDialog
      :open="showSettings"
      @close="showSettings = false"
      @deleted="onDashboardDeleted"
    />
  </div>
</template>
