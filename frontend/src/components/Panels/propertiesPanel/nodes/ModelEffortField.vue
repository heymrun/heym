<script setup lang="ts">
import { Brain } from "lucide-vue-next";

import Label from "@/components/ui/Label.vue";
import Select from "@/components/ui/Select.vue";
import { usePropertiesPanelContext } from "../usePropertiesPanelController";

const { selectedModelEfforts, selectedModelEffort, selectedModelEffortOptions, updateNodeData } =
  usePropertiesPanelContext();
</script>

<template>
  <div
    v-if="selectedModelEfforts.length > 0"
    class="space-y-2"
    data-testid="model-effort"
  >
    <div class="flex items-center gap-2">
      <Brain class="w-4 h-4 text-purple-500" />
      <Label>Reasoning effort</Label>
    </div>
    <Select
      :model-value="selectedModelEffort"
      :options="selectedModelEffortOptions"
      placeholder=""
      @update:model-value="updateNodeData('reasoningEffort', $event || undefined)"
    />
    <p class="text-xs text-muted-foreground">
      How long the model thinks before it answers. Works together with the temperature.
    </p>
  </div>
</template>
