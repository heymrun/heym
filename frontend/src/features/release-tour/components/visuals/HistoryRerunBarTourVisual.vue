<script setup lang="ts">
import { computed } from "vue";
import { ArrowRight, ChevronDown, Pin, RotateCcw } from "lucide-vue-next";

import { useCycleStep } from "@/features/release-tour/useCycleStep";

// Mock UI only. 0: history run brought to canvas · 1: press P on empty canvas to bulk pin ·
// 2: click Re-run with Data (failed-node menu opens) · 3: successful nodes replay ephemerally, failed node re-runs.
const step = useCycleStep(4, 2100);

interface MockNode {
  label: string;
  failed: boolean;
}

const nodes: MockNode[] = [
  { label: "Webhook", failed: false },
  { label: "CRM", failed: false },
  { label: "Email", failed: true },
];

const showBulkPinKey = computed<boolean>(() => step.value === 1);
const showFailedMenu = computed<boolean>(() => step.value === 2);
const isRerunningFailed = computed<boolean>(() => step.value === 3);
const isPinnedState = computed<boolean>(() => step.value === 1 || step.value === 3);

const caption = computed<string>(() => {
  if (step.value === 0) return "Bring a run to canvas to re-run with its inputs";
  if (step.value === 1) return "Press P on empty canvas to pin or unpin all nodes";
  if (step.value === 2) return "Choose whether failed nodes should re-run";
  return "Successful outputs pin ephemerally; failed node re-runs";
});
</script>

<template>
  <div class="relative flex h-full w-full flex-col gap-1.5 overflow-hidden rounded-lg bg-card p-3">
    <div class="relative flex min-h-0 flex-1 flex-col justify-between rounded-md border border-border bg-muted/20 p-2">
      <div class="flex shrink-0 items-center justify-between text-[10px] leading-4 text-muted-foreground">
        <span>Canvas</span>
        <span
          class="inline-flex items-center gap-1 rounded border px-1.5 py-0 font-mono text-[10px] transition-colors duration-300 motion-reduce:transition-none"
          :class="
            showBulkPinKey
              ? 'border-amber-500/70 bg-amber-500/15 text-amber-600 dark:text-amber-400'
              : 'border-border bg-background text-muted-foreground'
          "
        >
          P · {{ showBulkPinKey ? "Pinned 2" : "Pin all" }}
        </span>
      </div>

      <div class="flex items-center justify-between gap-1">
        <template
          v-for="(node, index) in nodes"
          :key="node.label"
        >
          <div
            class="flex min-w-0 flex-1 flex-col gap-1 rounded-md border px-2 py-1.5 transition-colors duration-300 motion-reduce:transition-none"
            :class="
              node.failed
                ? isRerunningFailed
                  ? 'border-orange-500/70 bg-orange-500/10'
                  : 'border-destructive/60 bg-destructive/10'
                : isPinnedState
                  ? 'border-amber-500/60 bg-amber-500/10'
                  : 'border-border bg-card'
            "
          >
            <span class="truncate text-[11px] font-medium leading-3 text-foreground">
              {{ node.label }}
            </span>
            <span
              class="inline-flex w-fit items-center gap-0.5 whitespace-nowrap rounded px-1 py-0 text-[9px] font-medium leading-4"
              :class="
                node.failed
                  ? isRerunningFailed
                    ? 'bg-orange-500/20 text-orange-600 dark:text-orange-400'
                    : 'bg-destructive/20 text-destructive'
                  : isPinnedState
                    ? 'bg-amber-500/20 text-amber-600 dark:text-amber-400'
                    : 'bg-muted text-muted-foreground'
              "
            >
              <Pin
                v-if="!node.failed && isPinnedState"
                class="h-2.5 w-2.5 shrink-0"
              />
              {{
                node.failed
                  ? isRerunningFailed
                    ? "Re-run"
                    : "Error"
                  : isPinnedState
                    ? "Pinned"
                    : "OK"
              }}
            </span>
          </div>
          <ArrowRight
            v-if="index < nodes.length - 1"
            class="h-3 w-3 shrink-0 text-muted-foreground/60"
          />
        </template>
      </div>

      <div class="relative mx-auto flex shrink-0 items-center gap-1 rounded-full border border-border bg-card px-2 py-1 shadow-sm">
        <span
          class="inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-[10px] font-medium leading-3 transition-colors duration-300 motion-reduce:transition-none"
          :class="
            step === 0
              ? 'bg-orange-500 text-white'
              : 'bg-orange-500/15 text-orange-600 dark:text-orange-400'
          "
        >
          <RotateCcw class="h-2.5 w-2.5 shrink-0" />
          Re-run
        </span>
        <span
          class="inline-flex items-center gap-1 whitespace-nowrap rounded-full border px-2 py-0.5 text-[10px] font-medium leading-3 transition-colors duration-300 motion-reduce:transition-none"
          :class="
            showFailedMenu || isRerunningFailed
              ? 'border-primary bg-primary/15 text-foreground'
              : 'border-border bg-background text-muted-foreground'
          "
        >
          <Pin class="h-2.5 w-2.5 shrink-0" />
          Re-run with Data
          <ChevronDown class="h-2.5 w-2.5 shrink-0" />
        </span>

        <Transition
          enter-from-class="opacity-0 translate-y-1"
          leave-to-class="opacity-0 translate-y-1"
          enter-active-class="transition-all duration-200"
          leave-active-class="transition-all duration-150"
        >
          <div
            v-if="showFailedMenu"
            class="absolute bottom-full right-0 mb-1.5 w-40 rounded-md border border-border bg-popover p-1 text-[10px] leading-3.5 shadow-lg"
          >
            <div class="rounded bg-accent px-1.5 py-1 font-medium text-foreground">
              Re-run failed nodes
            </div>
            <div class="px-1.5 py-1 text-muted-foreground">
              Don't re-run failed nodes
            </div>
          </div>
        </Transition>
      </div>
    </div>

    <p class="shrink-0 truncate text-[10px] leading-4 text-muted-foreground">
      {{ caption }}
    </p>
  </div>
</template>
