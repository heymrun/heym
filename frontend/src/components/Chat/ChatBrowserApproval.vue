<script setup lang="ts">
import { computed, nextTick, ref, useId, watch } from "vue";
import { Check, Loader2, PenLine, Send, X } from "lucide-vue-next";

import type { BrowserDecision, BrowserQuestion } from "@/types/chat";
import ChatBrowserInput from "@/components/Chat/ChatBrowserInput.vue";
import { questionSite } from "@/lib/chatBrowser";
import { responseDetail } from "@/lib/responseDetail";

/**
 * What a paused browser is about to do, and what its user decides about it: send a form, press a button
 * in an account, or use a tool the website offers. The browser stays on the page meanwhile, so an
 * approval does exactly this. A question for the user's own input is `ChatBrowserInput`.
 */
interface Props {
  runId: string;
  question: BrowserQuestion;
  /** Only the person whose message started the browser can answer. */
  canDecide?: boolean;
  decide?: (decision: BrowserDecision) => Promise<void>;
}

const props = defineProps<Props>();

const note = ref("");
const changing = ref(false);
const sending = ref<BrowserDecision["kind"] | null>(null);
const error = ref("");
const noteField = ref<HTMLTextAreaElement | null>(null);
const noteId = useId();

const site = computed((): string => questionSite(props.question));
/** How each kind of step is asked about. */
const WORDS = {
  form: {
    ask: (_button: string): string => "Send this",
    place: "to",
    label: "Approve the form before it is sent",
    fields: "What will be sent",
    again: "it is sent",
    nothing: "Nothing was sent.",
    approve: "Approve and send",
    decline: "Don't send",
    icon: Send,
  },
  // In the user's account, such as Delete or Buy: it holds no form to show.
  button: {
    ask: (button: string): string => `Press “${button}”`,
    place: "on",
    label: "Approve the button before it is pressed",
    fields: "",
    again: "the button is pressed",
    nothing: "The button was not pressed.",
    approve: "Approve",
    decline: "Don't press",
    icon: Check,
  },
  tool: {
    ask: (button: string): string => `Use “${button}”`,
    place: "on",
    label: "Approve the website's tool before it is used",
    fields: "What the tool gets",
    again: "the tool is used",
    nothing: "The tool was not used.",
    approve: "Approve",
    decline: "Don't use it",
    icon: Check,
  },
};
const kind = computed((): keyof typeof WORDS => {
  if (props.question.tool) return "tool";
  return props.question.fields.length === 0 && props.question.button !== "" ? "button" : "form";
});
const words = computed(() => WORDS[kind.value]);
const title = computed((): string => {
  const place = site.value ? ` ${words.value.place} ${site.value}` : "";
  return `${words.value.ask(props.question.button)}${place}?`;
});
const settled = computed(() => {
  const nothing = words.value.nothing;
  switch (props.question.status) {
    case "approved":
      return { icon: Check, text: props.question.auto ? "Approved automatically" : "Approved" };
    case "changed":
      return { icon: PenLine, text: `Changes requested. You will be asked again before ${words.value.again}.` };
    case "declined":
      return { icon: X, text: `Not approved. ${nothing}` };
    case "expired":
      return { icon: X, text: `Nobody answered in time. ${nothing}` };
    default:
      return null;
  }
});

watch(
  () => props.question.id,
  () => {
    note.value = "";
    changing.value = false;
    sending.value = null;
    error.value = "";
  },
);

async function answer(kind: BrowserDecision["kind"]): Promise<void> {
  const text = kind === "changed" ? note.value.trim() : "";
  if (sending.value || !props.decide || (kind === "changed" && !text)) return;
  const questionId = props.question.id;
  sending.value = kind;
  error.value = "";
  try {
    // The buttons stay off until the browser reports the answer.
    await props.decide({ runId: props.runId, questionId, kind, note: text });
  } catch (failure) {
    if (props.question.id !== questionId) return;
    sending.value = null;
    error.value = responseDetail(failure) ?? "Your answer could not be sent. Try again.";
  }
}

async function startChange(): Promise<void> {
  changing.value = true;
  await nextTick();
  noteField.value?.focus();
  noteField.value?.form?.scrollIntoView({ block: "nearest" });
}

const buttonClass =
  "inline-flex h-8 items-center justify-center gap-1.5 rounded-full px-3.5 text-xs font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-50";
// Work's dark `primary` is violet text, so filled buttons have a color of their own there.
const filledClass =
  "bg-primary text-primary-foreground hover:bg-primary/90 dark:bg-primary-solid dark:text-primary-solid-foreground dark:hover:bg-primary-solid/90";
const outlineClass = "border border-border bg-card text-foreground hover:bg-accent";
</script>

<template>
  <ChatBrowserInput
    v-if="question.kind === 'input'"
    :run-id="runId"
    :question="question"
    :can-decide="canDecide"
    :decide="decide"
  />
  <p
    v-else-if="settled"
    class="flex items-center gap-2 px-3 py-2 text-xs text-muted-foreground"
    role="status"
    data-testid="chat-browser-approval-settled"
  >
    <component
      :is="settled.icon"
      class="h-3.5 w-3.5 shrink-0"
    />
    {{ settled.text }}
  </p>
  <section
    v-else
    class="flex flex-col gap-3 px-3 py-3 text-xs text-foreground"
    :aria-label="words.label"
    data-testid="chat-browser-approval"
  >
    <div role="status">
      <h3 class="text-sm font-medium">
        {{ title }}
      </h3>
      <p class="mt-0.5 text-muted-foreground">
        {{ canDecide
          ? "The browser is paused on this page and goes on with your answer. It waits up to 10 minutes."
          : "The browser is paused until the person who asked for this decides." }}
      </p>
    </div>
    <dl
      v-if="question.fields.length > 0"
      class="grid max-h-72 grid-cols-[fit-content(40%)_minmax(0,1fr)] gap-x-4 divide-y divide-border overflow-y-auto rounded-md border border-border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      tabindex="0"
      :aria-label="words.fields"
    >
      <div
        v-for="(field, index) in question.fields"
        :key="index"
        class="col-span-2 grid min-w-0 grid-cols-subgrid px-2.5 py-1.5"
      >
        <dt class="min-w-0 break-words text-muted-foreground">
          {{ field.name || "Choice" }}
        </dt>
        <dd class="min-w-0 whitespace-pre-wrap break-words">
          {{ field.value }}
        </dd>
      </div>
    </dl>
    <p
      v-if="kind === 'tool'"
      class="text-muted-foreground"
    >
      This is a tool the website itself offers to AI agents. It can change something there.
    </p>
    <p
      v-else-if="kind === 'form' && question.button"
      class="text-muted-foreground"
    >
      If you approve, the browser presses <span class="font-medium text-foreground">“{{ question.button }}”</span>.
    </p>
    <template v-if="canDecide && decide">
      <form
        v-if="changing"
        data-heym-inline-edit
        class="flex scroll-mb-4 flex-col gap-2"
        @submit.prevent="answer('changed')"
      >
        <label
          :for="noteId"
          class="font-medium"
        >What should change?</label>
        <textarea
          :id="noteId"
          ref="noteField"
          v-model="note"
          rows="2"
          maxlength="2000"
          class="w-full resize-y rounded-md border border-border bg-background px-2.5 py-1.5 text-base focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:text-xs"
          placeholder="For example: choose 15:00 instead"
          :disabled="sending !== null"
          @keydown.enter.exact.prevent="answer('changed')"
          @keydown.esc.stop.prevent="changing = false"
        />
        <div class="flex flex-wrap gap-2">
          <button
            type="submit"
            :class="[buttonClass, filledClass]"
            :disabled="sending !== null || !note.trim()"
          >
            <Loader2
              v-if="sending"
              class="h-3.5 w-3.5 animate-spin motion-reduce:animate-none"
            />
            Send changes
          </button>
          <button
            type="button"
            :class="[buttonClass, outlineClass]"
            :disabled="sending !== null"
            @click="changing = false"
          >
            Back
          </button>
        </div>
      </form>
      <div
        v-else
        class="flex flex-wrap gap-2"
      >
        <button
          type="button"
          :class="[buttonClass, filledClass]"
          :disabled="sending !== null"
          @click="answer('approved')"
        >
          <Loader2
            v-if="sending === 'approved'"
            class="h-3.5 w-3.5 animate-spin motion-reduce:animate-none"
          />
          <component
            :is="words.icon"
            v-else
            class="h-3.5 w-3.5"
          />
          {{ words.approve }}
        </button>
        <button
          type="button"
          :class="[buttonClass, outlineClass]"
          :disabled="sending !== null"
          @click="startChange"
        >
          Request changes
        </button>
        <button
          type="button"
          :class="[buttonClass, outlineClass]"
          :disabled="sending !== null"
          @click="answer('declined')"
        >
          {{ words.decline }}
        </button>
      </div>
      <p
        v-if="error"
        class="text-destructive"
        role="alert"
      >
        {{ error }}
      </p>
    </template>
  </section>
</template>
