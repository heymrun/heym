<script setup lang="ts">
import { computed, inject, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { ChevronLeft, ChevronRight, ExternalLink } from "lucide-vue-next";

import type { HitlFilter, HitlWidgetItem } from "@/types/dashboard";
import type { HITLDecisionPayload } from "@/types/workflow";
import { setHitlHistoryTargetKey } from "@/components/Dashboards/hitlHistory";
import ReviewAnswerForm from "@/components/Reviews/ReviewAnswerForm.vue";
import Button from "@/components/ui/Button.vue";
import { renderChartMarkdown } from "@/lib/markdown";
import { responseDetail } from "@/lib/responseDetail";
import { DRAFT_QUESTION, decidersText, reviewLead } from "@/lib/reviewQuestion";
import { hitlPortKey, usePort } from "@/ports";

const props = withDefaults(
  defineProps<{
    seedItems?: HitlWidgetItem[];
    seedTotal?: number;
    /** Only reviews from these workflows and steps; none shows every review. */
    sources?: readonly HitlFilter[];
  }>(),
  { seedItems: undefined, seedTotal: undefined, sources: () => [] },
);

const CONTROLS = "button, textarea, input, select, label";

const hitl = usePort(hitlPortKey);
const reportHistoryTarget = inject(setHitlHistoryTargetKey, null);
const preview = computed(() => props.seedItems !== undefined);
const items = ref<HitlWidgetItem[]>(props.seedItems ?? []);
const pendingTotal = ref(props.seedTotal ?? props.seedItems?.length ?? 0);
const index = ref(0);
const loading = ref(false);
const loadError = ref("");
const actionError = ref("");
const submitting = ref(false);
const correcting = ref(false);
const dragStartX = ref<number | null>(null);
const current = computed(() => items.value[index.value] ?? null);
const question = computed(() => current.value?.question ?? DRAFT_QUESTION);
const lead = computed(() =>
  current.value ? reviewLead(question.value, current.value.summary, current.value.text) : "",
);
const atStart = computed(() => index.value <= 0);
const atEnd = computed(() => items.value.length === 0 || index.value >= items.value.length - 1);
const positionLabel = computed(() => {
  if (items.value.length === 0) return `${pendingTotal.value} pending`;
  return `${index.value + 1}/${items.value.length} pending`;
});
const currentHtml = computed(() => renderChartMarkdown(current.value?.text ?? ""));
watch(
  () => props.seedItems,
  (next) => {
    if (next === undefined) return;
    items.value = next;
    pendingTotal.value = props.seedTotal ?? next.length;
    index.value = 0;
  },
);

function step(delta: number): void {
  const next = index.value + delta;
  if (next < 0 || next >= items.value.length) return;
  index.value = next;
}

function onKeydown(event: KeyboardEvent): void {
  if ((event.target as HTMLElement | null)?.closest("textarea, input, select")) return;
  if (event.key === "ArrowLeft") {
    event.preventDefault();
    step(-1);
  } else if (event.key === "ArrowRight") {
    event.preventDefault();
    step(1);
  }
}

function onPointerDown(event: PointerEvent): void {
  const target = event.target as HTMLElement | null;
  if (target?.closest(CONTROLS)) {
    dragStartX.value = null;
    return;
  }
  dragStartX.value = event.clientX;
}

function onPointerUp(event: PointerEvent): void {
  if (dragStartX.value === null) return;
  const delta = event.clientX - dragStartX.value;
  dragStartX.value = null;
  if (delta > 48) step(-1);
  else if (delta < -48) step(1);
}

function inboxError(error: unknown, fallback: string): string {
  return responseDetail(error) ?? fallback;
}

async function loadInbox(): Promise<void> {
  if (preview.value) return;
  loading.value = true;
  loadError.value = "";
  try {
    const inbox = await hitl.inbox(props.sources);
    items.value = inbox.items;
    pendingTotal.value = inbox.pending_total;
    if (index.value >= items.value.length) index.value = 0;
  } catch (error: unknown) {
    loadError.value = inboxError(error, "Failed to load pending reviews.");
  } finally {
    loading.value = false;
  }
}

function drop(id: string): void {
  items.value = items.value.filter((item) => item.id !== id);
  pendingTotal.value = Math.max(0, pendingTotal.value - 1);
  if (index.value >= items.value.length) index.value = Math.max(0, items.value.length - 1);
}
function openRun(): void {
  const item = current.value;
  if (!item?.workflow_id || preview.value) return;
  hitl.openRun({
    workflowId: item.workflow_id,
    executionId: item.execution_history_id || undefined,
  });
}
function publishHistoryTarget(): void {
  if (!reportHistoryTarget) return;
  const item = current.value;
  if (!item?.workflow_id || !item.execution_history_id || preview.value) {
    reportHistoryTarget(null);
    return;
  }
  reportHistoryTarget({ workflowId: item.workflow_id, executionId: item.execution_history_id });
}
watch(current, publishHistoryTarget);
watch(
  () => current.value?.id,
  () => {
    correcting.value = false;
    actionError.value = "";
  },
);
onBeforeUnmount(() => reportHistoryTarget?.(null));
async function decide(decision: HITLDecisionPayload): Promise<void> {
  const id = current.value?.id;
  if (!id || preview.value || submitting.value) return;
  submitting.value = true;
  actionError.value = "";
  try {
    await hitl.inboxDecide(id, decision);
    drop(id);
  } catch (error: unknown) {
    if (current.value?.id === id) actionError.value = inboxError(error, "Failed to submit the review.");
  } finally {
    submitting.value = false;
  }
}
watch(
  () => JSON.stringify(props.sources),
  () => {
    index.value = 0;
    void loadInbox();
  },
);
onMounted(() => {
  void loadInbox();
});
</script>

<template>
  <div
    class="flex h-full min-h-[140px] flex-col overflow-hidden"
    tabindex="0"
    @dblclick.stop
    @keydown="onKeydown"
    @pointerdown="onPointerDown"
    @pointerup="onPointerUp"
  >
    <div class="mb-2 flex items-center justify-between gap-2">
      <Button
        variant="ghost"
        size="icon"
        class="disabled:!opacity-25"
        aria-label="Previous review"
        :disabled="atStart"
        @click="step(-1)"
      >
        <ChevronLeft class="h-4 w-4" />
      </Button>
      <span class="text-xs font-medium tabular-nums text-muted-foreground">
        {{ positionLabel }}
      </span>
      <Button
        variant="ghost"
        size="icon"
        class="disabled:!opacity-25"
        aria-label="Next review"
        :disabled="atEnd"
        @click="step(1)"
      >
        <ChevronRight class="h-4 w-4" />
      </Button>
    </div>

    <div
      v-if="loading"
      class="flex flex-1 items-center justify-center text-sm text-muted-foreground"
    >
      Loading reviews…
    </div>
    <div
      v-else-if="loadError"
      class="flex flex-1 flex-col items-center justify-center gap-2 text-center text-sm text-destructive"
    >
      {{ loadError }}
      <Button
        variant="outline"
        size="sm"
        @click="loadInbox"
      >
        Retry
      </Button>
    </div>

    <div
      v-else-if="!current"
      class="flex flex-1 items-center justify-center text-sm text-muted-foreground"
    >
      No pending reviews
    </div>

    <div
      v-else
      class="flex min-h-0 flex-1 flex-col overflow-y-auto p-0.5"
    >
      <button
        type="button"
        class="mb-1 flex min-w-0 shrink-0 items-center gap-1.5 text-left text-sm font-medium text-foreground hover:text-primary disabled:pointer-events-none disabled:opacity-50"
        :disabled="preview || !current.workflow_id"
        @click="openRun"
      >
        <ExternalLink class="h-3.5 w-3.5 shrink-0" />
        <span class="truncate">
          {{ current.workflow_name }}
          <span class="font-normal text-muted-foreground">· {{ current.agent_label }}</span>
        </span>
      </button>
      <div
        v-if="!correcting"
        class="mt-1 text-sm text-foreground"
        :class="question.kind === 'form' ? 'shrink-0' : 'min-h-0 flex-1 overflow-auto'"
      >
        <p
          v-if="lead"
          class="mb-2 whitespace-pre-wrap break-words font-medium"
        >
          {{ lead }}
        </p>
        <!-- eslint-disable vue/no-v-html -->
        <div
          class="[&_:is(h1,h2,h3)]:text-base [&_:is(p,ul,ol)]:mb-2 [&_:is(ul,ol)]:pl-5 [&_a]:underline [&_ol]:list-decimal [&_pre]:overflow-x-auto [&_ul]:list-disc"
          v-html="currentHtml"
        />
        <!-- eslint-enable vue/no-v-html -->
      </div>
      <p
        v-if="current.can_decide === false"
        class="mt-2 shrink-0 text-xs text-muted-foreground"
      >
        {{ decidersText(current.deciders ?? []) }}
      </p>
      <ReviewAnswerForm
        v-else
        :key="current.id"
        class="mt-2"
        :class="correcting ? 'flex-1' : 'shrink-0'"
        :question="question"
        :draft="current.text"
        :sending="submitting"
        :preview="preview"
        :error="actionError"
        @answer="decide"
        @correcting="correcting = $event !== null"
      />
    </div>
  </div>
</template>
