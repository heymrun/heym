<script setup lang="ts">
import { ExternalLink, KeyRound } from "lucide-vue-next";

import BrowserCookieScene from "@/components/Credentials/BrowserCookieScene.vue";

/** How somebody who has never seen a cookie gets theirs into the browser agent form. */
interface Step {
  id: 1 | 2 | 3 | 4;
  title: string;
  text: string;
  link?: { href: string; label: string };
}

const STEPS: Step[] = [
  {
    id: 1,
    title: "Sign in to the website",
    text: "Open it in your own browser on a computer and sign in as you always do.",
  },
  {
    id: 2,
    title: "Add Cookie-Editor",
    text: "A free browser extension. Use this link, because stores also list lookalikes with the same name.",
    link: { href: "https://cookie-editor.com/", label: "cookie-editor.com" },
  },
  {
    id: 3,
    title: "Copy your cookies",
    text: "Back on the website, click the Cookie-Editor icon, then Export, then JSON. They are now copied.",
  },
  {
    id: 4,
    title: "Paste them into Heym",
    text: "Open Heym's form, enter the website's address, paste into Session cookies and press the button at the bottom.",
  },
];
</script>

<template>
  <section
    class="w-full max-w-xl text-foreground"
    aria-label="How to get your cookies"
    data-testid="browser-cookie-guide"
  >
    <p class="text-xs text-muted-foreground">
      Cookies are how a website remembers that you are signed in. With a copy of yours, the agent can work there
      without your password. It takes about two minutes, once.
    </p>
    <ol class="mt-3 grid grid-cols-[repeat(auto-fit,minmax(min(100%,190px),1fr))] gap-3">
      <li
        v-for="step in STEPS"
        :key="step.id"
        class="overflow-hidden rounded-lg border border-border bg-card"
      >
        <div class="bg-muted/50 px-2 py-1.5">
          <BrowserCookieScene
            :step="step.id"
            class="max-h-28"
          />
        </div>
        <div class="px-3 py-2.5">
          <p class="flex items-center gap-2 text-[13px] font-semibold">
            <span class="grid h-5 w-5 shrink-0 place-items-center rounded-full bg-primary text-[11px] text-primary-foreground">{{ step.id }}</span>
            {{ step.title }}
          </p>
          <p class="mt-1 text-xs text-muted-foreground">
            {{ step.text }}
          </p>
          <a
            v-if="step.link"
            :href="step.link.href"
            target="_blank"
            rel="noopener noreferrer"
            class="mt-1 inline-flex items-center gap-1 rounded text-xs font-medium text-foreground underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            {{ step.link.label }}
            <ExternalLink class="h-3 w-3" />
          </a>
        </div>
      </li>
    </ol>
    <p class="mt-3 flex gap-2 text-xs text-muted-foreground">
      <KeyRound class="mt-0.5 h-3.5 w-3.5 shrink-0" />
      <span>
        Treat cookies like a key to your account: paste them only into Heym's form, never into a chat. Stay signed in
        on the website afterwards, because signing out there signs the agent out too.
      </span>
    </p>
  </section>
</template>
