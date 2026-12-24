<script setup lang="ts">
import { computed } from "vue";

import ExpressionInput from "@/components/ui/ExpressionInput.vue";
import Label from "@/components/ui/Label.vue";
import type { ApprovalField } from "@/lib/approvalStep";
import { usePropertiesPanelContext } from "../usePropertiesPanelController";

const props = defineProps<{ field: ApprovalField }>();

const {
  selectedNode, workflowStore, updateNodeData, selectedNodeEvaluateDialogLabel, approvalExpressionFields,
} = usePropertiesPanelContext();
const { fields, register, navigate, registerIndex } = approvalExpressionFields;

const index = computed(() => fields.value.findIndex((field) => field.key === props.field.key));
</script>

<template>
  <div
    v-if="selectedNode"
    class="space-y-2"
    :data-testid="`approval-field-${field.key}`"
  >
    <Label>{{ field.label }}</Label>
    <ExpressionInput
      :ref="(instance) => register(field.key, instance)"
      :model-value="String(selectedNode.data[field.key] ?? '')"
      :placeholder="field.placeholder"
      :rows="field.rows ?? 1"
      :single-line="!field.rows"
      :nodes="workflowStore.nodes"
      :node-results="workflowStore.nodeResults"
      :edges="workflowStore.edges"
      :current-node-id="selectedNode.id"
      :field-key="field.key"
      :dialog-key-label="field.label"
      :dialog-node-label="selectedNodeEvaluateDialogLabel"
      navigation-enabled
      :navigation-index="index"
      :navigation-total="fields.length"
      @navigate="navigate"
      @register-field-index="registerIndex"
      @update:model-value="updateNodeData(field.key, $event)"
    />
    <p class="text-xs text-muted-foreground">
      {{ field.hint }}
    </p>
  </div>
</template>
