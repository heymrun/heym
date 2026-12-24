<script setup lang="ts">
import { computed, ref, useId, watch } from "vue";
import { Check, Eye, EyeOff, Loader2, Lock, X } from "lucide-vue-next";

import type { BrowserDecision, BrowserQuestion } from "@/types/chat";
import { questionSite } from "@/lib/chatBrowser";
import { responseDetail } from "@/lib/responseDetail";

/**
 * What a paused browser needs from its user: a password or a code for the page, or something they do
 * elsewhere. What they type goes to the decision route only and is dropped here once it is sent.
 */
interface Props {
  runId: string;
  question: BrowserQuestion;
  /** Only the person whose message started the browser can answer. */
  canDecide?: boolean;
  decide?: (decision: BrowserDecision) => Promise<void>;
}

const props = defineProps<Props>();

const values = ref<string[]>([]);
const shown = ref<boolean[]>([]);
const sending = ref<BrowserDecision["kind"] | null>(null);
const error = ref("");
const fieldId = useId();

const site = computed((): string => questionSite(props.question));
const inputs = computed(() => props.question.inputs);
const secret = computed((): boolean => inputs.value.some((input) => input.secret !== ""));
const title = computed((): string => {
  if (inputs.value.length === 0) return "The browser waits for you";
  return site.value ? `Fill this in on ${site.value}` : "Fill this in";
});
const ready = computed((): boolean => inputs.value.length === 0 || values.value.some((value) => value !== ""));
const settled = computed(() => {
  switch (props.question.status) {
    case "filled":
      return { icon: Check, text: inputs.value.length > 0 ? "Filled in. The browser goes on." : "Done. The browser goes on." };
    case "declined":
      return { icon: X, text: "Skipped. The browser goes on without it." };
    case "expired":
      return { icon: X, text: "Nobody answered in time." };
    default:
      return null;
  }
});

function clear(): void {
  values.value = inputs.value.map(() => "");
  shown.value = inputs.value.map(() => false);
}

watch(
  () => [props.question.id, props.question.status],
  () => {
    clear();
    sending.value = null;
    error.value = "";
  },
  { immediate: true },
);

async function answer(kind: "filled" | "declined"): Promise<void> {
  if (sending.value || !props.decide || (kind === "filled" && !ready.value)) return;
  const questionId = props.question.id;
  sending.value = kind;
  error.value = "";
  try {
    // The buttons stay off until the browser reports the answer.
    await props.decide({
      runId: props.runId,
      questionId,
      kind,
      note: "",
      ...(kind === "filled" && inputs.value.length > 0 ? { values: [...values.value] } : {}),
    });
    clear();
  } catch (failure) {
    if (props.question.id !== questionId) return;
    sending.value = null;
    error.value = responseDetail(failure) ?? "Your answer could not be sent. Try again.";
  }
}

const buttonClass =
  "inline-flex h-8 items-center justify-center gap-1.5 rounded-full px-3.5 text-xs font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-50";
// Work's dark `primary` is violet text, so filled buttons have a color of their own there.
const filledClass =
  "bg-primary text-primary-foreground hover:bg-primary/90 dark:bg-primary-solid dark:text-primary-solid-foreground dark:hover:bg-primary-solid/90";
</script>

<template>
  <p
    v-if="settled"
    class="flex items-center gap-2 px-3 py-2 text-xs text-muted-foreground"
    role="status"
    data-testid="chat-browser-input-settled"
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
    aria-label="What the browser needs from you"
    data-testid="chat-browser-input"
  >
    <div role="status">
      <h3 class="break-words text-sm font-medium">
        {{ title }}
      </h3>
      <p
        v-if="question.message"
        class="mt-0.5 break-words"
      >
        {{ question.message }}
      </p>
      <p class="mt-0.5 text-muted-foreground">
        {{ canDecide
          ? "The browser is paused and goes on when you are done. It waits up to 10 minutes."
          : "The browser is paused until the person who asked for this is done." }}
      </p>
    </div>
    <form
      v-if="canDecide && decide"
      class="flex flex-col gap-3"
      autocomplete="off"
      @submit.prevent="answer('filled')"
    >
      <div
        v-for="(input, index) in inputs"
        :key="index"
        class="flex flex-col gap-1"
      >
        <label
          :for="`${fieldId}-${index}`"
          class="break-words font-medium"
        >{{ input.name || "Value" }}</label>
        <div class="relative">
          <!-- `one-time-code` keeps the browser from saving another site's password for this one. -->
          <input
            :id="`${fieldId}-${index}`"
            v-model="values[index]"
            :type="input.secret === 'password' && !shown[index] ? 'password' : 'text'"
            maxlength="1000"
            :autocomplete="input.secret ? 'one-time-code' : 'off'"
            autocapitalize="off"
            autocorrect="off"
            spellcheck="false"
            data-1p-ignore
            data-lpignore="true"
            class="h-9 w-full rounded-md border border-border bg-background px-2.5 text-base focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50 sm:text-sm"
            :class="{ 'pr-9': input.secret === 'password' }"
            :disabled="sending !== null"
          >
          <button
            v-if="input.secret === 'password'"
            type="button"
            class="absolute inset-y-0 right-0 flex w-9 items-center justify-center rounded-md text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            :aria-label="shown[index] ? 'Hide the password' : 'Show the password'"
            :aria-pressed="shown[index]"
            @click="shown[index] = !shown[index]"
          >
            <component
              :is="shown[index] ? EyeOff : Eye"
              class="h-3.5 w-3.5"
            />
          </button>
        </div>
      </div>
      <p
        v-if="secret"
        class="flex items-start gap-1.5 text-muted-foreground"
      >
        <Lock class="mt-0.5 h-3 w-3 shrink-0" />
        <span>It goes straight into this page. The AI never sees passwords, codes or card details.</span>
      </p>
      <p
        v-if="question.button"
        class="text-muted-foreground"
      >
        The browser then presses <span class="font-medium text-foreground">“{{ question.button }}”</span>.
        <template v-if="question.fields.length > 0">
          This is sent as well:
        </template>
      </p>
      <dl
        v-if="question.fields.length > 0"
        class="grid max-h-40 grid-cols-[fit-content(40%)_minmax(0,1fr)] gap-x-4 divide-y divide-border overflow-y-auto rounded-md border border-border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        tabindex="0"
        aria-label="What the form holds already"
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
      <div class="flex flex-wrap gap-2">
        <button
          type="submit"
          :class="[buttonClass, filledClass]"
          :disabled="sending !== null || !ready"
        >
          <Loader2
            v-if="sending === 'filled'"
            class="h-3.5 w-3.5 animate-spin motion-reduce:animate-none"
          />
          <Check
            v-else
            class="h-3.5 w-3.5"
          />
          {{ inputs.length > 0 ? "Fill in and continue" : "Done, continue" }}
        </button>
        <button
          type="button"
          :class="[buttonClass, 'border border-border bg-card text-foreground hover:bg-accent']"
          :disabled="sending !== null"
          @click="answer('declined')"
        >
          Skip
        </button>
      </div>
      <p
        v-if="error"
        class="text-destructive"
        role="alert"
      >
        {{ error }}
      </p>
    </form>
  </section>
</template>
