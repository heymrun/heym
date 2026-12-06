<script setup lang="ts">
import Input from "@/components/ui/Input.vue";
import Label from "@/components/ui/Label.vue";
import { WAIT_MAX_DURATION_MS } from "@/lib/waitNode";
import { usePropertiesPanelContext } from "../usePropertiesPanelController";
import { useWholeNumberSetting } from "../wholeNumberSetting";

const {
  selectedNode,
  updateNodeData,
} = usePropertiesPanelContext();

const {
  draft: durationDraft,
  error: durationError,
  handleInput: handleDurationInput,
  handleBlur: handleDurationBlur,
  handleFocus: handleDurationFocus,
} = useWholeNumberSetting<number>({
  selectedNode,
  updateNodeData,
  fieldKey: "duration",
  min: 1,
  max: WAIT_MAX_DURATION_MS,
  allowEmpty: false,
  defaultValue: 1000,
  fieldName: "Duration (ms)",
});
</script>

<template>
  <template v-if="selectedNode">
    <div class="space-y-2">
      <Label for="wait-duration">Duration (ms)</Label>
      <Input
        id="wait-duration"
        type="number"
        :model-value="durationDraft"
        min="1"
        :max="WAIT_MAX_DURATION_MS"
        step="100"
        :error="Boolean(durationError)"
        @focus="handleDurationFocus"
        @update:model-value="handleDurationInput($event)"
        @blur="handleDurationBlur"
      />
      <p
        v-if="durationError"
        class="text-xs text-destructive"
      >
        {{ durationError }}
      </p>
      <p class="text-xs text-muted-foreground">
        Wait time in milliseconds (1ms - 15 minutes)
      </p>
    </div>
  </template>
</template>
