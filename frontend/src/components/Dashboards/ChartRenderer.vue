<script setup lang="ts">
import { computed } from "vue";

import type { ChartPayload, RunWidgetAction, WidgetActor } from "@/types/dashboard";
import ChartView from "@/components/Dashboards/ChartView.vue";
import type { TableRecord, TableRowLink } from "@/components/Dashboards/chartTable";
import { useAuthStore } from "@/stores/auth";
import { useThemeStore } from "@/stores/theme";

defineProps<{
  payload: ChartPayload | Record<string, unknown> | null;
  markdownTaskSaving?: boolean;
  rowLink?: TableRowLink | null;
  runHtmlAction?: RunWidgetAction;
}>();

const emit = defineEmits<{
  (e: "markdown-task-toggle", lineIndex: number): void;
  (e: "markdown-task-update", payload: { lineIndex: number; text: string }): void;
  (e: "row-open", record: TableRecord): void;
}>();

const themeStore = useThemeStore();
const authStore = useAuthStore();
const actor = computed((): WidgetActor | null =>
  authStore.user ? { userEmail: authStore.user.email, userName: authStore.user.name } : null,
);
</script>

<template>
  <ChartView
    :payload="payload"
    :markdown-task-saving="markdownTaskSaving"
    :dark="themeStore.isDark"
    :row-link="rowLink"
    :run-html-action="runHtmlAction"
    :actor="actor"
    @markdown-task-toggle="(lineIndex) => emit('markdown-task-toggle', lineIndex)"
    @markdown-task-update="(payload) => emit('markdown-task-update', payload)"
    @row-open="(record) => emit('row-open', record)"
  />
</template>
