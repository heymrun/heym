<script setup lang="ts">
import { computed, onMounted, ref } from "vue";

import type { CredentialListItem } from "@/types/credential";

import Input from "@/components/ui/Input.vue";
import Label from "@/components/ui/Label.vue";
import Select from "@/components/ui/Select.vue";
import {
  APPROVAL_CLOSE_HOURS,
  APPROVAL_KINDS,
  APPROVAL_MAX_HOURS,
  APPROVAL_REMIND_HOURS,
  approvalKindOf,
  reviserChoices,
  revisingSteps,
} from "@/lib/approvalStep";
import { credentialsApi } from "@/services/api";
import { usePropertiesPanelContext } from "../usePropertiesPanelController";
import { useWholeNumberSetting } from "../wholeNumberSetting";
import ApprovalExpressionField from "./ApprovalExpressionField.vue";
import SlackButtonsEditor from "./SlackButtonsEditor.vue";
import SlackFormFieldsEditor from "./SlackFormFieldsEditor.vue";
import { slackInteractionsPath } from "./slackOperations";

const { selectedNode, workflowStore, updateNodeData, approvalExpressionFields } =
  usePropertiesPanelContext();

const bots = ref<CredentialListItem[]>([]);
const botsError = ref("");

const kind = computed(() => selectedNode.value && approvalKindOf(selectedNode.value.data));
const questionFields = computed(() =>
  approvalExpressionFields.fields.value.filter((field) => !field.key.startsWith("slack")),
);
const slackFields = computed(() =>
  approvalExpressionFields.fields.value.filter((field) => field.key.startsWith("slack")),
);
const credentialId = computed((): string => selectedNode.value?.data.credentialId ?? "");
const interactivityUrl = computed(
  (): string => `${window.location.origin}${slackInteractionsPath(credentialId.value)}`,
);
const botOptions = computed(() => {
  const options = [
    { value: "", label: "No, only in Heym" },
    ...bots.value.map((bot) => ({
      value: bot.id,
      label: bot.is_shared ? `${bot.name} - shared` : bot.name,
    })),
  ];
  if (credentialId.value && !options.some((option) => option.value === credentialId.value)) {
    options.push({ value: credentialId.value, label: "Slack Bot credential (from owner)" });
  }
  return options;
});
const revisers = computed(() => {
  const node = selectedNode.value;
  if (!node) return [];
  const steps = revisingSteps(node.id, workflowStore.nodes, workflowStore.edges);
  return reviserChoices(node.data.approvalRevisedBy ?? "", steps);
});

const remind = useWholeNumberSetting<number>({
  selectedNode,
  updateNodeData,
  fieldKey: "approvalRemindHours",
  min: 0,
  max: APPROVAL_MAX_HOURS,
  defaultValue: APPROVAL_REMIND_HOURS,
  fieldName: "Remind after",
});
const end = useWholeNumberSetting<number>({
  selectedNode,
  updateNodeData,
  fieldKey: "approvalCloseHours",
  min: 1,
  max: APPROVAL_MAX_HOURS,
  defaultValue: APPROVAL_CLOSE_HOURS,
  fieldName: "End the run after",
});
const waits = [
  { id: "approval-remind", label: "Remind after (hours, 0 for never)", min: 0, setting: remind },
  { id: "approval-end", label: "End the run after (hours)", min: 1, setting: end },
];

function chooseBot(id: string | undefined): void {
  if (!selectedNode.value) return;
  // A channel left behind without a bot would fail the run.
  const cleared = id ? {} : { slackChannel: "", slackThreadTs: "" };
  workflowStore.updateNode(selectedNode.value.id, { credentialId: id ?? "", ...cleared });
}

onMounted(async (): Promise<void> => {
  try {
    bots.value = await credentialsApi.listByType("slack_bot");
  } catch {
    botsError.value = "Your Slack Bot credentials could not be loaded. Open the step again to retry.";
  }
});
</script>

<template>
  <template v-if="selectedNode">
    <div class="space-y-2">
      <Label>The person can</Label>
      <Select
        data-testid="approval-kind"
        :model-value="kind ?? ''"
        :options="APPROVAL_KINDS"
        placeholder=""
        @update:model-value="updateNodeData('approvalKind', $event)"
      />
    </div>
    <ApprovalExpressionField
      v-for="field in questionFields"
      :key="field.key"
      :field="field"
    />
    <SlackButtonsEditor
      v-if="kind === 'choice'"
      title="Answers"
      noun="answer"
      :buttons="selectedNode.data.approvalOptions ?? []"
      @update="updateNodeData('approvalOptions', $event)"
    />
    <SlackFormFieldsEditor
      v-if="kind === 'form'"
      :fields="selectedNode.data.approvalFields ?? []"
      @update="updateNodeData('approvalFields', $event)"
    />
    <div
      v-if="kind === 'approval'"
      class="space-y-2"
    >
      <Label>Who writes requested changes</Label>
      <Select
        data-testid="approval-reviser"
        :model-value="selectedNode.data.approvalRevisedBy ?? ''"
        :options="revisers"
        placeholder=""
        @update:model-value="updateNodeData('approvalRevisedBy', $event ?? '')"
      />
      <p class="text-xs text-muted-foreground">
        The person writes what should change. The AI step writes again, the steps behind it run
        again, and Heym asks once more.
      </p>
    </div>

    <div class="space-y-2 border-t pt-2">
      <Label>Also ask in Slack</Label>
      <Select
        data-testid="approval-slack"
        :model-value="credentialId"
        :options="botOptions"
        placeholder=""
        @update:model-value="chooseBot"
      />
      <p
        v-if="botsError"
        class="text-xs text-destructive"
      >
        {{ botsError }}
      </p>
      <p
        v-if="credentialId"
        class="text-xs text-muted-foreground"
      >
        Slack app → Interactivity → Request URL:
        <code class="break-all rounded bg-background px-1">{{ interactivityUrl }}</code>
      </p>
    </div>
    <ApprovalExpressionField
      v-for="field in slackFields"
      :key="field.key"
      :field="field"
    />

    <div class="space-y-2 border-t pt-2">
      <p class="text-sm font-medium">
        If nobody answers
      </p>
      <div
        v-for="wait in waits"
        :key="wait.id"
        class="space-y-1.5"
      >
        <Label :for="wait.id">{{ wait.label }}</Label>
        <Input
          :id="wait.id"
          type="number"
          :model-value="wait.setting.draft.value"
          :min="wait.min"
          :max="APPROVAL_MAX_HOURS"
          :error="!!wait.setting.error.value"
          @focus="wait.setting.handleFocus"
          @update:model-value="wait.setting.handleInput($event)"
          @blur="wait.setting.handleBlur"
        />
        <p
          v-if="wait.setting.error.value"
          class="text-xs text-destructive"
        >
          {{ wait.setting.error.value }}
        </p>
      </div>
    </div>
    <p class="rounded-md border border-border bg-muted/40 p-3 text-xs text-muted-foreground">
      The run waits here. OUT goes on with a yes or an answer. REJECTED runs after a no; without a
      step there, the run stops. HITL tells people about the question while it waits.
    </p>
  </template>
</template>
