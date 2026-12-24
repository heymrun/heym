<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { Copy, ExternalLink } from "lucide-vue-next";

import type { HITLDecisionPayload, HITLReview } from "@/types/workflow";
import ReviewAnswerForm from "@/components/Reviews/ReviewAnswerForm.vue";
import ReviewHistoryList from "@/components/Reviews/ReviewHistoryList.vue";
import Button from "@/components/ui/Button.vue";
import { responseDetail } from "@/lib/responseDetail";
import { reviewTokenOf, withoutRepeats, type PendingReview } from "@/lib/reviewHistory";
import { reviewLead } from "@/lib/reviewQuestion";
import { hitlApi } from "@/services/api";

/** A step of the shown run that waits for a person, who can answer right here. */
const props = defineProps<{ pending: PendingReview }>();

const emit = defineEmits<{
  (e: "decided"): void;
  (e: "copy", text: string): void;
}>();

const review = ref<HITLReview | null>(null);
const sending = ref(false);
const sent = ref(false);
const error = ref("");

const lead = computed(() =>
  review.value
    ? reviewLead(review.value.question, review.value.summary, review.value.original_draft_text)
    : props.pending.summary,
);
const text = computed(() =>
  withoutRepeats(review.value?.original_draft_text ?? props.pending.draft, lead.value),
);

function openPage(): void {
  window.open(props.pending.reviewUrl, "_blank", "noopener");
}

async function load(): Promise<void> {
  const token = reviewTokenOf(props.pending.reviewUrl);
  if (!token) {
    error.value = "Review link is not available yet.";
    return;
  }
  try {
    review.value = await hitlApi.get(token);
  } catch (failure: unknown) {
    // Answered elsewhere, over, or for other people to decide: the server says which.
    error.value = responseDetail(failure) ?? "The review could not be loaded. Open the review page.";
  }
}

async function decide(decision: HITLDecisionPayload): Promise<void> {
  const token = reviewTokenOf(props.pending.reviewUrl);
  if (!token || sending.value) return;
  sending.value = true;
  error.value = "";
  try {
    await hitlApi.decide(token, decision);
    sent.value = true;
    localStorage.setItem(
      "heym-hitl-resolution",
      JSON.stringify({ requestId: props.pending.requestId, at: Date.now() }),
    );
    emit("decided");
  } catch (failure: unknown) {
    error.value = responseDetail(failure) ?? "Failed to submit human review decision.";
  } finally {
    sending.value = false;
  }
}

onMounted(load);
</script>

<template>
  <div
    class="rounded border border-amber-500/30 bg-amber-500/10 p-3 text-xs"
    data-testid="pending-review"
  >
    <div class="font-medium text-amber-700 dark:text-amber-300">
      Waiting for human review
    </div>
    <div
      v-if="lead"
      class="mt-1 whitespace-pre-wrap break-words text-foreground"
    >
      {{ lead }}
    </div>
    <div
      v-if="text"
      class="mt-2 max-h-40 overflow-y-auto whitespace-pre-wrap break-words text-muted-foreground"
    >
      {{ text }}
    </div>
    <div class="mt-3 flex flex-wrap gap-2">
      <Button
        v-if="pending.shareMarkdown"
        variant="outline"
        size="sm"
        class="gap-1"
        @click="emit('copy', pending.shareMarkdown)"
      >
        <Copy class="h-3.5 w-3.5" />
        Copy Share Text
      </Button>
      <Button
        variant="outline"
        size="sm"
        class="gap-1"
        @click="emit('copy', pending.reviewUrl)"
      >
        <Copy class="h-3.5 w-3.5" />
        Copy Review Link
      </Button>
      <Button
        variant="secondary"
        size="sm"
        class="gap-1"
        @click="openPage"
      >
        <ExternalLink class="h-3.5 w-3.5" />
        Open Review Page
      </Button>
    </div>
    <div class="mt-3 border-t border-amber-500/20 pt-3">
      <p
        v-if="sent"
        class="text-muted-foreground"
        role="status"
      >
        Decision submitted. Waiting for the workflow to resume...
      </p>
      <ReviewAnswerForm
        v-else-if="review"
        :question="review.question"
        :draft="review.original_draft_text"
        :sending="sending"
        :error="error"
        @answer="decide"
      />
      <p
        v-else
        class="text-muted-foreground"
        role="status"
      >
        {{ error || "Loading review..." }}
      </p>
    </div>
    <ReviewHistoryList
      v-if="pending.history.length > 0"
      class="mt-3"
      title="Previous Human Review Decisions"
      :entries="pending.history"
    />
  </div>
</template>
