<script setup lang="ts">
import { computed, ref } from "vue";
import { ChevronDown, ChevronRight } from "lucide-vue-next";

import { commentAuthor } from "@/lib/workflowEditComment";
import type { WorkflowEdit } from "@/types/workflow";

interface Props {
  edit: WorkflowEdit | null;
}

const props = defineProps<Props>();

/** Stays as the user left it while they go through the versions. */
const expanded = ref(true);
const author = computed(() => (props.edit ? commentAuthor(props.edit) : null));
</script>

<template>
  <section
    v-if="edit?.comment"
    class="rounded-lg border"
    data-testid="edit-history-comment-detail"
  >
    <button
      type="button"
      class="flex w-full items-center gap-2 rounded-lg p-3 text-left hover:bg-muted/30"
      :aria-expanded="expanded"
      @click="expanded = !expanded"
    >
      <component
        :is="expanded ? ChevronDown : ChevronRight"
        class="w-4 h-4 shrink-0 text-muted-foreground"
      />
      <span class="text-sm font-semibold">Comment</span>
      <span
        v-if="author"
        class="min-w-0 truncate text-xs text-muted-foreground"
      >by {{ author }}</span>
    </button>
    <p
      v-if="expanded"
      class="max-h-72 overflow-y-auto border-t p-3 text-sm whitespace-pre-wrap break-words"
    >
      {{ edit.comment }}
    </p>
  </section>
</template>
