<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import axios from "axios";
import DOMPurify from "dompurify";
import { marked } from "marked";
import {
  Bot,
  Check,
  Columns3,
  Copy,
  Loader2,
  Paperclip,
  Play,
  Radio,
  Trash2,
  User as UserIcon,
} from "lucide-vue-next";

import type { BoardCard, CardActivity, CardAttachment, CardDetail, CardRun } from "@/types/board";
import Dialog from "@/components/ui/Dialog.vue";
import Button from "@/components/ui/Button.vue";
import Textarea from "@/components/ui/Textarea.vue";
import UserAvatar from "@/components/ui/UserAvatar.vue";
import { boardApi } from "@/services/api";
import { useBoardStore } from "@/stores/board";
import { playSuccessSound } from "@/utils/audio";
import { useToast } from "@/composables/useToast";
import {
  CHANGED_ELSEWHERE,
  canResaveDescription,
  descriptionDraftAfterReload,
  draftFromCard,
  type DescriptionDraft,
} from "@/lib/boardCardFields";
import BoardCardDescription from "./BoardCardDescription.vue";
import BoardCardFieldsEditor from "./BoardCardFieldsEditor.vue";

const props = defineProps<{ open: boolean; cardId: string | null }>();
const emit = defineEmits<{ (e: "close"): void }>();

const boardStore = useBoardStore();
const router = useRouter();
const { showToast } = useToast();
const detail = ref<CardDetail | null>(null);
const loading = ref(false);
const loadError = ref("");
const comment = ref("");
const draft = ref<DescriptionDraft>({ text: "", baseContent: "", baseVersion: "" });
const savingContent = ref(false);
const activityScroll = ref<HTMLElement | null>(null);
const activityAtBottom = ref(false);
const fileInput = ref<HTMLInputElement | null>(null);
const uploading = ref(false);
const dragActive = ref(false);
const DETAIL_POLL_INTERVAL_MS = 1000;

// Attachments live on the card metadata, which is what the workflows receive.
const attachments = computed<CardAttachment[]>(() => {
  const raw = detail.value?.card.card_metadata?.attachments;
  return Array.isArray(raw) ? (raw as CardAttachment[]) : [];
});

async function uploadFiles(files: File[]): Promise<void> {
  if (!boardStore.canWrite || !files.length || !detail.value || !boardStore.activeBoard) return;
  uploading.value = true;
  try {
    for (const file of files) {
      await boardApi.addAttachment(boardStore.activeBoard.id, detail.value.card.id, file);
    }
    await reload();
    await boardStore.refreshActiveBoard();
  } finally {
    uploading.value = false;
  }
}

async function uploadAttachment(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement;
  await uploadFiles(Array.from(input.files ?? []));
  input.value = "";
}

function onDragOver(): void {
  dragActive.value = true;
}

function onDragLeave(): void {
  dragActive.value = false;
}

async function onDrop(event: DragEvent): Promise<void> {
  dragActive.value = false;
  await uploadFiles(Array.from(event.dataTransfer?.files ?? []));
}

async function removeAttachment(fileId: string): Promise<void> {
  if (!boardStore.canWrite || !detail.value || !boardStore.activeBoard) return;
  await boardApi.removeAttachment(boardStore.activeBoard.id, detail.value.card.id, fileId);
  await reload();
  await boardStore.refreshActiveBoard();
}

// Activity is stored oldest-first; the dialog always shows newest at the top.
const activitiesNewestFirst = computed(() =>
  detail.value ? [...detail.value.activities].slice().reverse() : [],
);

function onActivityScroll(): void {
  const el = activityScroll.value;
  if (!el) return;
  activityAtBottom.value = el.scrollTop + el.clientHeight >= el.scrollHeight - 2;
}

// While the dialog is open, the chime rings whenever a run finishes: the card leaves
// "running" for whatever comes next (success, failed, pending or the next column's run).
const lastStatus = ref<string | null>(null);

function announceStatus(next: CardDetail): void {
  const status = next.card.run_status;
  if (lastStatus.value === "running" && status !== "running") {
    playSuccessSound();
  }
  lastStatus.value = status;
}

let pollTimer: ReturnType<typeof setInterval> | null = null;

function stopPolling(): void {
  if (pollTimer !== null) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

// While the card has an active run, poll its detail so the status and run
// results update live without reopening the dialog.
function syncPolling(): void {
  const status = detail.value?.card.run_status;
  const active = props.open && (status === "running" || status === "pending");
  if (active && pollTimer === null) {
    pollTimer = setInterval(() => {
      void reload();
    }, DETAIL_POLL_INTERVAL_MS);
  } else if (!active) {
    stopPolling();
  }
}

watch(
  () => [props.open, props.cardId] as const,
  async ([open, cardId], _previous, onCleanup) => {
    stopPolling();
    lastStatus.value = null;
    detail.value = null;
    loading.value = false;
    loadError.value = "";
    comment.value = "";
    const boardId = boardStore.activeBoard?.id;
    if (!open || !cardId || !boardId) return;

    let current = true;
    onCleanup(() => { current = false; });
    loading.value = true;
    activityAtBottom.value = false;
    try {
      const next = await boardApi.getCard(boardId, cardId);
      if (!current) return;
      detail.value = next;
      draft.value = draftFromCard(next.card);
      lastStatus.value = next.card.run_status;
      syncPolling();
    } catch (error) {
      if (!current) return;
      const status = axios.isAxiosError(error) ? error.response?.status : undefined;
      loadError.value = status === 403 || status === 404 || status === 422
        ? "Card not found or not accessible."
        : "Failed to load card.";
    } finally {
      if (current) loading.value = false;
    }
  },
  { immediate: true },
);

async function reload(): Promise<void> {
  const { open, cardId } = props;
  const boardId = boardStore.activeBoard?.id;
  if (!open || !cardId || !boardId) return;
  const next = await boardApi.getCard(boardId, cardId);
  if (!props.open || cardId !== props.cardId || boardId !== boardStore.activeBoard?.id) return;
  detail.value = next;
  draft.value = descriptionDraftAfterReload(draft.value, next.card);
  announceStatus(next);
  syncPolling();
}

const activeBoardCardStatus = computed(
  () =>
    boardStore.activeBoard?.cards.find((card) => card.id === props.cardId)?.run_status ?? null,
);

// A card can start from the board while this dialog is already mounted. Refresh immediately
// when the board observes that transition instead of waiting for the detail poll to discover it.
watch(activeBoardCardStatus, (status) => {
  if (!props.open || !detail.value || !status || status === detail.value.card.run_status) return;
  void reload();
});

onUnmounted(stopPolling);

async function onFieldsSaved(card: BoardCard): Promise<void> {
  if (detail.value) detail.value = { ...detail.value, card };
  await boardStore.refreshActiveBoard();
}

const descriptionDirty = computed<boolean>(
  () => detail.value !== null && draft.value.text !== draft.value.baseContent,
);
const descriptionSaved = ref(false);

function conflictCard(error: unknown): BoardCard | null | undefined {
  if (!axios.isAxiosError(error) || error.response?.status !== 409) return undefined;
  return (error.response.data?.detail?.card as BoardCard | undefined) ?? null;
}

async function saveContent(): Promise<void> {
  if (!boardStore.canWrite || !detail.value || !boardStore.activeBoard || savingContent.value) {
    return;
  }
  savingContent.value = true;
  const boardId = boardStore.activeBoard.id;
  const cardId = detail.value.card.id;
  const editing = draft.value;
  const send = (version: string): Promise<BoardCard> =>
    boardApi.updateCard(boardId, cardId, { content: editing.text, expected_edit_version: version });
  try {
    // The version the draft started from: a description saved elsewhere since then is
    // refused (409) instead of overwritten, however often the card reloaded meanwhile.
    let saved: BoardCard;
    try {
      saved = await send(editing.baseVersion);
    } catch (error) {
      const latest = conflictCard(error);
      // Only other fields changed (priority, labels, a title): keep the draft and save it
      // over the latest version.
      if (!latest || !canResaveDescription(editing, latest)) throw error;
      saved = await send(latest.edit_version);
    }
    // Keep the text as it is now, typing during the request included; only the base moves.
    draft.value = { ...draft.value, baseContent: saved.content, baseVersion: saved.edit_version };
    await reload();
    // The board card shows the description snippet, so refresh it too.
    await boardStore.refreshActiveBoard();
    descriptionSaved.value = true;
    setTimeout(() => {
      descriptionSaved.value = false;
    }, 2500);
  } catch (error) {
    const latest = conflictCard(error);
    if (latest === undefined) throw error;
    // The description itself changed: show theirs instead of overwriting it.
    showToast(CHANGED_ELSEWHERE, "error");
    if (latest && detail.value) {
      detail.value = { ...detail.value, card: latest };
      draft.value = draftFromCard(latest);
    }
  } finally {
    savingContent.value = false;
  }
}

async function submitComment(): Promise<void> {
  const content = comment.value.trim();
  if (!boardStore.canWrite || !content || !detail.value || !boardStore.activeBoard) return;
  comment.value = "";
  await boardApi.addComment(boardStore.activeBoard.id, detail.value.card.id, content);
  await reload();
  // The answer releases the planning gate, so the card starts running in the next
  // column — refresh the board so the canvas card turns active right away.
  await boardStore.refreshActiveBoard();
}

// Tracked locally instead of a timing debounce: run_status on `detail` only updates
// after `reload()` resolves, so a click right after the first would still race it.
// This flips false the instant the request settles, success or failure, with no
// arbitrary delay to tune.
const runInFlight = ref(false);

async function runFollowUp(): Promise<void> {
  if (!boardStore.canWrite || !detail.value || !boardStore.activeBoard || runInFlight.value) return;
  runInFlight.value = true;
  try {
    // Positional planning gate: use sorted index, not the raw position field.
    // After a column is deleted, positions may be sparse (e.g. 0,2,3) until reindexed.
    const orderedColumns = [...boardStore.activeBoard.columns].sort(
      (left, right) => left.position - right.position,
    );
    const columnIndex = orderedColumns.findIndex(
      (column) => column.id === detail.value?.card.column_id,
    );
    const shouldSkipAutoAdvance = columnIndex === 1;
    await boardStore.runFollowUp(detail.value.card.id, shouldSkipAutoAdvance);
    await reload();
  } catch (runError: unknown) {
    if (axios.isAxiosError(runError) && runError.response?.status === 409) {
      showToast("This card already has a run in progress.", "error");
      await reload();
    } else {
      showToast("Failed to start the follow-up run.", "error");
    }
  } finally {
    runInFlight.value = false;
  }
}

function formatTime(iso: string): string {
  return new Date(iso).toLocaleString();
}

// Activity text (workflow output is humanized to markdown by the board mapper).
function renderMarkdown(raw: string): string {
  const html = marked(raw ?? "", { breaks: true, gfm: true }) as string;
  return DOMPurify.sanitize(html, { ADD_ATTR: ["target", "rel"] });
}

const copiedActivityId = ref<string | null>(null);

async function copyActivity(activity: CardActivity): Promise<void> {
  try {
    await navigator.clipboard.writeText(activity.content);
    copiedActivityId.value = activity.id;
    setTimeout(() => {
      if (copiedActivityId.value === activity.id) copiedActivityId.value = null;
    }, 1500);
  } catch {
    // clipboard unavailable; ignore
  }
}

async function removeActivity(activityId: string): Promise<void> {
  if (!boardStore.canWrite || !detail.value || !boardStore.activeBoard) return;
  await boardApi.removeActivity(boardStore.activeBoard.id, detail.value.card.id, activityId);
  await reload();
}

const currentColumnName = computed<string>(() => {
  if (!detail.value || !boardStore.activeBoard) return "";
  const column = boardStore.activeBoard.columns.find(
    (col) => col.id === detail.value!.card.column_id,
  );
  return column?.name ?? "";
});

const copiedRunId = ref<string | null>(null);
// Only a currently running execution is live; stale active_execution_id on finished
// runs must not keep the Open live action visible after the card settles.
const activeLiveRun = computed<CardRun | null>(() =>
  detail.value?.runs.find(
    (run) => run.status === "running" && Boolean(run.active_execution_id),
  ) ?? null,
);

async function copyRun(run: CardRun): Promise<void> {
  const text = Object.keys(run.output).length
    ? JSON.stringify(run.output, null, 2)
    : (run.error ?? "");
  try {
    await navigator.clipboard.writeText(text);
    copiedRunId.value = run.id;
    setTimeout(() => {
      if (copiedRunId.value === run.id) copiedRunId.value = null;
    }, 1500);
  } catch {
    // clipboard unavailable; ignore
  }
}

async function openLiveRun(run: CardRun): Promise<void> {
  if (!run.workflow_id || !run.active_execution_id) return;
  // Replace the dialog history entry with the editor route so Back returns to the board.
  await router.replace({
    name: "editor",
    params: {
      id: run.workflow_id,
      executionId: run.active_execution_id,
    },
  });
  emit("close");
}
</script>

<template>
  <Dialog
    :open="open"
    :title="detail?.card.title ?? 'Card'"
    size="4xl"
    @close="emit('close')"
  >
    <template
      v-if="detail"
      #subtitle
    >
      <span class="inline-flex items-center gap-1.5">
        <span
          class="inline-block rounded-full px-2 py-0.5 text-xs font-medium"
          :class="{
            'bg-emerald-500/15 text-emerald-500': detail.card.run_status === 'success',
            'bg-red-500/15 text-red-500': detail.card.run_status === 'failed',
            'bg-amber-500/15 text-amber-500':
              detail.card.run_status === 'running' || detail.card.run_status === 'pending',
            'bg-muted text-muted-foreground': detail.card.run_status === 'idle',
          }"
        >
          {{ detail.card.run_status }}
        </span>
        <span
          v-if="currentColumnName"
          class="inline-flex items-center gap-1 rounded-full border border-border/70 bg-muted/60 px-2 py-0.5 text-xs font-medium text-foreground/85"
          data-testid="card-active-column"
          :title="`Active column: ${currentColumnName}`"
        >
          <Columns3 class="h-3 w-3 text-muted-foreground" />
          {{ currentColumnName }}
        </span>
        <button
          v-if="activeLiveRun"
          class="inline-flex items-center gap-1 rounded border border-blue-500/40 bg-blue-500/10 px-1.5 py-0.5 text-xs text-blue-500 hover:bg-blue-500/20"
          :data-testid="`run-open-live-${activeLiveRun.id}`"
          :aria-label="`Open ${activeLiveRun.workflow_name} live canvas`"
          @click.stop="openLiveRun(activeLiveRun)"
        >
          <Radio class="h-3 w-3" />
          Open live
        </button>
      </span>
    </template>
    <template #header-trailing>
      <button
        v-if="detail && boardStore.canWrite"
        type="button"
        class="flex h-8 w-8 items-center justify-center rounded-lg bg-muted/50 text-muted-foreground transition-all duration-200 hover:bg-muted hover:text-foreground disabled:pointer-events-none disabled:opacity-40"
        data-testid="card-run-followup"
        title="Run follow-up round"
        aria-label="Run follow-up round"
        :disabled="
          runInFlight ||
            detail.card.run_status === 'running' ||
            detail.card.run_status === 'pending'
        "
        @click="runFollowUp"
      >
        <Loader2
          v-if="runInFlight"
          class="h-3.5 w-3.5 animate-spin"
        />
        <Play
          v-else
          class="h-3.5 w-3.5"
        />
      </button>
    </template>
    <div
      v-if="loading"
      class="flex items-center justify-center p-8"
    >
      <Loader2 class="h-5 w-5 animate-spin text-muted-foreground" />
    </div>
    <p
      v-else-if="loadError"
      class="p-4 text-sm text-muted-foreground"
      role="alert"
    >
      {{ loadError }}
    </p>
    <div
      v-else-if="detail"
      class="flex flex-col gap-3 p-1 text-sm"
    >
      <section>
        <h3 class="mb-1 text-xs font-semibold uppercase text-muted-foreground">
          Details
        </h3>
        <BoardCardFieldsEditor
          v-if="boardStore.activeBoard"
          :board-id="boardStore.activeBoard.id"
          :card="detail.card"
          :members="boardStore.members"
          :read-only="!boardStore.canWrite"
          @saved="onFieldsSaved"
        />
      </section>

      <BoardCardDescription
        :key="detail.card.id"
        v-model="draft.text"
        :read-only="!boardStore.canWrite"
      >
        <div class="mt-2 flex items-center justify-end gap-2">
          <span
            v-if="descriptionSaved"
            class="inline-flex items-center gap-1 text-xs text-emerald-500"
            data-testid="card-description-saved"
          >
            <Check class="h-3.5 w-3.5" /> Description saved
          </span>
          <Button
            v-if="descriptionDirty || savingContent"
            size="sm"
            data-testid="card-description-save"
            :disabled="savingContent"
            @click="saveContent"
          >
            Save description
          </Button>
        </div>
      </BoardCardDescription>

      <section v-if="boardStore.canWrite || attachments.length > 0">
        <h3 class="mb-1 text-xs font-semibold uppercase text-muted-foreground">
          Attachments
        </h3>
        <div class="flex flex-col gap-1.5">
          <div
            v-for="attachment in attachments"
            :key="attachment.file_id"
            class="flex items-center gap-2 rounded-md border border-border/60 px-2 py-1.5 text-sm"
            :data-testid="`card-attachment-${attachment.name}`"
          >
            <Paperclip class="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
            <a
              :href="attachment.url"
              target="_blank"
              rel="noopener"
              class="min-w-0 flex-1 truncate hover:underline"
            >
              {{ attachment.name }}
            </a>
            <button
              v-if="boardStore.canWrite"
              class="rounded p-1 hover:bg-destructive/10"
              :aria-label="`Remove ${attachment.name}`"
              @click="removeAttachment(attachment.file_id)"
            >
              <Trash2 class="h-3.5 w-3.5 text-destructive" />
            </button>
          </div>
          <!-- Files can be dropped anywhere on this box, or picked with the button. -->
          <div
            v-if="boardStore.canWrite"
            class="flex items-center gap-3 rounded-lg border border-dashed px-3 py-2.5 text-xs transition-colors"
            :class="
              dragActive
                ? 'border-primary bg-primary/5 text-foreground'
                : 'border-border/70 text-muted-foreground'
            "
            data-testid="card-attachment-dropzone"
            @dragover.prevent="onDragOver"
            @dragenter.prevent="onDragOver"
            @dragleave="onDragLeave"
            @drop.prevent="onDrop"
          >
            <input
              ref="fileInput"
              type="file"
              multiple
              class="hidden"
              data-testid="card-attachment-input"
              @change="uploadAttachment"
            >
            <Button
              size="sm"
              variant="outline"
              class="shrink-0"
              :disabled="uploading"
              data-testid="card-attachment-add"
              @click="fileInput?.click()"
            >
              <Loader2
                v-if="uploading"
                class="mr-1 h-3.5 w-3.5 animate-spin"
              />
              <Paperclip
                v-else
                class="mr-1 h-3.5 w-3.5"
              />
              Attach file
            </Button>
            <span>{{ dragActive ? "Drop to attach" : "or drop files here" }}</span>
          </div>
        </div>
      </section>

      <section>
        <h3 class="mb-1 text-xs font-semibold uppercase text-muted-foreground">
          Activity
        </h3>
        <div class="relative">
          <div
            ref="activityScroll"
            class="flex max-h-[286px] flex-col gap-2 overflow-y-auto pr-1"
            @scroll="onActivityScroll"
          >
            <div
              v-for="activity in activitiesNewestFirst"
              :key="activity.id"
              class="group rounded-lg border border-border/50 p-2"
              :class="activity.kind === 'output' ? 'bg-primary/5' : ''"
            >
              <div class="mb-1 flex items-center gap-1.5 text-xs text-muted-foreground">
                <UserAvatar
                  v-if="activity.author_type === 'user'"
                  :user-id="activity.author_user_id"
                  class="h-4 w-4"
                >
                  <UserIcon class="h-3.5 w-3.5" />
                </UserAvatar>
                <Bot
                  v-else-if="activity.author_type === 'agent'"
                  class="h-3.5 w-3.5"
                />
                <span class="capitalize">{{ activity.kind }}</span>
                <span>· {{ formatTime(activity.created_at) }}</span>
                <div class="ml-auto flex items-center gap-1 opacity-0 transition-opacity group-hover:opacity-100">
                  <button
                    class="rounded p-1 hover:text-foreground"
                    :data-testid="`activity-copy-${activity.id}`"
                    :aria-label="copiedActivityId === activity.id ? 'Copied' : 'Copy text'"
                    @click="copyActivity(activity)"
                  >
                    <Check
                      v-if="copiedActivityId === activity.id"
                      class="h-3.5 w-3.5 text-emerald-500"
                    />
                    <Copy
                      v-else
                      class="h-3.5 w-3.5"
                    />
                  </button>
                  <button
                    v-if="boardStore.canWrite"
                    class="rounded p-1 hover:bg-destructive/10"
                    :data-testid="`activity-delete-${activity.id}`"
                    aria-label="Delete activity"
                    @click="removeActivity(activity.id)"
                  >
                    <Trash2 class="h-3.5 w-3.5 text-destructive" />
                  </button>
                </div>
              </div>
              <!-- eslint-disable vue/no-v-html -- sanitized with DOMPurify -->
              <div
                class="board-activity-md text-sm"
                v-html="renderMarkdown(activity.content)"
              />
            </div>
            <p
              v-if="!detail.activities.length"
              class="text-xs text-muted-foreground"
            >
              No activity yet.
            </p>
          </div>
          <div
            v-if="detail.activities.length > 5 && !activityAtBottom"
            class="pointer-events-none absolute inset-x-0 bottom-0 h-10 rounded-b-lg bg-gradient-to-t from-card to-transparent"
          />
        </div>
        <div
          v-if="boardStore.canWrite"
          class="mt-2 flex flex-col gap-2"
        >
          <Textarea
            v-model="comment"
            :rows="2"
            placeholder="Add a comment (included in the next run's context)"
            data-testid="card-comment-input"
            @keydown.meta.enter="submitComment"
          />
          <div class="flex justify-end">
            <Button
              size="sm"
              data-testid="card-comment-submit"
              :disabled="!comment.trim()"
              @click="submitComment"
            >
              Comment
            </Button>
          </div>
        </div>
      </section>

      <section>
        <h3 class="mb-1 text-xs font-semibold uppercase text-muted-foreground">
          Runs
        </h3>
        <div class="flex flex-col gap-2">
          <div
            v-for="run in detail.runs"
            :key="run.id"
            class="group rounded-lg border border-border/50 p-2"
          >
            <div class="flex items-center gap-2 text-xs">
              <span class="font-medium">{{ run.workflow_name }}</span>
              <span class="text-muted-foreground">
                step {{ run.chain_position + 1 }}/{{ run.chain_length }}
              </span>
              <div class="ml-auto flex items-center gap-1.5">
                <button
                  class="hidden items-center gap-1 rounded px-1.5 py-0.5 text-muted-foreground hover:text-foreground group-hover:inline-flex"
                  :data-testid="`run-copy-${run.id}`"
                  @click.stop="copyRun(run)"
                >
                  <Check
                    v-if="copiedRunId === run.id"
                    class="h-3 w-3 text-emerald-500"
                  />
                  <Copy
                    v-else
                    class="h-3 w-3"
                  />
                  {{ copiedRunId === run.id ? "Copied" : "Copy" }}
                </button>
                <span
                  class="rounded-full px-2 py-0.5 font-medium"
                  :class="{
                    'bg-emerald-500/15 text-emerald-500': run.status === 'success',
                    'bg-red-500/15 text-red-500': run.status === 'failed',
                    'bg-amber-500/15 text-amber-500':
                      run.status === 'running' || run.status === 'pending',
                    'bg-muted text-muted-foreground':
                      run.status === 'skipped' || run.status === 'cancelled',
                  }"
                >
                  {{ run.status }}
                </span>
              </div>
            </div>
            <p class="mt-1 text-[11px] text-muted-foreground">
              {{ formatTime(run.started_at) }}
              <template v-if="run.finished_at">
                · {{ formatTime(run.finished_at) }}
              </template>
            </p>
            <p
              v-if="run.error"
              class="mt-1 text-xs text-red-500"
            >
              {{ run.error }}
            </p>
            <pre
              v-if="Object.keys(run.output).length"
              class="mt-1 max-h-40 overflow-auto rounded bg-muted/50 p-2 text-xs"
            >{{ JSON.stringify(run.output, null, 2) }}</pre>
          </div>
          <p
            v-if="!detail.runs.length"
            class="text-xs text-muted-foreground"
          >
            No runs yet. Move the card into a column with workflows to start one.
          </p>
        </div>
      </section>
    </div>
  </Dialog>
</template>

<style scoped>
.board-activity-md {
  max-width: 100%;
  overflow-wrap: break-word;
  word-wrap: break-word;
  word-break: break-word;
}

.board-activity-md :deep(p) {
  margin: 0 0 0.4rem;
  white-space: pre-wrap;
  overflow-wrap: break-word;
  word-wrap: break-word;
  word-break: break-word;
}

.board-activity-md :deep(p:last-child) {
  margin-bottom: 0;
}

.board-activity-md :deep(h1),
.board-activity-md :deep(h2),
.board-activity-md :deep(h3) {
  margin: 0.4rem 0 0.25rem;
  font-size: 0.875rem;
  font-weight: 600;
  overflow-wrap: break-word;
  word-wrap: break-word;
  word-break: break-word;
}

.board-activity-md :deep(ul),
.board-activity-md :deep(ol) {
  margin: 0 0 0.4rem;
  padding-left: 1.35rem;
}

.board-activity-md :deep(ul) {
  list-style: disc;
}

.board-activity-md :deep(ol) {
  list-style: decimal;
}

.board-activity-md :deep(li) {
  margin: 0.1rem 0;
  overflow-wrap: break-word;
  word-wrap: break-word;
  word-break: break-word;
}

.board-activity-md :deep(li::marker) {
  color: hsl(var(--foreground));
  font-weight: 700;
}

.board-activity-md :deep(strong) {
  font-weight: 600;
}

.board-activity-md :deep(a) {
  color: hsl(var(--primary));
  text-decoration: underline;
  overflow-wrap: break-word;
  word-wrap: break-word;
  word-break: break-word;
  max-width: 100%;
}

.board-activity-md :deep(code) {
  border-radius: 0.25rem;
  background: hsl(var(--muted));
  padding: 0.05rem 0.25rem;
  font-size: 0.78rem;
  overflow-wrap: break-word;
  word-wrap: break-word;
  word-break: break-word;
}

.board-activity-md :deep(pre) {
  overflow-x: auto;
  border-radius: 0.375rem;
  background: hsl(var(--muted));
  padding: 0.5rem;
  max-width: 100%;
}

.board-activity-md :deep(pre code) {
  background: transparent;
  padding: 0;
  white-space: pre-wrap;
  overflow-wrap: break-word;
  word-wrap: break-word;
  word-break: break-word;
}
</style>
