<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref, watch } from "vue";
import {
  AlertCircle,
  ChevronDown,
  ChevronRight,
  Edit,
  Eye,
  Loader2,
  Minus,
  Plus,
  RefreshCw,
  RotateCcw,
  Trash2,
} from "lucide-vue-next";
import axios from "axios";

import Button from "@/components/ui/Button.vue";
import Dialog from "@/components/ui/Dialog.vue";
import { workflowApi } from "@/services/api";
import { useWorkflowStore } from "@/stores/workflow";
import WorkflowEditCommentDetail from "@/components/Dialogs/WorkflowEditCommentDetail.vue";
import WorkflowEditHistoryList from "@/components/Dialogs/WorkflowEditHistoryList.vue";
import WorkflowVersionPreviewDialog from "@/components/Dialogs/WorkflowVersionPreviewDialog.vue";
import type {
  NodeChange,
  WorkflowEdit,
  WorkflowVersion,
  WorkflowVersionDiff,
} from "@/types/workflow";

interface Props {
  open: boolean;
  workflowId: string;
}

const props = defineProps<Props>();
const emit = defineEmits<{
  (e: "close"): void;
  (e: "reverted"): void;
}>();

const workflowStore = useWorkflowStore();
const edits = ref<WorkflowEdit[]>([]);
const totalEdits = ref(0);
const hasMore = ref(false);
const loading = ref(false);
const loadingMore = ref(false);
const selectedNumber = ref<number | null>(null);
const diff = ref<WorkflowVersionDiff | null>(null);
const loadingDiff = ref(false);
const expandedChanges = ref<Set<string>>(new Set());
const reverting = ref(false);
const clearing = ref(false);
const error = ref("");
const previewOpen = ref(false);
const loadingPreview = ref(false);
const previewVersion = ref<WorkflowVersion | null>(null);
const previewSelectedNode = ref<Record<string, unknown> | null>(null);

async function openPreview(versionId: string): Promise<void> {
  loadingPreview.value = true;
  error.value = "";
  try {
    previewVersion.value = await workflowApi.getVersion(props.workflowId, versionId);
    previewSelectedNode.value = null;
    previewOpen.value = true;
  } catch (err: unknown) {
    error.value = errorText(err, "Failed to load version");
  } finally {
    loadingPreview.value = false;
  }
}

function errorText(err: unknown, fallback: string): string {
  const detail: unknown = axios.isAxiosError(err) ? err.response?.data?.detail : null;
  return typeof detail === "string" ? detail : fallback;
}

function handleDialogEscape(event: KeyboardEvent): void {
  if (event.key !== "Escape" || !props.open) return;
  // Escape in a comment field leaves the field, not the dialog.
  if (event.target instanceof Element && event.target.closest("[data-edit-history-comment]")) return;
  event.stopImmediatePropagation();
  event.preventDefault();
  if (previewOpen.value && previewSelectedNode.value) {
    previewSelectedNode.value = null;
  } else if (previewOpen.value) {
    previewOpen.value = false;
    previewSelectedNode.value = null;
  } else {
    emit("close");
  }
}

watch(
  () => props.open,
  (open) => {
    if (open) {
      document.body.dataset.heymOverlayEscapeTrap = "true";
    } else {
      delete document.body.dataset.heymOverlayEscapeTrap;
      previewOpen.value = false;
      previewSelectedNode.value = null;
    }
  },
  { immediate: true },
);

onUnmounted(() => {
  delete document.body.dataset.heymOverlayEscapeTrap;
});

const selectedEdit = computed<WorkflowEdit | null>(
  () => edits.value.find((edit) => edit.version_number === selectedNumber.value) ?? null,
);
const hasDifferences = computed(
  () =>
    !!diff.value &&
    diff.value.node_changes.length + diff.value.edge_changes.length + diff.value.config_changes.length > 0,
);

watch(
  () => props.open,
  async (open) => {
    if (open) {
      await loadEdits();
    } else {
      edits.value = [];
      totalEdits.value = 0;
      hasMore.value = false;
      selectedNumber.value = null;
      diff.value = null;
      error.value = "";
      expandedChanges.value = new Set();
    }
  },
);

watch(selectedEdit, async (edit, previous) => {
  // A saved comment replaces the entry without choosing another version.
  if (edit?.version_number !== previous?.version_number) {
    await loadDiff(edit);
  }
});

async function loadEdits(): Promise<void> {
  loading.value = true;
  error.value = "";
  try {
    const history = await workflowApi.getEditHistory(props.workflowId);
    edits.value = history.items;
    totalEdits.value = history.total_edits;
    hasMore.value = history.has_more;
    selectedNumber.value = history.items[0]?.version_number ?? null;
  } catch (err: unknown) {
    error.value = errorText(err, "Failed to load versions");
  } finally {
    loading.value = false;
  }
}

async function loadMore(): Promise<void> {
  loadingMore.value = true;
  error.value = "";
  try {
    const history = await workflowApi.getEditHistory(props.workflowId, edits.value.length);
    // A save since the first page moves every row down by one.
    const known = new Set(edits.value.map((edit) => edit.version_number));
    edits.value = [
      ...edits.value,
      ...history.items.filter((edit) => !known.has(edit.version_number)),
    ];
    hasMore.value = history.has_more;
  } catch (err: unknown) {
    error.value = errorText(err, "Failed to load versions");
  } finally {
    loadingMore.value = false;
  }
}

async function saveComment(versionNumber: number, comment: string): Promise<boolean> {
  error.value = "";
  try {
    const saved = await workflowApi.saveEditComment(props.workflowId, versionNumber, comment);
    edits.value = edits.value.map((edit) =>
      edit.version_number === versionNumber ? saved : edit,
    );
    return true;
  } catch (err: unknown) {
    error.value = errorText(err, "Failed to save the comment");
    return false;
  }
}

async function loadDiff(edit: WorkflowEdit | null): Promise<void> {
  diff.value = null;
  loadingDiff.value = false;
  if (!edit?.version_id) return;
  loadingDiff.value = true;
  try {
    const loaded = await workflowApi.getVersionDiff(props.workflowId, edit.version_id);
    // Another version may have been chosen while this one loaded.
    if (selectedNumber.value === edit.version_number) diff.value = loaded;
  } catch (err: unknown) {
    error.value = errorText(err, "Failed to load diff");
  } finally {
    if (selectedNumber.value === edit.version_number) loadingDiff.value = false;
  }
}

function selectVersion(versionNumber: number): void {
  // A click into the comment field of the chosen version must not fold its changes.
  if (versionNumber === selectedNumber.value) return;
  selectedNumber.value = versionNumber;
  expandedChanges.value = new Set();
}

function toggleChange(changeId: string): void {
  const newSet = new Set(expandedChanges.value);
  if (newSet.has(changeId)) {
    newSet.delete(changeId);
  } else {
    newSet.add(changeId);
  }
  expandedChanges.value = newSet;
  if (newSet.has(changeId)) {
    nextTick(() => {
      const el = document.querySelector(`[data-change-id="${changeId}"]`);
      el?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
  }
}

function isChangeExpanded(changeId: string): boolean {
  return expandedChanges.value.has(changeId);
}

function hasNodeChanges(nodeChange: NodeChange): boolean {
  return filterChanges(nodeChange.changes).length > 0;
}

function getChangeColor(changeType: string): string {
  switch (changeType) {
    case "added":
      return "text-emerald-500 bg-emerald-500/10 border-emerald-500/20";
    case "removed":
      return "text-red-500 bg-red-500/10 border-red-500/20";
    case "modified":
      return "text-blue-500 bg-blue-500/10 border-blue-500/20";
    default:
      return "text-muted-foreground bg-muted border-border";
  }
}

function getChangeIcon(changeType: string): typeof Plus {
  switch (changeType) {
    case "added":
      return Plus;
    case "removed":
      return Minus;
    case "modified":
      return Edit;
    default:
      return AlertCircle;
  }
}

function getChangedTextSnippet(oldValue: unknown, newValue: unknown, maxLength: number = 200): { old: string; new: string } {
  const oldStr = typeof oldValue === 'object' ? JSON.stringify(oldValue) : String(oldValue);
  const newStr = typeof newValue === 'object' ? JSON.stringify(newValue) : String(newValue);

  if (oldStr === newStr) {
    return {
      old: oldStr.length > maxLength ? oldStr.substring(0, maxLength) + '...' : oldStr,
      new: newStr.length > maxLength ? newStr.substring(0, maxLength) + '...' : newStr,
    };
  }

  let diffStart = 0;

  while (diffStart < oldStr.length && diffStart < newStr.length && oldStr[diffStart] === newStr[diffStart]) {
    diffStart++;
  }

  let oldEnd = oldStr.length;
  let newEnd = newStr.length;
  while (oldEnd > diffStart && newEnd > diffStart && oldStr[oldEnd - 1] === newStr[newEnd - 1]) {
    oldEnd--;
    newEnd--;
  }

  const contextBefore = 30;
  const contextAfter = 30;

  const start = Math.max(0, diffStart - contextBefore);
  const oldSnippet = oldStr.substring(start, Math.min(oldEnd + contextAfter, oldStr.length));
  const newSnippet = newStr.substring(start, Math.min(newEnd + contextAfter, newStr.length));

  const oldDisplay = start > 0 ? '...' + oldSnippet : oldSnippet;
  const newDisplay = start > 0 ? '...' + newSnippet : newSnippet;

  const oldFinal = oldDisplay.length > maxLength ? oldDisplay.substring(0, maxLength) + '...' : oldDisplay;
  const newFinal = newDisplay.length > maxLength ? newDisplay.substring(0, maxLength) + '...' : newDisplay;

  return { old: oldFinal, new: newFinal };
}

function normalizeDiffValue(field: string, value: unknown): unknown {
  if (field === "webhook_body_mode" && value === "legacy") {
    return "defined";
  }

  return value;
}

function filterChanges(changes: Array<{ field: string; old_value: unknown; new_value: unknown }>): Array<{ field: string; old_value: unknown; new_value: unknown }> {
  return changes.filter(change => change.field !== 'data.status');
}

async function revertToVersion(): Promise<void> {
  const edit = selectedEdit.value;
  if (!edit?.version_id) return;
  if (!confirm(`Are you sure you want to revert to version ${edit.version_number}? This will replace the current workflow with this version.`)) {
    return;
  }

  reverting.value = true;
  error.value = "";
  try {
    await workflowApi.revertToVersion(props.workflowId, edit.version_id);
    await workflowStore.loadWorkflow(props.workflowId);
    emit("reverted");
    window.location.reload();
  } catch (err: unknown) {
    error.value = errorText(err, "Failed to revert workflow");
  } finally {
    reverting.value = false;
  }
}

async function clearVersionHistory(): Promise<void> {
  if (!confirm("Are you sure you want to clear all past versions and their comments? The number of edits stays. This action cannot be undone.")) {
    return;
  }

  clearing.value = true;
  error.value = "";
  try {
    await workflowApi.clearVersions(props.workflowId);
    await loadEdits();
  } catch (err: unknown) {
    error.value = errorText(err, "Failed to clear version history");
  } finally {
    clearing.value = false;
  }
}
</script>

<template>
  <Dialog
    :open="open"
    title="Edit History"
    size="4xl"
    :close-on-escape="false"
    @escape="handleDialogEscape"
    @close="emit('close')"
  >
    <template #header-actions>
      <Button
        variant="ghost"
        size="icon"
        :disabled="loading"
        @click="loadEdits"
      >
        <RefreshCw
          class="w-4 h-4"
          :class="{ 'animate-spin': loading }"
        />
      </Button>
      <Button
        v-if="edits.length > 1"
        variant="ghost"
        size="icon"
        class="text-destructive hover:text-destructive"
        aria-label="Clear history"
        title="Clear history"
        :loading="clearing"
        :disabled="clearing"
        @click="clearVersionHistory"
      >
        <Trash2 class="w-4 h-4" />
      </Button>
    </template>
    <div class="space-y-6">
      <div
        v-if="error"
        class="flex items-center gap-2 p-3 rounded-md bg-destructive/10 border border-destructive/20 text-destructive text-sm"
      >
        <AlertCircle class="w-4 h-4 shrink-0" />
        <span>{{ error }}</span>
      </div>

      <div
        v-if="loading"
        class="flex items-center justify-center py-12"
      >
        <Loader2 class="w-6 h-6 animate-spin text-muted-foreground" />
      </div>

      <div
        v-else-if="edits.length > 0"
        class="grid grid-cols-1 lg:grid-cols-2 gap-6"
      >
        <WorkflowEditHistoryList
          :edits="edits"
          :total-edits="totalEdits"
          :selected-version="selectedNumber"
          :last-saved-at="workflowStore.currentWorkflow?.updated_at ?? null"
          :can-comment="!workflowStore.isReadOnly"
          :has-more="hasMore"
          :loading-more="loadingMore"
          :save-comment="saveComment"
          @select="selectVersion"
          @load-more="loadMore"
        />

        <div class="min-w-0 space-y-4">
          <WorkflowEditCommentDetail :edit="selectedEdit" />

          <div class="flex items-center justify-between">
            <h3 class="text-sm font-semibold">
              Changes
            </h3>
            <div
              v-if="selectedEdit?.version_id"
              class="flex items-center gap-2"
            >
              <Button
                variant="outline"
                size="sm"
                class="gap-2"
                :loading="loadingPreview"
                :disabled="loadingPreview"
                @click="openPreview(selectedEdit.version_id)"
              >
                <Eye class="w-4 h-4" />
                Preview
              </Button>
              <Button
                variant="outline"
                size="sm"
                class="gap-2"
                :loading="reverting"
                :disabled="reverting"
                @click="revertToVersion"
              >
                <RotateCcw class="w-4 h-4" />
                Revert
              </Button>
            </div>
          </div>

          <div
            v-if="loadingDiff"
            class="flex items-center justify-center py-12"
          >
            <Loader2 class="w-5 h-5 animate-spin text-muted-foreground" />
          </div>

          <div
            v-else-if="!hasDifferences"
            class="text-center py-12 text-muted-foreground text-sm"
          >
            <p v-if="selectedEdit?.is_current">
              This is the current version
            </p>
            <p v-else-if="selectedEdit && !selectedEdit.version_id">
              The content of this version is no longer stored. Versions without a comment are deleted after 7 days.
            </p>
            <p v-else-if="diff">
              This version is the same as the current one
            </p>
            <p v-else>
              Select a version to view changes
            </p>
          </div>

          <div
            v-else-if="diff"
            class="space-y-3 max-h-[600px] overflow-y-auto pr-2"
          >
            <div
              v-if="diff.node_changes.length > 0"
              class="space-y-2"
            >
              <h4 class="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                Nodes ({{ diff.node_changes.length }})
              </h4>
              <div
                v-for="nodeChange in diff.node_changes"
                :key="`node-${nodeChange.node_id}`"
                :data-change-id="`node-${nodeChange.node_id}`"
                class="border rounded-lg overflow-hidden"
              >
                <button
                  class="w-full flex items-start gap-3 p-3 text-left transition-colors"
                  :class="hasNodeChanges(nodeChange) ? 'hover:bg-muted/30 cursor-pointer' : 'cursor-default'"
                  :disabled="!hasNodeChanges(nodeChange)"
                  @click="hasNodeChanges(nodeChange) && toggleChange(`node-${nodeChange.node_id}`)"
                >
                  <component
                    :is="isChangeExpanded(`node-${nodeChange.node_id}`) ? ChevronDown : ChevronRight"
                    v-if="hasNodeChanges(nodeChange)"
                    class="w-4 h-4 text-muted-foreground shrink-0"
                  />
                  <div
                    v-else
                    class="w-4 h-4 shrink-0"
                  />
                  <component
                    :is="getChangeIcon(nodeChange.change_type)"
                    class="w-4 h-4 shrink-0 mt-0.5"
                    :class="getChangeColor(nodeChange.change_type).split(' ')[0]"
                  />
                  <span class="min-w-0 flex-1 text-sm font-medium leading-snug break-words">
                    {{ nodeChange.new_node?.data?.label || nodeChange.old_node?.data?.label || nodeChange.node_id }}
                  </span>
                  <span
                    class="text-xs px-2 py-0.5 rounded-full font-medium shrink-0"
                    :class="getChangeColor(nodeChange.change_type)"
                  >
                    {{ nodeChange.change_type }}
                  </span>
                </button>

                <div
                  v-if="isChangeExpanded(`node-${nodeChange.node_id}`) && hasNodeChanges(nodeChange)"
                  class="border-t bg-muted/10 p-3 space-y-2"
                >
                  <div
                    v-if="filterChanges(nodeChange.changes).length > 0"
                    class="space-y-1"
                  >
                    <div class="text-xs font-medium text-muted-foreground mb-1">
                      Changed Fields:
                    </div>
                    <div
                      v-for="change in filterChanges(nodeChange.changes)"
                      :key="change.field"
                      class="text-xs bg-muted/30 p-2 rounded space-y-1"
                    >
                      <div class="font-bold text-foreground">
                        {{ change.field }}
                      </div>
                      <div class="flex items-start gap-2">
                        <div class="flex-1">
                          <div class="text-red-500/80 text-[10px] line-through font-bold break-words">
                            {{ getChangedTextSnippet(change.old_value, change.new_value, 200).old }}
                          </div>
                          <div class="text-emerald-500/80 text-[10px] font-bold break-words">
                            {{ getChangedTextSnippet(change.old_value, change.new_value, 200).new }}
                          </div>
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            </div>

            <div
              v-if="diff.edge_changes.length > 0"
              class="space-y-2"
            >
              <h4 class="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                Edges ({{ diff.edge_changes.length }})
              </h4>
              <div
                v-for="(edgeChange, index) in diff.edge_changes"
                :key="`edge-${index}`"
                class="border rounded-lg p-3"
              >
                <div class="flex items-center gap-3">
                  <component
                    :is="getChangeIcon(edgeChange.change_type)"
                    class="w-4 h-4 shrink-0"
                    :class="getChangeColor(edgeChange.change_type).split(' ')[0]"
                  />
                  <div class="flex-1 text-sm">
                    <span class="font-medium">{{ edgeChange.change_type }}</span>
                    <span
                      v-if="edgeChange.old_edge || edgeChange.new_edge"
                      class="text-muted-foreground ml-2"
                    >
                      {{ edgeChange.old_edge?.source || edgeChange.new_edge?.source }} →
                      {{ edgeChange.old_edge?.target || edgeChange.new_edge?.target }}
                    </span>
                  </div>
                </div>
              </div>
            </div>

            <div
              v-if="diff.config_changes.length > 0"
              class="space-y-2"
            >
              <h4 class="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                Configuration ({{ diff.config_changes.length }})
              </h4>
              <div
                v-for="configChange in diff.config_changes"
                :key="configChange.field"
                class="border rounded-lg p-3"
              >
                <div class="flex items-center gap-3 mb-2">
                  <Edit class="w-4 h-4 text-blue-500 shrink-0" />
                  <span class="text-sm font-bold">{{ configChange.field }}</span>
                </div>
                <div class="text-xs space-y-1 ml-7">
                  <div class="text-red-500/80 line-through font-bold break-words">
                    {{ getChangedTextSnippet(normalizeDiffValue(configChange.field, configChange.old_value), normalizeDiffValue(configChange.field, configChange.new_value), 200).old }}
                  </div>
                  <div class="text-emerald-500/80 font-bold break-words">
                    {{ getChangedTextSnippet(normalizeDiffValue(configChange.field, configChange.old_value), normalizeDiffValue(configChange.field, configChange.new_value), 200).new }}
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </Dialog>

  <WorkflowVersionPreviewDialog
    :open="previewOpen"
    :version="previewVersion"
    :selected-node="previewSelectedNode"
    @close="previewOpen = false; previewSelectedNode = null"
    @update:selected-node="previewSelectedNode = $event"
  />
</template>
