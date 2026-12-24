<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import { useRoute } from "vue-router";
import { CheckCircle2, Clock3, Loader2, LogIn, RefreshCcw, ShieldAlert, XCircle } from "lucide-vue-next";

import type { HITLDecisionPayload, HITLReview } from "@/types/workflow";
import ReviewAnswerForm from "@/components/Reviews/ReviewAnswerForm.vue";
import ReviewText from "@/components/Reviews/ReviewText.vue";
import Button from "@/components/ui/Button.vue";
import { DRAFT_QUESTION, reviewLead } from "@/lib/reviewQuestion";
import { hitlApi } from "@/services/api";

const DONE: Record<HITLDecisionPayload["action"], string> = {
  accept: "Approved",
  edit: "Approved with your changes",
  changes: "Sent back for changes",
  refuse: "Rejected",
  answer: "Answer sent",
};

const route = useRoute();
const token = computed(() => String(route.params.token || ""));

const review = ref<HITLReview | null>(null);
const isLoading = ref(true);
const isSubmitting = ref(false);
const error = ref("");
const needsSignIn = ref(false);
/** The reviewer's own version while they write it, and after they sent it. */
const correction = ref<string | null>(null);
const successMessage = ref("");
const closeCountdown = ref<number | null>(null);
let closeTimer: number | null = null;
let countdownTimer: number | null = null;

const isPending = computed(() => review.value?.status === "pending");
const question = computed(() => review.value?.question ?? DRAFT_QUESTION);
const title = computed(() => {
  if (review.value) return review.value.workflow_name;
  return isLoading.value ? "Loading review..." : "Review";
});

const draft = computed(() => review.value?.original_draft_text ?? "");
const lead = computed(() => reviewLead(question.value, review.value?.summary ?? "", draft.value));
const textLabel = computed(() => {
  if (correction.value !== null) return isPending.value ? "Preview" : "Your version";
  return question.value.message === draft.value ? "Question" : "Text";
});

function clearCloseTimers(): void {
  if (closeTimer !== null) {
    window.clearTimeout(closeTimer);
    closeTimer = null;
  }
  if (countdownTimer !== null) {
    window.clearInterval(countdownTimer);
    countdownTimer = null;
  }
}

function attemptCloseTab(): void {
  window.close();
  window.setTimeout(() => {
    window.open("", "_self");
    window.close();
  }, 120);
}

function startCloseCountdown(message: string): void {
  clearCloseTimers();
  successMessage.value = message;
  closeCountdown.value = 3;
  countdownTimer = window.setInterval(() => {
    if (closeCountdown.value === null || closeCountdown.value <= 1) {
      if (countdownTimer !== null) {
        window.clearInterval(countdownTimer);
        countdownTimer = null;
      }
      closeCountdown.value = 0;
      return;
    }
    closeCountdown.value -= 1;
  }, 1000);
  closeTimer = window.setTimeout(() => {
    attemptCloseTab();
  }, 3000);
}

function failure(err: unknown, fallback: string): { status?: number; text: string } {
  const { response } = err as { response?: { status?: number; data?: { detail?: unknown } } };
  const detail = response?.data?.detail;
  return { status: response?.status, text: typeof detail === "string" && detail ? detail : fallback };
}

async function loadReview(): Promise<void> {
  isLoading.value = true;
  error.value = "";
  needsSignIn.value = false;
  try {
    review.value = await hitlApi.get(token.value);
  } catch (err) {
    const { status, text } = failure(err, "Failed to load review request.");
    error.value = status === 404 ? "Review request not found." : text;
    needsSignIn.value = status === 401;
  } finally {
    isLoading.value = false;
  }
}

async function submitDecision(decision: HITLDecisionPayload): Promise<void> {
  if (!review.value || !isPending.value || isSubmitting.value) return;
  isSubmitting.value = true;
  error.value = "";
  try {
    await hitlApi.decide(token.value, decision);
    correction.value = decision.edited_text ?? null;
    review.value = { ...review.value, status: "resolved" };
    localStorage.setItem(
      "heym-hitl-resolution",
      JSON.stringify({
        requestId: review.value.request_id,
        at: Date.now(),
      }),
    );
    const done =
      decision.action === "refuse" && question.value.kind !== "approval"
        ? DONE.answer
        : DONE[decision.action];
    startCloseCountdown(`${done}. This tab will close automatically.`);
  } catch (err) {
    const { status, text } = failure(err, "Failed to submit decision.");
    error.value = text;
    // Somebody else answered, or the time is over: there is nothing left to decide here.
    if (status === 409 || status === 410) review.value = null;
  } finally {
    isSubmitting.value = false;
  }
}

onMounted(loadReview);
onUnmounted(() => {
  clearCloseTimers();
});
</script>

<template>
  <div class="min-h-screen bg-muted/20 text-foreground">
    <main class="mx-auto max-w-4xl px-4 py-10 sm:px-6">
      <div class="rounded-3xl border border-border/60 bg-background/92 shadow-2xl backdrop-blur">
        <div class="border-b border-border/60 px-6 py-5 sm:px-8">
          <div class="flex flex-wrap items-center gap-3">
            <span class="inline-flex items-center gap-2 rounded-full border border-border/70 bg-muted/50 px-3 py-1 text-xs font-medium uppercase tracking-[0.18em] text-muted-foreground">
              <Clock3 class="h-3.5 w-3.5" />
              Human Review
            </span>
            <span
              v-if="review"
              class="inline-flex items-center gap-2 rounded-full px-3 py-1 text-xs font-medium"
              :class="isPending ? 'bg-amber-500/15 text-amber-600 dark:text-amber-300' : review.status === 'resolved' ? 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-300' : 'bg-destructive/10 text-destructive'"
            >
              <CheckCircle2
                v-if="review.status === 'resolved'"
                class="h-3.5 w-3.5"
              />
              <ShieldAlert
                v-else-if="review.status === 'expired'"
                class="h-3.5 w-3.5"
              />
              <Clock3
                v-else
                class="h-3.5 w-3.5"
              />
              {{ review.status }}
            </span>
          </div>
          <h1 class="mt-4 text-2xl font-semibold tracking-tight sm:text-3xl">
            {{ title }}
          </h1>
          <p
            v-if="isPending"
            class="mt-2 text-sm text-muted-foreground"
          >
            {{ review?.agent_label || "Agent" }} is waiting for a decision before the workflow continues.
          </p>
        </div>

        <div
          v-if="isLoading"
          class="flex items-center justify-center gap-3 px-6 py-16 text-muted-foreground"
        >
          <Loader2 class="h-5 w-5 animate-spin" />
          Loading review request...
        </div>

        <div
          v-else-if="!review"
          class="space-y-4 px-6 py-12 sm:px-8"
        >
          <div
            class="flex items-center gap-3 text-destructive"
            role="alert"
          >
            <XCircle class="h-5 w-5" />
            <span class="text-sm font-medium">{{ error }}</span>
          </div>
          <RouterLink
            v-if="needsSignIn"
            :to="{ name: 'login', query: { redirect: route.fullPath } }"
            class="inline-flex h-11 items-center gap-2 rounded-xl bg-primary px-5 text-sm font-medium text-primary-foreground hover:bg-primary/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring md:h-10"
          >
            <LogIn class="h-4 w-4" />
            Sign in
          </RouterLink>
          <Button
            v-else
            variant="outline"
            class="gap-2"
            @click="loadReview"
          >
            <RefreshCcw class="h-4 w-4" />
            Retry
          </Button>
        </div>

        <div
          v-else
          class="space-y-6 px-6 py-6 sm:px-8"
        >
          <div
            v-if="successMessage"
            class="rounded-2xl border border-emerald-500/20 bg-emerald-500/5 px-4 py-3 text-sm text-emerald-700 dark:text-emerald-300"
            role="status"
          >
            <div class="flex items-center gap-2 font-medium">
              <CheckCircle2 class="h-4 w-4" />
              {{ successMessage }}
            </div>
            <p
              v-if="closeCountdown !== null"
              class="mt-1 text-xs text-emerald-700/80 dark:text-emerald-300/80"
            >
              Closing in {{ closeCountdown }} second<span v-if="closeCountdown !== 1">s</span>.
            </p>
          </div>

          <ReviewText
            v-if="lead"
            :label="question.message ? 'Question' : 'Summary'"
            :text="lead"
          />
          <ReviewText
            :label="textLabel"
            :text="correction ?? draft"
          />

          <ReviewAnswerForm
            v-if="isPending"
            roomy
            :question="question"
            :draft="draft"
            :sending="isSubmitting"
            :error="error"
            @answer="submitDecision"
            @correcting="correction = $event"
          />
        </div>
      </div>
    </main>
  </div>
</template>
