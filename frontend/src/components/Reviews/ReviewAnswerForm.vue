<script setup lang="ts">
import { computed, nextTick, reactive, ref, useId } from "vue";
import { Check, Pencil } from "lucide-vue-next";

import type { ReviewQuestion } from "@/types/review";
import type { HITLDecisionPayload } from "@/types/workflow";
import ReviewButton from "@/components/Reviews/ReviewButton.vue";
import ReviewFields from "@/components/Reviews/ReviewFields.vue";
import { reviewInputClass } from "@/components/Reviews/reviewInput";

/**
 * The answer to what a waiting run asks: approve, send back, correct or reject a text, pick an
 * answer, or fill in a form. The review widget, the review page and the run panel show the
 * question and send what this hands them.
 */
interface Props {
  question: ReviewQuestion;
  /** The text the run goes on with after an approval. */
  draft?: string;
  sending?: boolean;
  error?: string;
  /** An example that nobody can answer. */
  preview?: boolean;
  /** Larger controls, and room for a reason with a rejection. */
  roomy?: boolean;
}

type Writing = "changes" | "edit" | "reject";

const props = withDefaults(defineProps<Props>(), { draft: "", error: "" });

const emit = defineEmits<{
  (e: "answer", decision: HITLDecisionPayload): void;
  /** The reviewer's version of the draft while they write it, null when they stop. */
  (e: "correcting", text: string | null): void;
}>();

const WRITING: Record<Writing, { label: string; hint: string; send: string }> = {
  changes: {
    label: "What should change?",
    hint: "For example: make it shorter and mention the deadline",
    send: "Send changes",
  },
  edit: { label: "Your version", hint: "", send: "Save and approve" },
  reject: { label: "Why? (optional)", hint: "", send: "Reject" },
};

const root = ref<HTMLElement | null>(null);
const writing = ref<Writing | null>(null);
const texts = reactive<Record<Writing, string>>({ changes: "", edit: props.draft, reject: "" });
const values = ref<Record<string, string>>({});
const pressed = ref("");
const textId = useId();
const locked = computed(() => props.sending || props.preview);
const unfinished = computed(() => {
  if (writing.value === null || writing.value === "reject") return false;
  const text = texts[writing.value].trim();
  return !text || (writing.value === "edit" && text === props.draft.trim());
});

function answer(button: string, decision: HITLDecisionPayload): void {
  if (locked.value) return;
  pressed.value = button;
  emit("answer", decision);
}

function busy(button: string): boolean {
  return props.sending && pressed.value === button;
}

function sendText(): void {
  if (writing.value === null || unfinished.value) return;
  const text = texts[writing.value].trim();
  if (writing.value === "changes") answer("text", { action: "changes", note: text });
  else if (writing.value === "edit") answer("text", { action: "edit", edited_text: text });
  else answer("text", { action: "refuse", refusal_reason: text || undefined });
}

async function write(what: Writing | null): Promise<void> {
  const from = writing.value;
  writing.value = what;
  emit("correcting", what === "edit" ? texts.edit : null);
  await nextTick();
  root.value?.querySelector<HTMLElement>(what ? "textarea" : `[data-opens="${from}"]`)?.focus();
}

function onText(event: Event): void {
  if (writing.value === null) return;
  texts[writing.value] = (event.target as HTMLTextAreaElement).value;
  if (writing.value === "edit") emit("correcting", texts.edit);
}
</script>

<template>
  <div
    ref="root"
    class="flex min-h-0 flex-col gap-2 text-foreground"
    :class="roomy ? 'text-sm' : 'text-xs'"
  >
    <div
      v-if="question.kind === 'choice'"
      class="flex flex-wrap gap-2"
    >
      <ReviewButton
        v-for="(option, index) in question.options"
        :key="index"
        :tone="option.style === 'primary' ? 'filled' : option.style === 'danger' ? 'danger' : 'outline'"
        :roomy="roomy"
        :busy="busy(option.value)"
        :disabled="locked"
        @click="answer(option.value, { action: 'answer', choice: option.value })"
      >
        {{ option.label }}
      </ReviewButton>
      <ReviewButton
        tone="quiet"
        :roomy="roomy"
        :disabled="locked"
        @click="answer('', { action: 'refuse' })"
      >
        None of these
      </ReviewButton>
    </div>

    <form
      v-else-if="question.kind === 'form'"
      class="flex flex-col gap-2"
      @submit.prevent="answer('send', { action: 'answer', values })"
    >
      <ReviewFields
        v-model="values"
        :fields="question.fields"
        :disabled="locked"
        :roomy="roomy"
      />
      <div class="flex flex-wrap gap-2">
        <ReviewButton
          type="submit"
          tone="filled"
          :roomy="roomy"
          :busy="busy('send')"
          :disabled="locked"
        >
          {{ question.submit_label || "Send answer" }}
        </ReviewButton>
        <ReviewButton
          :roomy="roomy"
          :disabled="locked"
          @click="answer('', { action: 'refuse' })"
        >
          I don't know
        </ReviewButton>
      </div>
    </form>

    <form
      v-else-if="writing"
      data-heym-inline-edit
      class="flex min-h-0 flex-1 flex-col gap-2"
      @submit.prevent="sendText"
    >
      <label
        :for="textId"
        class="font-medium"
      >{{ WRITING[writing].label }}</label>
      <textarea
        :id="textId"
        :value="texts[writing]"
        :rows="writing === 'edit' ? (roomy ? 14 : 4) : 2"
        :class="[reviewInputClass(roomy), writing === 'edit' ? 'min-h-0 flex-1' : 'resize-y']"
        :placeholder="WRITING[writing].hint"
        :disabled="locked"
        @input="onText"
        @keydown.esc.stop.prevent="write(null)"
      />
      <div class="flex shrink-0 flex-wrap gap-2">
        <ReviewButton
          type="submit"
          :tone="writing === 'reject' ? 'danger' : 'filled'"
          :roomy="roomy"
          :busy="busy('text')"
          :disabled="locked || unfinished"
        >
          {{ WRITING[writing].send }}
        </ReviewButton>
        <ReviewButton
          :roomy="roomy"
          :disabled="sending"
          @click="write(null)"
        >
          Back
        </ReviewButton>
      </div>
    </form>

    <div
      v-else
      class="flex flex-wrap gap-2"
    >
      <ReviewButton
        tone="filled"
        :roomy="roomy"
        :busy="busy('accept')"
        :disabled="locked"
        @click="answer('accept', { action: 'accept' })"
      >
        <template #icon>
          <Check class="h-3.5 w-3.5" />
        </template>
        Approve
      </ReviewButton>
      <ReviewButton
        v-if="question.can_request_changes"
        data-opens="changes"
        :roomy="roomy"
        :disabled="locked"
        @click="write('changes')"
      >
        Request changes
      </ReviewButton>
      <ReviewButton
        v-if="question.can_edit"
        data-opens="edit"
        :roomy="roomy"
        :disabled="locked"
        @click="write('edit')"
      >
        <template #icon>
          <Pencil class="h-3.5 w-3.5" />
        </template>
        Edit
      </ReviewButton>
      <ReviewButton
        tone="danger"
        data-opens="reject"
        :roomy="roomy"
        :busy="busy('refuse')"
        :disabled="locked"
        @click="roomy ? write('reject') : answer('refuse', { action: 'refuse' })"
      >
        Reject
      </ReviewButton>
    </div>

    <p
      v-if="error"
      class="text-destructive"
      role="alert"
    >
      {{ error }}
    </p>
  </div>
</template>
