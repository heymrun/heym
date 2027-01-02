<script setup lang="ts">
import { computed, nextTick, ref } from "vue";
import { MessageSquare, Pencil } from "lucide-vue-next";

import Button from "@/components/ui/Button.vue";
import Textarea from "@/components/ui/Textarea.vue";
import type { WorkflowEdit } from "@/types/workflow";

interface Props {
  edit: WorkflowEdit;
  canComment: boolean;
  /** Stores the comment; false leaves the text in the field so it is not lost. */
  save: (versionNumber: number, comment: string) => Promise<boolean>;
}

const props = defineProps<Props>();

const MAX_LENGTH = 2000;

const editing = ref(false);
const saving = ref(false);
const draft = ref("");
const field = ref<InstanceType<typeof Textarea> | null>(null);

const tooLong = computed(() => draft.value.length > MAX_LENGTH);
/** Named only when somebody else than the editor of the version wrote the comment. */
const author = computed(() =>
  props.edit.comment_by && props.edit.comment_by.id !== props.edit.edited_by?.id
    ? props.edit.comment_by.name
    : null,
);

async function startEditing(): Promise<void> {
  draft.value = props.edit.comment ?? "";
  editing.value = true;
  await nextTick();
  field.value?.focus();
}

async function submit(): Promise<void> {
  if (saving.value || tooLong.value) return;
  saving.value = true;
  const saved = await props.save(props.edit.version_number, draft.value);
  saving.value = false;
  if (saved) editing.value = false;
}
</script>

<template>
  <div
    v-if="editing"
    class="space-y-2"
    data-edit-history-comment
    @keydown.esc.stop.prevent="editing = false"
    @keydown.enter.meta.prevent="submit"
    @keydown.enter.ctrl.prevent="submit"
  >
    <Textarea
      ref="field"
      v-model="draft"
      :rows="2"
      :disabled="saving"
      placeholder="What changed, and why?"
      aria-label="Comment"
    />
    <div class="flex items-center gap-2">
      <Button
        size="sm"
        :loading="saving"
        :disabled="saving || tooLong"
        @click="submit"
      >
        Save
      </Button>
      <Button
        variant="ghost"
        size="sm"
        :disabled="saving"
        @click="editing = false"
      >
        Cancel
      </Button>
      <span
        class="text-xs"
        :class="tooLong ? 'text-destructive' : 'text-muted-foreground'"
      >
        {{ tooLong ? `At most ${MAX_LENGTH} characters` : "Versions with a comment stay restorable" }}
      </span>
    </div>
  </div>

  <div
    v-else-if="edit.comment"
    class="flex items-start gap-2"
  >
    <MessageSquare class="w-3.5 h-3.5 mt-0.5 shrink-0 text-muted-foreground" />
    <div class="min-w-0 flex-1 text-sm">
      <p
        class="whitespace-pre-wrap break-words"
        data-testid="edit-history-comment-text"
      >
        {{ edit.comment }}
      </p>
      <p
        v-if="author"
        class="text-xs text-muted-foreground"
      >
        Comment by {{ author }}
      </p>
    </div>
    <button
      v-if="canComment"
      type="button"
      class="shrink-0 rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
      aria-label="Edit comment"
      title="Edit comment"
      @click="startEditing"
    >
      <Pencil class="w-3.5 h-3.5" />
    </button>
  </div>

  <button
    v-else-if="canComment"
    type="button"
    class="flex items-center gap-2 text-xs text-muted-foreground hover:text-foreground"
    @click="startEditing"
  >
    <MessageSquare class="w-3.5 h-3.5" />
    Add a comment
  </button>
</template>
