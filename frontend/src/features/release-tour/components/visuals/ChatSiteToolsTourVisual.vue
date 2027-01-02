<script setup lang="ts">
import { computed } from "vue";
import { Check, Globe, Plug, Search, ShoppingCart } from "lucide-vue-next";

import { useCycleStep } from "@/features/release-tour/useCycleStep";

// Mock UI only. 0: the page opens and offers its tools · 1: the browser picks the search ·
// 2: the answer is there · 3: a tool that changes something waits for a yes.
// The page takes the height that is left, so every step fills the frame.
const step = useCycleStep(4, 1700);

const TOOLS = [
  { name: "Search catalog", icon: Search },
  { name: "Create cart", icon: ShoppingCart },
];
const FOUND = [
  { name: "Wool runner", price: "€105" },
  { name: "Wool runner, high", price: "€118" },
];

/** The tool in use: the search, then the cart. */
const used = computed((): number => (step.value === 0 ? -1 : step.value === 3 ? 1 : 0));
</script>

<template>
  <div class="flex h-full w-full flex-col gap-2 bg-card p-3 text-xs leading-4">
    <p class="ml-auto w-fit max-w-[92%] shrink-0 rounded-xl bg-primary px-2.5 py-1 text-primary-foreground">
      Find a wool runner under 120 euros
    </p>

    <div class="flex min-h-0 flex-1 flex-col overflow-hidden rounded-md border border-border bg-background">
      <div class="flex shrink-0 items-center gap-1.5 border-b border-border px-2 py-1 text-[10px] text-muted-foreground">
        <Globe class="size-3" />
        <span class="font-mono">shop.example.com</span>
        <span class="ml-auto inline-flex items-center gap-1"><Plug class="size-3" />Tools of this website</span>
      </div>

      <div class="flex shrink-0 gap-1.5 p-2">
        <span
          v-for="(tool, index) in TOOLS"
          :key="tool.name"
          class="inline-flex items-center gap-1 rounded-md border px-2 py-1 transition-colors duration-300 motion-reduce:transition-none"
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
          v-if="step === 3"
          class="flex h-full flex-col justify-center gap-1.5 rounded-md border border-border bg-card px-2.5"
        >
          <span class="font-medium text-foreground">Use “Create cart”?</span>
          <span class="flex gap-1.5 text-[11px]">
            <span class="rounded-full bg-primary px-2 py-0.5 text-primary-foreground">Approve</span>
            <span class="rounded-full border border-border px-2 py-0.5 text-foreground">Don't use it</span>
          </span>
        </div>
        <div
          v-else
          class="flex h-full flex-col justify-center gap-1.5"
        >
          <div
            v-for="item in FOUND"
            :key="item.name"
            class="flex h-6 items-center gap-2 rounded-md border border-border px-2"
          >
            <template v-if="step === 2">
              <Check class="size-3 text-emerald-600 dark:text-emerald-400" />
              <span class="text-foreground">{{ item.name }}</span>
              <span class="ml-auto text-muted-foreground">{{ item.price }}</span>
            </template>
            <span
              v-else
              class="h-1.5 w-2/3 rounded bg-muted-foreground/25"
              :class="step === 1 ? 'animate-pulse motion-reduce:animate-none' : ''"
            />
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
