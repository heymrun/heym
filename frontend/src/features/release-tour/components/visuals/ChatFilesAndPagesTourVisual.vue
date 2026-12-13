<script setup lang="ts">
import { computed } from "vue";
import { Check, FileText, Globe, Image, LoaderCircle } from "lucide-vue-next";

import { useCycleStep } from "@/features/release-tour/useCycleStep";

// Mock UI only. 0: two photos become a PDF (tool running) · 1: the PDF link is ready ·
// 2: a web page is read and turned into a Word file.
const step = useCycleStep(3, 2400);

const readsPage = computed<boolean>(() => step.value === 2);
</script>

<template>
  <div class="flex h-full w-full flex-col gap-2 overflow-hidden rounded-lg bg-card p-3 text-xs">
    <div class="flex min-h-0 flex-1 flex-col justify-end gap-2 overflow-hidden [mask-image:linear-gradient(to_bottom,transparent,#000_1.5rem)]">
      <p class="ml-auto w-fit rounded-xl bg-primary px-2.5 py-1.5 text-primary-foreground">
        Can you help with some paperwork?
      </p>
      <p class="w-fit max-w-[90%] rounded-xl bg-muted px-2.5 py-1.5 text-foreground">
        Sure. Send me photos, files or links.
      </p>
      <div class="ml-auto flex w-fit max-w-[85%] flex-col items-end gap-1">
        <p class="rounded-xl bg-primary px-2.5 py-1.5 text-primary-foreground">
          {{ readsPage ? "Read heym.run/blog and make it a Word file" : "Turn these two photos into one PDF" }}
        </p>
        <div
          v-if="!readsPage"
          class="flex gap-1"
          aria-hidden="true"
        >
          <span
            v-for="name in ['receipt-1.jpg', 'receipt-2.jpg']"
            :key="name"
            class="inline-flex items-center gap-1 rounded-md border border-border bg-background px-1.5 py-0.5 text-[10px] text-muted-foreground"
          >
            <Image class="size-3" />
            {{ name }}
          </span>
        </div>
      </div>

      <div
        class="space-y-1"
        aria-hidden="true"
      >
        <p
          v-if="readsPage"
          class="flex items-center gap-1.5 text-muted-foreground"
        >
          <Globe class="size-3" />
          Reading heym.run...
          <Check class="ml-auto size-3 text-green-600 dark:text-green-400" />
        </p>
        <p class="flex items-center gap-1.5 text-muted-foreground">
          <FileText class="size-3" />
          {{ readsPage ? 'Creating "Heym blog.docx"...' : 'Creating "Receipts.pdf"...' }}
          <LoaderCircle
            v-if="step === 0"
            class="ml-auto size-3 animate-spin motion-reduce:animate-none"
          />
          <Check
            v-else
            class="ml-auto size-3 text-green-600 dark:text-green-400"
          />
        </p>
      </div>

      <Transition
        enter-active-class="transition duration-300 ease-out motion-reduce:transition-none"
        enter-from-class="translate-y-1 opacity-0"
      >
        <div
          v-if="step > 0"
          :key="step"
          class="flex w-fit max-w-[90%] items-center gap-1.5 rounded-xl bg-muted px-2.5 py-1.5 text-foreground"
        >
          <FileText class="size-3.5 text-muted-foreground" />
          <span class="font-medium">{{ readsPage ? "Heym blog.docx" : "Receipts.pdf" }}</span>
          <span class="text-muted-foreground">{{ readsPage ? "Saved to Drive" : "2 pages · Saved to Drive" }}</span>
        </div>
      </Transition>
    </div>

    <p
      class="flex h-10 shrink-0 items-center rounded-md border border-border bg-background px-2 text-muted-foreground"
      aria-hidden="true"
    >
      Type a message...
    </p>
  </div>
</template>
