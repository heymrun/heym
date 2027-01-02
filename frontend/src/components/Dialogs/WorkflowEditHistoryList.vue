<script setup lang="ts">
import { Clock, GitBranch, User } from "lucide-vue-next";

import WorkflowEditComment from "@/components/Dialogs/WorkflowEditComment.vue";
import Button from "@/components/ui/Button.vue";
import type { WorkflowEdit } from "@/types/workflow";

interface Props {
  edits: WorkflowEdit[];
  totalEdits: number;
  selectedVersion: number | null;
  /** Shown for the current version when its save was not recorded. */
  lastSavedAt: string | null;
  canComment: boolean;
  hasMore: boolean;
  loadingMore: boolean;
  saveComment: (versionNumber: number, comment: string) => Promise<boolean>;
}

const props = defineProps<Props>();
const emit = defineEmits<{
  (e: "select", versionNumber: number): void;
  (e: "loadMore"): void;
}>();

function savedAt(edit: WorkflowEdit): string {
  const value = edit.edited_at ?? (edit.is_current ? props.lastSavedAt : null);
  return value ? new Date(value).toLocaleString() : "Time not recorded";
}

function cardClass(edit: WorkflowEdit): string {
  if (edit.version_number === props.selectedVersion) {
    return "border-primary/60 bg-primary/10 shadow-sm";
  }
  return edit.is_current ? "border-emerald-500/30 bg-emerald-500/5" : "";
}
</script>

<template>
  <div class="space-y-4">
    <div class="flex items-center justify-between">
      <h3 class="text-sm font-semibold">
        Versions
      </h3>
      <span
        class="text-xs text-muted-foreground"
        data-testid="edit-history-total"
      >{{ totalEdits === 1 ? "1 edit" : `${totalEdits} edits` }}</span>
    </div>

    <div class="space-y-2 max-h-[600px] overflow-y-auto pr-2">
      <!-- The whole card chooses the version, its comment included. The button inside is for the keyboard. -->
      <div
        v-for="edit in edits"
        :key="edit.version_number"
        class="cursor-pointer rounded-lg border transition-all duration-200 hover:border-primary/40"
        :class="cardClass(edit)"
        :data-testid="`edit-history-version-${edit.version_number}`"
        @click="emit('select', edit.version_number)"
      >
        <button
          type="button"
          class="w-full rounded-t-lg p-3 pb-2 text-left"
          :aria-pressed="edit.version_number === selectedVersion"
        >
          <span class="flex items-center gap-2 mb-1">
            <GitBranch class="w-4 h-4 text-muted-foreground shrink-0" />
            <span class="text-sm font-semibold">
              {{ edit.is_current ? "Current" : `Version ${edit.version_number}` }}
            </span>
            <span
              v-if="edit.is_current"
              class="text-xs px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-600 dark:text-emerald-400 font-medium"
            >
              Latest
            </span>
            <span
              v-else-if="!edit.version_id"
              class="text-xs text-muted-foreground"
            >
              Content no longer stored
            </span>
          </span>
          <span class="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
            <span class="flex items-center gap-1.5 min-w-0">
              <User class="w-3 h-3 shrink-0" />
              <span
                class="truncate"
                :class="edit.edited_by && 'font-medium text-foreground'"
              >{{ edit.edited_by?.name ?? "Editor not recorded" }}</span>
            </span>
            <span class="flex items-center gap-1.5">
              <Clock class="w-3 h-3 shrink-0" />
              {{ savedAt(edit) }}
            </span>
          </span>
        </button>
        <div
          v-if="edit.comment || canComment"
          class="px-3 pb-3"
        >
          <WorkflowEditComment
            :edit="edit"
            :can-comment="canComment"
            :save="saveComment"
          />
        </div>
      </div>

      <Button
        v-if="hasMore"
        variant="ghost"
        size="sm"
        class="w-full"
        :loading="loadingMore"
        :disabled="loadingMore"
        @click="emit('loadMore')"
      >
        Show older versions
      </Button>
    </div>
  </div>
</template>
