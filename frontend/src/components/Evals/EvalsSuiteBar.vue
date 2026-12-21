<script setup lang="ts">
import { Pencil, Trash2 } from "lucide-vue-next";
import { computed } from "vue";

import Button from "@/components/ui/Button.vue";
import SearchableSelect from "@/components/ui/SearchableSelect.vue";
import type { EvalSuiteListItem, EvalSuiteType } from "@/types/evals";

interface Props {
  suites: EvalSuiteListItem[];
  selectedSuiteId: string | null;
  showEditButton?: boolean;
}

const props = withDefaults(defineProps<Props>(), { showEditButton: false });

const emit = defineEmits<{
  (e: "select", id: string | null): void;
  (e: "delete"): void;
  (e: "edit"): void;
}>();

const TYPE_LABELS: Record<EvalSuiteType, string> = {
  prompt: "Prompt",
  agent: "Agent",
};

const options = computed(() =>
  props.suites.map((suite) => ({
    value: suite.id,
    label: suite.name,
    hint: TYPE_LABELS[suite.suite_type],
  })),
);
</script>

<template>
  <div class="flex items-center justify-between gap-2 sm:gap-4">
    <div class="flex min-w-0 flex-1 items-center gap-2 sm:min-w-[12rem] sm:flex-none">
      <div class="min-w-0 flex-1 sm:contents">
        <SearchableSelect
          :model-value="selectedSuiteId ?? undefined"
          :options="options"
          placeholder="Select suite"
          search-placeholder="Search suites..."
          class="sm:min-w-[16rem]"
          data-testid="eval-suite-select"
          @update:model-value="(v) => emit('select', v ?? null)"
        />
      </div>
      <Button
        v-if="selectedSuiteId"
        variant="ghost"
        size="icon"
        class="min-h-[44px] min-w-[44px] shrink-0 text-muted-foreground hover:text-destructive"
        title="Delete suite"
        @click="emit('delete')"
      >
        <Trash2 class="h-4 w-4" />
      </Button>
    </div>
    <Button
      v-if="showEditButton"
      variant="outline"
      class="min-h-[44px] shrink-0 gap-2 !px-3 sm:!px-5"
      title="Edit"
      @click="emit('edit')"
    >
      <Pencil class="h-4 w-4" />
      <span class="sr-only sm:not-sr-only">Edit</span>
    </Button>
  </div>
</template>
