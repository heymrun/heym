<script setup lang="ts">
import { computed } from "vue";
import { Check, FileText, Globe, Info, Plug } from "lucide-vue-next";

import { useCycleStep } from "@/features/release-tour/useCycleStep";

// Mock UI only, with the tools heym.run really offers. 0: the page opens with its tools ·
// 1: the browser picks one · 2: its answer is there · 3: a second one opens the docs.
// The page takes the height that is left, so every step fills the frame.
const step = useCycleStep(4, 1700);

const TOOLS = [
  { name: "Get Heym overview", icon: Info },
  { name: "Open a Heym page", icon: FileText },
];
const DOCS = ["Quick Start", "Why Heym"];

const opened = computed((): boolean => step.value === 3);
/** The tool in use, none while the page opens. */
const used = computed((): number => [-1, 0, 0, 1][step.value]);
</script>

<template>
  <div class="flex h-full w-full flex-col gap-2 bg-card p-3 text-xs leading-4">
    <p class="ml-auto w-fit max-w-[92%] shrink-0 rounded-xl bg-primary px-2.5 py-1 text-primary-foreground">
      What is Heym? Open the docs for me
    </p>

    <div class="flex min-h-0 flex-1 flex-col overflow-hidden rounded-md border border-border bg-background">
      <div class="flex shrink-0 items-center gap-1.5 border-b border-border px-2 py-1 text-[10px] text-muted-foreground">
        <Globe class="size-3" />
        <span class="font-mono">{{ opened ? "heym.run/docs" : "heym.run" }}</span>
        <span class="ml-auto inline-flex items-center gap-1"><Plug class="size-3" />Tools of this website</span>
      </div>

      <div class="flex shrink-0 gap-1.5 p-2 text-[11px]">
        <span
          v-for="(tool, index) in TOOLS"
          :key="tool.name"
          class="inline-flex items-center gap-1 whitespace-nowrap rounded-md border px-1.5 py-1 transition-colors duration-300 motion-reduce:transition-none"
          :class="used === index ? 'border-primary bg-primary/10 text-foreground' : 'border-border text-muted-foreground'"
        >
          <component
            :is="tool.icon"
            class="size-3"
          />{{ tool.name }}
        </span>
      </div>

      <div class="min-h-0 flex-1 px-2 pb-2">
        <div
          v-if="opened"
          class="flex h-full flex-col justify-center gap-1.5"
        >
          <span class="font-medium text-foreground">Documentation</span>
          <span class="flex gap-1.5">
            <span
              v-for="page in DOCS"
              :key="page"
              class="flex-1 rounded-md border border-border px-2 py-1 text-muted-foreground"
            >{{ page }}</span>
          </span>
        </div>
        <div
          v-else-if="step === 2"
          class="flex h-full items-center gap-2 rounded-md border border-border bg-card px-2.5"
        >
          <Check class="size-3 shrink-0 text-emerald-600 dark:text-emerald-400" />
          <span class="text-foreground">Self-hosted infrastructure for running and governing AI agents</span>
        </div>
        <div
          v-else
          class="flex h-full flex-col justify-center gap-2"
          :class="step === 1 ? 'animate-pulse motion-reduce:animate-none' : ''"
        >
          <span class="h-2 w-1/2 rounded bg-muted-foreground/40" />
          <span class="h-1.5 w-4/5 rounded bg-muted-foreground/25" />
          <span class="h-1.5 w-2/3 rounded bg-muted-foreground/25" />
        </div>
      </div>
    </div>
  </div>
</template>
