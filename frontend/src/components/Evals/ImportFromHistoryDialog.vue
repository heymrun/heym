<script setup lang="ts">
import { AlertTriangle, Loader2 } from "lucide-vue-next";

import Button from "@/components/ui/Button.vue";
import Dialog from "@/components/ui/Dialog.vue";
import Label from "@/components/ui/Label.vue";
import SearchableSelect from "@/components/ui/SearchableSelect.vue";
import type { EvalSuite } from "@/types/evals";
import { useHistoryImport } from "./useHistoryImport";

interface Props {
  open: boolean;
  suiteId: string;
}

const props = defineProps<Props>();

const emit = defineEmits<{
  (e: "close"): void;
  (e: "imported", suite: EvalSuite): void;
}>();

const {
  loadingSources,
  sourcesError,
  selectedWorkflowId,
  selectedNodeId,
  previews,
  skippedCount,
  hasMore,
  offset,
  loadingPreviews,
  previewsError,
  selectedTraceIds,
  isImporting,
  importError,
  workflowOptions,
  nodeOptions,
  allSelected,
  selectedCount,
  selectedToolWarningCount,
  loadPreviews,
  selectWorkflow,
  selectNode,
  toggleTrace,
  toggleAll,
  formatDate,
  importSelected,
} = useHistoryImport(props, (suite) => emit("imported", suite), () => emit("close"));
</script>

<template>
  <Dialog
    :open="open"
    title="Import from History"
    size="xl"
    @close="!isImporting && emit('close')"
  >
    <div class="space-y-4">
      <p class="text-xs text-muted-foreground">
        Select recorded LLM or Agent executions to copy as plain test cases. Expected outputs remain
        editable baseline examples.
      </p>

      <div
        v-if="sourcesError"
        role="alert"
        class="rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive"
      >
        {{ sourcesError }}
      </div>

      <div class="grid gap-3 sm:grid-cols-2">
        <div>
          <Label class="mb-1.5 block text-xs font-medium text-muted-foreground">Workflow</Label>
          <SearchableSelect
            :model-value="selectedWorkflowId || undefined"
            :options="workflowOptions"
            :disabled="loadingSources || isImporting"
            :placeholder="loadingSources ? 'Loading workflows...' : 'Select workflow'"
            search-placeholder="Search workflows..."
            data-testid="import-history-workflow"
            @update:model-value="selectWorkflow"
          />
        </div>
        <div>
          <Label class="mb-1.5 block text-xs font-medium text-muted-foreground">Node</Label>
          <SearchableSelect
            :model-value="selectedNodeId || undefined"
            :options="nodeOptions"
            :disabled="!selectedWorkflowId || isImporting"
            placeholder="Select LLM or Agent node"
            search-placeholder="Search nodes..."
            data-testid="import-history-node"
            @update:model-value="selectNode"
          />
        </div>
      </div>

      <div
        v-if="previewsError"
        role="alert"
        class="rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive"
      >
        {{ previewsError }}
      </div>

      <div
        v-if="loadingPreviews && previews.length === 0"
        class="flex items-center justify-center gap-2 rounded-lg border border-border/60 py-10 text-sm text-muted-foreground"
      >
        <Loader2 class="h-4 w-4 animate-spin" />
        Loading recent executions...
      </div>

      <div
        v-else-if="selectedWorkflowId && selectedNodeId && previews.length === 0 && !previewsError"
        class="rounded-lg border border-dashed border-border px-4 py-8 text-center text-sm text-muted-foreground"
      >
        No eligible executions on the loaded pages.
        <span
          v-if="skippedCount > 0"
          class="mt-1 block text-xs"
        >
          {{ skippedCount }} node {{ skippedCount === 1 ? "attempt" : "attempts" }} skipped (error, missing trace, or unsupported content).
        </span>
      </div>

      <div
        v-else-if="previews.length > 0"
        class="space-y-2"
      >
        <div class="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
          <label class="flex cursor-pointer items-center gap-2">
            <input
              type="checkbox"
              class="h-4 w-4 rounded border-border"
              :checked="allSelected"
              :disabled="isImporting"
              @change="toggleAll"
            >
            <span>Select all ({{ previews.length }})</span>
          </label>
          <span v-if="skippedCount > 0">
            {{ skippedCount }} node {{ skippedCount === 1 ? "attempt" : "attempts" }} skipped
          </span>
        </div>

        <div class="max-h-[30vh] space-y-2 overflow-y-auto pr-1">
          <label
            v-for="item in previews"
            :key="item.trace_id"
            class="flex cursor-pointer items-start gap-3 rounded-lg border border-border/60 bg-card p-3 transition-colors hover:bg-muted/30"
          >
            <input
              type="checkbox"
              class="mt-0.5 h-4 w-4 shrink-0 rounded border-border"
              :checked="selectedTraceIds.has(item.trace_id)"
              :disabled="isImporting"
              @change="toggleTrace(item.trace_id)"
            >
            <div class="min-w-0 flex-1 space-y-1.5">
              <div class="flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
                <span>{{ formatDate(item.started_at) }}</span>
                <span v-if="item.model">· {{ item.model }}</span>
                <span
                  v-if="item.used_tools"
                  class="inline-flex items-center gap-1 rounded bg-amber-500/15 px-1.5 py-0.5 font-medium text-amber-700 dark:text-amber-300"
                  data-testid="import-history-tool-warning"
                >
                  <AlertTriangle class="h-3 w-3" />
                  Used tools
                </span>
              </div>
              <div class="grid gap-2 sm:grid-cols-2">
                <div class="rounded bg-muted/40 p-2">
                  <div class="mb-0.5 text-[10px] font-medium uppercase text-muted-foreground">
                    Input
                  </div>
                  <div class="max-h-20 overflow-y-auto whitespace-pre-wrap break-words font-mono text-xs">
                    {{ item.input }}
                  </div>
                </div>
                <div class="rounded bg-muted/40 p-2">
                  <div class="mb-0.5 text-[10px] font-medium uppercase text-muted-foreground">
                    Expected output
                  </div>
                  <div class="max-h-20 overflow-y-auto whitespace-pre-wrap break-words font-mono text-xs">
                    {{ item.expected_output }}
                  </div>
                </div>
              </div>
            </div>
          </label>
        </div>
      </div>

      <div
        v-if="hasMore"
        class="flex justify-center pt-1"
      >
        <Button
          variant="outline"
          size="sm"
          :disabled="loadingPreviews || isImporting"
          @click="loadPreviews(offset, true)"
        >
          <Loader2
            v-if="loadingPreviews"
            class="h-3.5 w-3.5 animate-spin"
          />
          Load more
        </Button>
      </div>

      <div
        v-if="selectedToolWarningCount > 0"
        class="flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-800 dark:text-amber-200"
      >
        <AlertTriangle class="mt-0.5 h-3.5 w-3.5 shrink-0" />
        <span>
          {{ selectedToolWarningCount }} selected case{{ selectedToolWarningCount === 1 ? "" : "s" }}
          used tools during execution. Prompt Suites run without those tools, so results may differ.
        </span>
      </div>

      <div
        v-if="importError"
        role="alert"
        class="rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive"
      >
        {{ importError }}
      </div>

      <div class="sticky bottom-0 flex flex-wrap items-center justify-end gap-2 bg-card pt-2">
        <Button
          variant="outline"
          :disabled="isImporting"
          @click="emit('close')"
        >
          Cancel
        </Button>
        <Button
          :loading="isImporting"
          :disabled="selectedCount === 0 || isImporting || loadingPreviews"
          data-testid="import-history-confirm"
          @click="importSelected"
        >
          Import{{ selectedCount > 0 ? ` (${selectedCount})` : "" }}
        </Button>
      </div>
    </div>
  </Dialog>
</template>
