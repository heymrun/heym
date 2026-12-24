<script setup lang="ts">
import { computed } from "vue";
import DOMPurify from "dompurify";
import { marked } from "marked";

import Label from "@/components/ui/Label.vue";

/** A labelled text of the review page, written in Markdown. */
const props = defineProps<{ label: string; text: string }>();

const html = computed(() =>
  DOMPurify.sanitize(marked(props.text, { breaks: true, gfm: true }) as string),
);
</script>

<template>
  <section class="rounded-2xl border border-border/60 bg-muted/20 p-4">
    <Label class="text-xs uppercase tracking-[0.16em] text-muted-foreground">{{ label }}</Label>
    <!-- eslint-disable vue/no-v-html -->
    <div
      class="hitl-markdown mt-3 min-w-0 overflow-hidden"
      v-html="html"
    />
    <!-- eslint-enable vue/no-v-html -->
  </section>
</template>

<style scoped>
.hitl-markdown {
  overflow-wrap: anywhere;
  word-break: break-word;
}

.hitl-markdown :deep(> * + *) {
  margin-top: 0.75rem;
}

.hitl-markdown :deep(:is(h1, h2, h3)) {
  font-size: 1.125rem;
  line-height: 1.5rem;
}

.hitl-markdown :deep(:is(ul, ol)) {
  padding-left: 1.25rem;
  list-style: disc;
}

.hitl-markdown :deep(ol) {
  list-style: decimal;
}

.hitl-markdown :deep(a) {
  text-decoration: underline;
}

.hitl-markdown :deep(pre) {
  max-width: 100%;
  overflow-x: auto;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.hitl-markdown :deep(pre code) {
  white-space: inherit;
  overflow-wrap: inherit;
  word-break: inherit;
}

.hitl-markdown :deep(code) {
  overflow-wrap: anywhere;
  word-break: break-word;
}

.hitl-markdown :deep(table) {
  display: block;
  max-width: 100%;
  overflow-x: auto;
}
</style>
