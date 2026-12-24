<script setup lang="ts">
import { computed } from "vue";
import { Check, FileText, Loader2, Paperclip, Upload } from "lucide-vue-next";

import { useCycleStep } from "@/features/release-tour/useCycleStep";

// Mock UI only. 0: a file is dropped on the panel · 1: it waits in the message box ·
// 2: the assistant reads it · 3: the workflow built for it is on the canvas.
const step = useCycleStep(4, 1700);

const FILE = "invoices.pdf";
const NODES = ["File Upload", "Read invoice", "Save to table"];

const sent = computed((): boolean => step.value > 1);
const built = computed((): boolean => step.value === 3);
</script>

<template>
  <div class="flex h-full w-full flex-col gap-2 bg-card p-3 text-[11px] leading-4">
    <div
      v-if="step === 0"
      class="flex min-h-0 flex-1 flex-col items-center justify-center gap-1.5 rounded-md border-2 border-dashed border-primary/50 bg-primary/5"
    >
      <Upload class="size-5 text-primary" />
      <span class="font-medium text-foreground">Drop files to attach them</span>
      <span class="inline-flex items-center gap-1 rounded-md border border-border bg-background px-1.5 py-0.5 text-muted-foreground">
        <FileText class="size-3" />{{ FILE }}
      </span>
    </div>

    <div
      v-else
      class="flex min-h-0 flex-1 flex-col justify-end gap-2"
    >
      <template v-if="sent">
        <div class="ml-auto flex w-fit max-w-[90%] flex-col items-end gap-1">
          <p class="rounded-xl bg-primary px-2.5 py-1 text-primary-foreground">
            Build a workflow for invoices like this
          </p>
          <span class="inline-flex items-center gap-1 rounded-md border border-border px-1.5 text-muted-foreground">
            <FileText class="size-3" />{{ FILE }}
          </span>
        </div>
        <p class="flex items-center gap-1.5 rounded-md border border-border px-2 py-1 text-muted-foreground">
          <Loader2
            v-if="!built"
            class="size-3 animate-spin text-primary motion-reduce:animate-none"
          />
          <Check
            v-else
            class="size-3 text-emerald-600 dark:text-emerald-400"
          />
          Reading "{{ FILE }}" with OCR
        </p>
        <div
          class="flex items-center gap-1 transition-opacity duration-300 motion-reduce:transition-none"
          :class="built ? 'opacity-100' : 'opacity-0'"
          aria-hidden="true"
        >
          <template
            v-for="(node, index) in NODES"
            :key="node"
          >
            <span
              v-if="index > 0"
              class="h-px min-w-1 flex-1 bg-border"
            />
            <span class="whitespace-nowrap rounded-md border border-border bg-background px-1.5 py-0.5 text-[10px] text-foreground">
              {{ node }}
            </span>
          </template>
        </div>
      </template>
      <p
        v-else
        class="w-fit max-w-[90%] rounded-xl bg-muted px-2.5 py-1 text-foreground"
      >
        Attach a file and I build for what is in it.
      </p>
    </div>

    <div
      class="flex shrink-0 items-center gap-1.5 rounded-md border border-border bg-background px-2 py-1.5 text-muted-foreground"
      aria-hidden="true"
    >
      <Paperclip
        class="size-3.5 shrink-0"
        :class="step === 1 ? 'text-primary' : ''"
      />
      <span
        v-if="step === 1"
        class="inline-flex shrink-0 items-center gap-1 rounded border border-border px-1 text-foreground"
      >
        <FileText class="size-3" />{{ FILE }}
      </span>
      <span class="truncate">{{ step === 1 ? "Build a workflow for..." : "Describe your workflow..." }}</span>
    </div>
  </div>
</template>
