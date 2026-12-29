<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { Coins, Plus, RefreshCcw, RotateCcw, Trash2, X } from "lucide-vue-next";

import type {
  LLMPricingPatchPayload,
  LLMPricingRow,
  LLMPricingSyncStatus,
} from "@/types/pricing";

import Button from "@/components/ui/Button.vue";
import Card from "@/components/ui/Card.vue";
import Dialog from "@/components/ui/Dialog.vue";
import Input from "@/components/ui/Input.vue";
import Label from "@/components/ui/Label.vue";
import { CONTEXT_WINDOW_HINT, formatContextWindow, parseContextWindow } from "@/lib/contextWindow";
import { formatDate } from "@/lib/utils";
import { llmPricingApi } from "@/services/api";

interface Props {
  initialModels?: string[];
  embedded?: boolean;
  autoOpenAddDialog?: boolean;
}

const props = withDefaults(defineProps<Props>(), {
  initialModels: () => [],
  embedded: false,
  autoOpenAddDialog: false,
});
const emit = defineEmits<{
  (e: "pricing-changed"): void;
}>();

const rows = ref<LLMPricingRow[]>([]);
const syncStatus = ref<LLMPricingSyncStatus | null>(null);
const loading = ref(false);
const syncing = ref(false);
const clearing = ref(false);
const error = ref("");
const search = ref("");
const isSearchFocused = ref(false);
let pollTimer: ReturnType<typeof setTimeout> | null = null;
let pollGeneration = 0;

function fmtPrice(value: string | number | null | undefined): string {
  const n = typeof value === "number" ? value : parseFloat(String(value ?? ""));
  if (!Number.isFinite(n)) return "—";
  // Max 4 decimals, strip trailing zeros (e.g. 5 → "5", 0.15 → "0.15", 0.000150 → "0.0002").
  const fixed = n.toFixed(4);
  return fixed.replace(/\.?0+$/, "") || "0";
}

const editingId = ref<string | null>(null);
const editInput = ref({ input: "", output: "", context: "" });

const showAddDialog = ref(false);
const addForm = ref({ model: "", input: "", output: "", context: "" });
const adding = ref(false);
const addError = ref("");

const filteredRows = computed(() => {
  if (!search.value) return rows.value;
  const q = search.value.toLowerCase();
  return rows.value.filter(
    (r) =>
      r.model.toLowerCase().includes(q) || (r.provider ?? "").toLowerCase().includes(q),
  );
});
const customizedRowsCount = computed(
  () => rows.value.filter((row) => row.is_custom || row.is_override).length,
);

function rowMatchesModel(row: LLMPricingRow, model: string): boolean {
  return row.model === model || (row.provider !== null && `${row.provider}/${row.model}` === model);
}

const suggestedModel = computed(() => {
  const missingModel = props.initialModels.find(
    (model) => !rows.value.some((row) => rowMatchesModel(row, model)),
  );
  return missingModel ?? props.initialModels[0] ?? "";
});

function stopPolling(): void {
  pollGeneration += 1;
  if (pollTimer) {
    clearTimeout(pollTimer);
    pollTimer = null;
  }
}

/**
 * Watch sync-status in the background and refetch the row list when the
 * sync task completes (last_synced_at changes or total_rows grows).
 * Self-stops after `timeoutMs` or when a change is detected. The
 * generation token means any in-flight tick whose poll was cancelled
 * (e.g. by component unmount) will exit before scheduling another timer.
 */
function pollUntilSyncSettles(timeoutMs = 30_000, intervalMs = 1_500): void {
  stopPolling();
  const myGen = ++pollGeneration;
  const initialSyncedAt = syncStatus.value?.last_synced_at ?? null;
  const initialTotal = syncStatus.value?.total_rows ?? 0;
  const deadline = Date.now() + timeoutMs;

  const tick = async (): Promise<void> => {
    if (myGen !== pollGeneration) return;
    try {
      const status = await llmPricingApi.syncStatus();
      if (myGen !== pollGeneration) return;
      const changed =
        status.last_synced_at !== initialSyncedAt || status.total_rows > initialTotal;
      if (changed) {
        syncStatus.value = status;
        rows.value = await llmPricingApi.list();
        emit("pricing-changed");
        return;
      }
    } catch {
      // ignore; will retry until timeout
    }
    if (myGen !== pollGeneration) return;
    if (Date.now() < deadline) {
      pollTimer = setTimeout(tick, intervalMs);
    }
  };

  pollTimer = setTimeout(tick, intervalMs);
}

/**
 * Only worth polling when there's evidence a sync is in flight:
 * the table is empty, never synced, or synced very recently (likely
 * mid-flight, since `ensure_pricing_synced` is async).
 */
function shouldStartMountPoll(status: LLMPricingSyncStatus | null): boolean {
  if (!status) return false;
  if (status.total_rows === 0) return true;
  if (status.last_synced_at === null) return true;
  const syncedAt = Date.parse(status.last_synced_at);
  if (!Number.isFinite(syncedAt)) return false;
  return Date.now() - syncedAt < 30_000;
}

async function loadAll(opts: { startPoll?: boolean } = {}): Promise<void> {
  loading.value = true;
  error.value = "";
  try {
    const [list, status] = await Promise.all([
      llmPricingApi.list(),
      llmPricingApi.syncStatus(),
    ]);
    rows.value = list;
    syncStatus.value = status;
  } catch {
    error.value = "Failed to load pricing";
  } finally {
    loading.value = false;
  }
  if (opts.startPoll && shouldStartMountPoll(syncStatus.value)) {
    pollUntilSyncSettles();
  }
}

async function refreshSync(): Promise<void> {
  syncing.value = true;
  try {
    await llmPricingApi.sync();
  } finally {
    syncing.value = false;
  }
  // The /sync call schedules an async background task. Poll until it lands.
  pollUntilSyncSettles();
}

async function clearAll(): Promise<void> {
  if (!confirm("Reset all your customizations and custom rows? Global defaults will remain.")) {
    return;
  }
  clearing.value = true;
  try {
    await llmPricingApi.clearAll();
    emit("pricing-changed");
    await loadAll();
  } catch {
    error.value = "Failed to clear customizations";
  } finally {
    clearing.value = false;
  }
}

function openAddDialog(): void {
  if (!addForm.value.model && suggestedModel.value) {
    addForm.value = { ...addForm.value, model: suggestedModel.value };
  }
  showAddDialog.value = true;
}

function clearFocusedSearchOnEscape(): boolean {
  if (!isSearchFocused.value || !search.value) {
    return false;
  }
  search.value = "";
  return true;
}

function startEdit(row: LLMPricingRow): void {
  editingId.value = row.id;
  editInput.value = {
    input: row.input_per_1m_usd,
    output: row.output_per_1m_usd,
    context: String(row.context_window ?? ""),
  };
}

function cancelEdit(): void {
  editingId.value = null;
}

async function saveEdit(row: LLMPricingRow): Promise<void> {
  error.value = "";
  const payload: LLMPricingPatchPayload = {
    input_per_1m_usd: editInput.value.input,
    output_per_1m_usd: editInput.value.output,
  };
  const context = editInput.value.context.trim();
  // An untouched synced size stays synced instead of becoming the user's own.
  if (context !== String(row.context_window ?? "")) {
    payload.context_window = context ? parseContextWindow(context) : null;
    if (context && payload.context_window === null) {
      error.value = `${row.model}: ${CONTEXT_WINDOW_HINT}`;
      return;
    }
  }
  try {
    const updated = await llmPricingApi.updateOverride(row.model, payload);
    const idx = rows.value.findIndex((r) => r.model === row.model);
    if (idx >= 0) rows.value[idx] = updated;
    editingId.value = null;
    emit("pricing-changed");
  } catch {
    error.value = `Failed to update ${row.model}`;
  }
}

async function resetOverride(row: LLMPricingRow): Promise<void> {
  if (!row.is_override) return;
  if (!confirm(`Reset pricing for ${row.model} to default?`)) return;
  try {
    await llmPricingApi.deleteOverride(row.model);
    emit("pricing-changed");
    await loadAll();
  } catch {
    error.value = `Failed to reset ${row.model}`;
  }
}

async function deleteCustom(row: LLMPricingRow): Promise<void> {
  if (!row.is_custom) return;
  if (!confirm(`Delete custom row ${row.model}?`)) return;
  try {
    await llmPricingApi.deleteOverride(row.model);
    emit("pricing-changed");
    await loadAll();
  } catch {
    error.value = `Failed to delete ${row.model}`;
  }
}

async function submitAdd(): Promise<void> {
  addError.value = "";
  if (!addForm.value.model || !addForm.value.input || !addForm.value.output) {
    addError.value = "Model name and both prices are required";
    return;
  }
  const context = addForm.value.context.trim();
  const contextWindow = context ? parseContextWindow(context) : null;
  if (context && contextWindow === null) {
    addError.value = CONTEXT_WINDOW_HINT;
    return;
  }
  adding.value = true;
  try {
    await llmPricingApi.createCustom({
      model: addForm.value.model,
      input_per_1m_usd: addForm.value.input,
      output_per_1m_usd: addForm.value.output,
      context_window: contextWindow,
    });
    showAddDialog.value = false;
    addForm.value = { model: "", input: "", output: "", context: "" };
    emit("pricing-changed");
    await loadAll();
  } catch (err) {
    addError.value =
      (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ??
      "Failed to add model";
  } finally {
    adding.value = false;
  }
}

function badgeFor(row: LLMPricingRow): { label: string; classes: string } | null {
  if (row.is_custom) {
    return { label: "User added", classes: "bg-blue-500/15 text-blue-700 dark:text-blue-300" };
  }
  if (row.is_override) {
    return { label: "Customized", classes: "bg-amber-500/15 text-amber-700 dark:text-amber-300" };
  }
  return null;
}

if (props.autoOpenAddDialog) {
  openAddDialog();
}

onMounted(() => {
  loadAll({ startPoll: true });
});

onBeforeUnmount(() => {
  stopPolling();
});

defineExpose({ clearFocusedSearchOnEscape });
</script>

<template>
  <!-- Reserve the dialog's full height so the late-arriving rows cannot resize it. -->
  <div :class="embedded ? 'flex min-h-[85vh] flex-col gap-4' : 'space-y-4'">
    <div class="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
      <div
        v-if="!embedded"
        class="min-w-0"
      >
        <h2 class="text-xl font-semibold flex items-center gap-2">
          <Coins class="w-5 h-5" />
          LLM Cost Table
        </h2>
        <p class="text-xs text-muted-foreground">
          Per-model pricing used to compute cost in the Traces dashboard. Global rows are
          synced daily from
          <a
            href="https://models.dev"
            target="_blank"
            rel="noopener noreferrer"
            class="underline underline-offset-2 hover:text-foreground"
          >models.dev</a>; your edits create per-user overrides.
        </p>
        <div
          v-if="syncStatus"
          class="mt-2 text-xs text-muted-foreground flex flex-wrap items-center gap-x-2 gap-y-0.5"
        >
          <span class="font-semibold text-foreground">
            {{ (syncStatus.total_rows ?? 0).toLocaleString() }} models
          </span>
          <span v-if="customizedRowsCount > 0">
            · <span class="font-semibold text-foreground">{{ customizedRowsCount }}</span>
            customized
          </span>
          <span v-if="syncStatus.last_synced_at">
            · Last synced {{ formatDate(syncStatus.last_synced_at) }}
          </span>
          <span v-else>
            · Never synced
          </span>
        </div>
      </div>
      <div
        class="flex flex-wrap items-center gap-2 md:flex-nowrap md:justify-end"
        :class="{ 'md:ml-auto': embedded }"
      >
        <Button
          variant="outline"
          size="sm"
          :loading="syncing"
          @click="refreshSync"
        >
          <RefreshCcw class="w-4 h-4 mr-1" /> Refresh
        </Button>
        <Button
          variant="outline"
          size="sm"
          @click="openAddDialog"
        >
          <Plus class="w-4 h-4 mr-1" />
          <span class="hidden sm:inline">Add Custom Model</span>
          <span class="sm:hidden">Add</span>
        </Button>
        <Button
          variant="destructive"
          size="sm"
          :loading="clearing"
          :disabled="(syncStatus?.override_rows ?? 0) === 0"
          @click="clearAll"
        >
          <Trash2 class="w-4 h-4 mr-1" />
          <span class="hidden sm:inline">Clear All</span>
          <span class="sm:hidden">Clear</span>
        </Button>
      </div>
    </div>

    <Input
      v-model="search"
      placeholder="Search model or provider…"
      @focus="isSearchFocused = true"
      @blur="isSearchFocused = false"
    />

    <div
      v-if="error"
      class="text-sm text-destructive"
    >
      {{ error }}
    </div>

    <Card
      variant="flat"
      :hover="false"
      :class="embedded ? 'p-0 overflow-hidden flex-1' : 'p-0 overflow-hidden'"
    >
      <div class="overflow-x-auto">
        <table class="w-full min-w-[720px] text-sm">
          <thead class="bg-muted/30">
            <tr class="text-left text-xs uppercase tracking-wide text-muted-foreground">
              <th class="px-3 py-2">
                Provider
              </th>
              <th class="px-3 py-2">
                Model
              </th>
              <th class="px-3 py-2">
                Op
              </th>
              <th class="px-3 py-2">
                Input $/1M
              </th>
              <th class="px-3 py-2">
                Output $/1M
              </th>
              <th class="px-3 py-2">
                Context
              </th>
              <th class="px-3 py-2">
                Source
              </th>
              <th class="px-3 py-2 text-right">
                Actions
              </th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="row in filteredRows"
              :key="row.id"
              class="border-t border-border/40"
            >
              <td class="px-3 py-2 text-xs text-muted-foreground">
                {{ row.provider ?? "—" }}
              </td>
              <td class="px-3 py-2 font-mono text-xs">
                {{ row.model }}
                <span
                  v-if="badgeFor(row)"
                  class="ml-2 text-[10px] px-1.5 py-0.5 rounded"
                  :class="badgeFor(row)?.classes"
                >
                  {{ badgeFor(row)?.label }}
                </span>
              </td>
              <td class="px-3 py-2 text-xs">
                {{ row.operator }}
              </td>
              <td class="px-3 py-2">
                <Input
                  v-if="editingId === row.id"
                  v-model="editInput.input"
                  class="h-7 w-24"
                />
                <span v-else>${{ fmtPrice(row.input_per_1m_usd) }}</span>
              </td>
              <td class="px-3 py-2">
                <Input
                  v-if="editingId === row.id"
                  v-model="editInput.output"
                  class="h-7 w-24"
                />
                <span v-else>${{ fmtPrice(row.output_per_1m_usd) }}</span>
              </td>
              <td
                class="px-3 py-2"
                :title="row.context_window ? `${row.context_window.toLocaleString('en-US')} input tokens` : undefined"
              >
                <Input
                  v-if="editingId === row.id"
                  v-model="editInput.context"
                  class="h-7 w-28"
                  placeholder="200K"
                  :aria-label="`Context of ${row.model}`"
                />
                <template v-else>
                  {{ formatContextWindow(row.context_window) }}
                </template>
              </td>
              <td class="px-3 py-2 text-xs text-muted-foreground">
                {{ row.source }}
              </td>
              <td class="px-3 py-2 text-right">
                <div class="flex items-center justify-end gap-1">
                  <template v-if="editingId === row.id">
                    <Button
                      size="sm"
                      variant="outline"
                      @click="saveEdit(row)"
                    >
                      Save
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      @click="cancelEdit"
                    >
                      <X class="w-3 h-3" />
                    </Button>
                  </template>
                  <template v-else>
                    <Button
                      size="sm"
                      variant="ghost"
                      @click="startEdit(row)"
                    >
                      Edit
                    </Button>
                    <Button
                      v-if="row.is_override"
                      size="sm"
                      variant="ghost"
                      title="Reset to default"
                      @click="resetOverride(row)"
                    >
                      <RotateCcw class="w-3 h-3" />
                    </Button>
                    <Button
                      v-if="row.is_custom"
                      size="sm"
                      variant="ghost"
                      title="Delete"
                      @click="deleteCustom(row)"
                    >
                      <Trash2 class="w-3 h-3 text-destructive" />
                    </Button>
                  </template>
                </div>
              </td>
            </tr>
            <tr v-if="filteredRows.length === 0">
              <td
                colspan="8"
                class="px-3 py-6 text-center text-sm text-muted-foreground"
              >
                {{ loading ? "Loading…" : "No pricing rows" }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </Card>

    <Dialog
      :open="showAddDialog"
      title="Add Custom Model Pricing"
      size="md"
      @close="showAddDialog = false"
    >
      <div class="space-y-3">
        <div>
          <Label>Model name</Label>
          <Input
            v-model="addForm.model"
            placeholder="e.g. my-org/private-llm"
          />
        </div>
        <div class="grid grid-cols-2 gap-3">
          <div>
            <Label>Input $/1M</Label>
            <Input
              v-model="addForm.input"
              placeholder="0.50"
            />
          </div>
          <div>
            <Label>Output $/1M</Label>
            <Input
              v-model="addForm.output"
              placeholder="1.50"
            />
          </div>
        </div>
        <div>
          <Label for="pricing-add-context">Context (input tokens, optional)</Label>
          <Input
            id="pricing-add-context"
            v-model="addForm.context"
            placeholder="200K or 1M"
          />
          <p class="mt-1 text-xs text-muted-foreground">
            Heym compresses a conversation before it reaches this size. Leave it empty to use
            the size Heym knows, or 200K.
          </p>
        </div>
        <div
          v-if="addError"
          class="text-sm text-destructive"
        >
          {{ addError }}
        </div>
        <div class="flex justify-end gap-2">
          <Button
            variant="ghost"
            @click="showAddDialog = false"
          >
            Cancel
          </Button>
          <Button
            :loading="adding"
            @click="submitAdd"
          >
            Add
          </Button>
        </div>
      </div>
    </Dialog>
  </div>
</template>
