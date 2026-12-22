<script setup lang="ts">
import { computed, ref } from "vue";
import { Eye, EyeOff } from "lucide-vue-next";

import BrowserCookieGuide from "@/components/Credentials/BrowserCookieGuide.vue";
import Input from "@/components/ui/Input.vue";
import Label from "@/components/ui/Label.vue";
import Textarea from "@/components/ui/Textarea.vue";
import { isWebsiteAddress, readCookieExport } from "@/lib/browserCookies";

/** A browser agent's two values: the website it works on and the cookies of the user's session there. */
const props = defineProps<{
  /** How many cookies are saved, while an existing agent is edited. */
  savedCookies?: string | null;
  editing?: boolean;
  disabled?: boolean;
}>();

const address = defineModel<string>("address", { required: true });
const cookies = defineModel<string>("cookies", { required: true });
const shown = ref(false);

const found = computed(() => readCookieExport(cookies.value, address.value));
const addressError = computed((): string =>
  address.value.trim() && !isWebsiteAddress(address.value) ? "Enter a website such as https://app.example.com, without a user name or password." : "",
);
const summary = computed((): string => {
  const { usable, skipped } = found.value;
  if (!usable) return "";
  const left = skipped ? ` ${skipped} without a name or a value ${skipped === 1 ? "is" : "are"} left out.` : "";
  return `${usable} ${usable === 1 ? "cookie" : "cookies"} ready.${left}`;
});
const placeholder = computed((): string =>
  props.editing ? "(leave empty to keep the saved cookies)" : '[{ "name": "session", "value": "...", "domain": ".example.com" }]',
);
</script>

<template>
  <div class="space-y-2">
    <Label for="cred-browser-address">Website address</Label>
    <Input
      id="cred-browser-address"
      v-model="address"
      placeholder="https://app.example.com"
      autocomplete="off"
      :disabled="disabled"
      :aria-invalid="addressError !== ''"
      aria-describedby="cred-browser-address-help"
    />
    <p
      id="cred-browser-address-help"
      class="text-xs"
      :class="addressError ? 'text-destructive' : 'text-muted-foreground'"
    >
      {{ addressError || "The browser agent opens this page, signed in as you." }}
    </p>
  </div>
  <details class="rounded-md border border-border px-3 py-2">
    <summary class="cursor-pointer rounded text-sm font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
      How do I get my cookies?
    </summary>
    <BrowserCookieGuide class="mt-2" />
  </details>
  <div class="space-y-2">
    <div class="flex items-center justify-between gap-2">
      <Label for="cred-browser-cookies">Session cookies</Label>
      <button
        v-if="cookies"
        type="button"
        class="inline-flex items-center gap-1 rounded px-1 py-0.5 text-xs text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        :aria-pressed="shown"
        @click="shown = !shown"
      >
        <component
          :is="shown ? EyeOff : Eye"
          class="h-3.5 w-3.5"
        />
        {{ shown ? "Hide" : "Show" }}
      </button>
    </div>
    <Textarea
      id="cred-browser-cookies"
      v-model="cookies"
      class="max-h-48 break-all font-mono text-xs"
      :style="cookies && !shown ? { '-webkit-text-security': 'disc' } : undefined"
      :rows="4"
      :placeholder="placeholder"
      :disabled="disabled"
      autocomplete="off"
      autocapitalize="off"
      spellcheck="false"
      data-1p-ignore
      aria-describedby="cred-browser-cookies-status"
    />
    <p
      id="cred-browser-cookies-status"
      class="text-xs"
      :class="found.error ? 'text-destructive' : 'text-muted-foreground'"
      role="status"
    >
      <template v-if="found.error">
        {{ found.error }}
      </template>
      <template v-else-if="summary">
        {{ summary }}
        <span
          v-if="!found.fitsSite"
          class="text-amber-700 dark:text-amber-300"
        >None of them is for this website, so the agent may start signed out.</span>
      </template>
      <template v-else-if="editing && savedCookies">
        {{ savedCookies }} {{ savedCookies === "1" ? "cookie is" : "cookies are" }} saved. Paste new ones when the website asks the agent to sign in.
      </template>
      <template v-else>
        Paste the copied cookies here, from [ to ].
      </template>
    </p>
  </div>
  <ul class="list-disc space-y-1 rounded-md border border-border bg-muted/40 py-3 pl-7 pr-3 text-xs text-muted-foreground">
    <li>The cookies are encrypted and go only to the browser, never to an AI model.</li>
    <li>Heym saves them again after every run, so the session stays current.</li>
    <li>People you share it with can act as you on this website.</li>
  </ul>
</template>
