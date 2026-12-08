<script setup lang="ts">
import { ChevronDown } from "lucide-vue-next";
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { onClickOutside } from "@vueuse/core";
import axios from "axios";

import { createSuiteFieldAutosave } from "@/components/Evals/evalsAutosave";
import EvalsJudgeFields from "@/components/Evals/EvalsJudgeFields.vue";
import Button from "@/components/ui/Button.vue";
import Dialog from "@/components/ui/Dialog.vue";
import Input from "@/components/ui/Input.vue";
import Label from "@/components/ui/Label.vue";
import Select from "@/components/ui/Select.vue";
import Textarea from "@/components/ui/Textarea.vue";
import { onDismissOverlays, pushOverlayState } from "@/composables/useOverlayBackHandler";
import { useAiDefaults } from "@/composables/useAiDefaults";
import { credentialsApi, evalsApi } from "@/services/api";
import type { CredentialListItem } from "@/types/credential";
import type { LLMModel } from "@/types/credential";
import {
  isReasoningEffort,
  type EvalRun,
  type EvalRunListItem,
  type EvalSuite,
  type ReasoningEffort,
} from "@/types/evals";

interface Props {
  suite: EvalSuite;
  currentRun?: EvalRun | null;
  /** The suite's newest run; its credential and models are picked again on load. */
  lastRun?: EvalRunListItem | null;
  isRunInProgress?: boolean;
  showEditButton?: boolean;
  initialTemperature?: number;
  initialReasoningEffort?: ReasoningEffort;
}

const props = withDefaults(defineProps<Props>(), {
  currentRun: null,
  lastRun: null,
  isRunInProgress: false,
  showEditButton: false,
  initialTemperature: undefined,
  initialReasoningEffort: undefined,
});

const isViewingHistory = computed(
  () =>
    !!props.currentRun &&
    (props.currentRun.status === "completed" || props.currentRun.status === "failed"),
);

const displaySystemPrompt = computed(() =>
  isViewingHistory.value && props.currentRun
    ? (props.currentRun.system_prompt_snapshot ?? "")
    : systemPrompt.value,
);

const displayTemperature = computed(() =>
  isViewingHistory.value && props.currentRun
    ? (props.currentRun.temperature ?? 0.7)
    : temperature.value,
);

const displayReasoningEffort = computed((): ReasoningEffort => {
  const fromRun = props.currentRun?.reasoning_effort;
  if (isViewingHistory.value && isReasoningEffort(fromRun)) return fromRun;
  return reasoningEffort.value;
});

const emit = defineEmits<{
  (e: "suite-updated", suite: EvalSuite): void;
  (e: "run-completed", run: import("@/types/evals").EvalRun): void;
  (e: "credential-changed", id: string): void;
}>();

const credentials = ref<CredentialListItem[]>([]);
const models = ref<LLMModel[]>([]);
const aiDefaults = useAiDefaults();
const selectedCredentialId = ref<string>("");
const selectedModelIds = ref<Set<string>>(new Set());
const scoringMethod = ref<string>("exact_match");
const judgeCredentialId = ref<string>("");
const judgeModel = ref<string>("");
const runError = ref<string | null>(null);
const temperature = ref(0.7);
const reasoningEffort = ref<ReasoningEffort>("medium");
const runsPerTest = ref(1);
// Models to select once the chosen credential's model list has loaded.
const pendingModelIds = ref<string[] | null>(null);

interface RunSettings {
  credential_id?: string | null;
  models: string[];
  scoring_method: string;
  temperature?: number | null;
  reasoning_effort?: string | null;
  runs_per_test?: number | null;
  judge_credential_id?: string | null;
  judge_model?: string | null;
}

/** Load every setting a run used, so the next run repeats it. URL settings stay. */
function applyRunSettings(run: RunSettings): void {
  if (SCORING_OPTIONS.some((option) => option.value === run.scoring_method)) {
    scoringMethod.value = run.scoring_method;
  }
  const judged = run.scoring_method === "llm_judge";
  judgeCredentialId.value = judged ? (run.judge_credential_id ?? "") : "";
  judgeModel.value = judged ? (run.judge_model ?? "") : "";
  if (typeof run.temperature === "number" && props.initialTemperature == null) {
    temperature.value = run.temperature;
  }
  if (isReasoningEffort(run.reasoning_effort) && props.initialReasoningEffort == null) {
    reasoningEffort.value = run.reasoning_effort;
  }
  if (run.runs_per_test) runsPerTest.value = run.runs_per_test;
  applyRunSelection(run.credential_id, run.models ?? []);
}

/** Pick the credential and models a run used, when that credential is still available. */
function applyRunSelection(credentialId: string | null | undefined, modelIds: string[]): void {
  if (!credentialId || !credentials.value.some((c) => c.id === credentialId)) return;
  if (selectedCredentialId.value === credentialId) {
    selectedModelIds.value = new Set(
      modelIds.filter((id) => models.value.some((m) => m.id === id)),
    );
    return;
  }
  pendingModelIds.value = modelIds;
  selectedCredentialId.value = credentialId;
}

const REASONING_EFFORT_OPTIONS: { value: ReasoningEffort; label: string }[] = [
  { value: "low", label: "Low" },
  { value: "medium", label: "Medium" },
  { value: "high", label: "High" },
  { value: "xhigh", label: "Extra high" },
  { value: "max", label: "Max" },
];
let pollIntervalId: ReturnType<typeof setInterval> | null = null;

let unsubDismiss: (() => void) | null = null;

onMounted(() => {
  unsubDismiss = onDismissOverlays(() => {
    optimizeDialogOpen.value = false;
  });
  if (props.initialTemperature != null) {
    temperature.value = props.initialTemperature;
  }
  if (props.initialReasoningEffort != null) {
    reasoningEffort.value = props.initialReasoningEffort;
  }
});

onUnmounted(() => {
  unsubDismiss?.();
  unsubDismiss = null;
  void suiteAutosave.flush();
  if (pollIntervalId) clearInterval(pollIntervalId);
});
const systemPrompt = ref("");
const suiteName = ref("");
const optimizeDialogOpen = ref(false);
const optimizedPrompt = ref("");
const selectedOptimizeModelId = ref<string>("");
const isOptimizing = ref(false);
const isRunning = ref(false);
const showModelsDropdown = ref(false);
const modelsDropdownRef = ref<HTMLElement | null>(null);
onClickOutside(modelsDropdownRef, () => {
  showModelsDropdown.value = false;
});

const SCORING_OPTIONS = [
  { value: "exact_match", label: "Exact Match" },
  { value: "contains", label: "Contains" },
  { value: "llm_judge", label: "LLM-as-Judge" },
];

// LLM-as-Judge runs on fixed settings, so temperature and reasoning effort are hidden.
const isJudgeScoring = computed((): boolean => scoringMethod.value === "llm_judge");

const judgeIncomplete = computed(
  (): boolean => isJudgeScoring.value && !!judgeCredentialId.value && !judgeModel.value.trim(),
);

// Opening a past run loads all of its settings, so Re-Run Evals repeats the same run.
watch(
  () => props.currentRun?.id,
  () => {
    const run = props.currentRun;
    if (!run || !isViewingHistory.value) return;
    applyRunSettings(run);
  },
  { immediate: true },
);

// A suite opens with its newest run's settings, once, so a run finishing later does not
// undo changes made since.
let settingsLoadedForSuite: string | null = null;
watch(
  () => props.lastRun?.id,
  () => {
    if (isViewingHistory.value || !props.lastRun) return;
    if (settingsLoadedForSuite === props.suite.id) return;
    settingsLoadedForSuite = props.suite.id;
    applyRunSettings(props.lastRun);
  },
  { immediate: true },
);

const suiteAutosave = createSuiteFieldAutosave({
  onSave: async (suiteId, data) => {
    const updated = await evalsApi.updateSuite(suiteId, data);
    emit("suite-updated", updated);
  },
  onError: (field, error) => {
    console.error(field === "name" ? "Failed to save suite name:" : "Failed to save prompt:", error);
  },
});

let ignoringPromptWatch = false;
let ignoringNameWatch = false;

function setSystemPromptFromProp(value: string): void {
  if (systemPrompt.value === value) return;
  ignoringPromptWatch = true;
  systemPrompt.value = value;
  ignoringPromptWatch = false;
}

function setSuiteNameFromProp(value: string): void {
  if (suiteName.value === value) return;
  ignoringNameWatch = true;
  suiteName.value = value;
  ignoringNameWatch = false;
}

function resetStateForSuiteChange(): void {
  if (pollIntervalId) {
    clearInterval(pollIntervalId);
    pollIntervalId = null;
  }
  settingsLoadedForSuite = null;
  scoringMethod.value = "exact_match";
  judgeCredentialId.value = "";
  judgeModel.value = "";
  temperature.value = props.initialTemperature ?? 0.7;
  reasoningEffort.value = props.initialReasoningEffort ?? "medium";
  runsPerTest.value = 1;
  selectedCredentialId.value = "";
  selectedModelIds.value = new Set();
  pendingModelIds.value = null;
  runError.value = null;
  setSystemPromptFromProp(props.suite.system_prompt ?? "");
  setSuiteNameFromProp(props.suite.name ?? "");
}

function debouncedSavePrompt(): void {
  suiteAutosave.schedulePrompt(props.suite.id, systemPrompt.value);
}

function debouncedSaveName(): void {
  suiteAutosave.scheduleName(props.suite.id, suiteName.value, props.suite.name);
}

watch(
  () => props.suite.system_prompt,
  (v) => {
    if (suiteAutosave.hasPendingPrompt(props.suite.id)) return;
    setSystemPromptFromProp(v ?? "");
  },
  { immediate: true, flush: "sync" },
);

watch(
  () => props.suite.name,
  (v) => {
    if (suiteAutosave.hasPendingName(props.suite.id)) return;
    setSuiteNameFromProp(v ?? "");
  },
  { immediate: true, flush: "sync" },
);

watch(
  systemPrompt,
  () => {
    if (ignoringPromptWatch) return;
    debouncedSavePrompt();
  },
  { flush: "sync" },
);

watch(
  suiteName,
  () => {
    if (ignoringNameWatch) return;
    debouncedSaveName();
  },
  { flush: "sync" },
);

async function loadCredentials(): Promise<void> {
  try {
    // A Model Router runs as its Auto model, the same as when a run comes from MCP or chat.
    credentials.value = await credentialsApi.listLLM();
    if (credentials.value.length > 0 && !selectedCredentialId.value) {
      const saved = props.lastRun?.credential_id ?? null;
      const resolved = aiDefaults.resolveCredentialId(credentials.value, {
        savedCredentialId: saved,
      });
      if (resolved && resolved === saved) pendingModelIds.value = props.lastRun?.models ?? [];
      selectedCredentialId.value = resolved ?? "";
    }
  } catch {
    credentials.value = [];
  }
}

async function loadModels(): Promise<void> {
  if (!selectedCredentialId.value) {
    models.value = [];
    return;
  }
  try {
    models.value = await credentialsApi.getModels(selectedCredentialId.value);
  } catch {
    models.value = [];
  }
  if (pendingModelIds.value) {
    const wanted = pendingModelIds.value;
    pendingModelIds.value = null;
    selectedModelIds.value = new Set(wanted.filter((id) => models.value.some((m) => m.id === id)));
  }
}

watch(
  selectedCredentialId,
  (id) => {
    if (id) emit("credential-changed", id);
    loadModels();
    selectedModelIds.value = new Set();
  },
  { immediate: true },
);

watch(
  () => props.suite.id,
  (newId, oldId) => {
    if (oldId && newId !== oldId) {
      void suiteAutosave.flush(oldId);
      resetStateForSuiteChange();
    }
    loadCredentials();
  },
  { immediate: true, flush: "sync" },
);

function toggleModel(id: string): void {
  const next = new Set(selectedModelIds.value);
  if (next.has(id)) {
    next.delete(id);
  } else {
    next.add(id);
  }
  selectedModelIds.value = next;
}

function openOptimizeDialog(): void {
  optimizeDialogOpen.value = true;
  pushOverlayState();
  optimizedPrompt.value = "";
  selectedOptimizeModelId.value =
    models.value.length > 0 ? models.value[0].id : "";
}

async function runOptimize(): Promise<void> {
  if (!selectedCredentialId.value || !selectedOptimizeModelId.value) return;
  const model = models.value.find((m) => m.id === selectedOptimizeModelId.value);
  if (!model) return;
  const suiteId = props.suite.id;
  isOptimizing.value = true;
  try {
    const res = await evalsApi.optimizePrompt(suiteId, {
      credential_id: selectedCredentialId.value,
      model: model.id,
      system_prompt: systemPrompt.value,
    });
    optimizedPrompt.value = res.optimized_prompt;
  } catch (e) {
    console.error("Optimize failed:", e);
    optimizedPrompt.value = systemPrompt.value;
  } finally {
    isOptimizing.value = false;
  }
}

function applyOptimizedPrompt(): void {
  systemPrompt.value = optimizedPrompt.value;
  optimizeDialogOpen.value = false;
}

function runErrorMessage(error: unknown): string {
  if (axios.isAxiosError(error)) {
    const detail: unknown = error.response?.data?.detail;
    if (typeof detail === "string" && detail) return detail;
    if (!error.response) return "Unable to reach the server. Check your connection and try again.";
  }
  return "Could not start the run. Try again.";
}

async function handleRunEvals(): Promise<void> {
  if (
    !selectedCredentialId.value ||
    selectedModelIds.value.size === 0 ||
    judgeIncomplete.value
  ) {
    return;
  }
  // Without a judge credential, LLM-as-Judge falls back to each model scoring itself.
  const suiteId = props.suite.id;
  const judged = isJudgeScoring.value && !!judgeCredentialId.value;
  runError.value = null;
  isRunning.value = true;
  try {
    const run = await evalsApi.runEvals(suiteId, {
      credential_id: selectedCredentialId.value,
      models: Array.from(selectedModelIds.value),
      scoring_method: scoringMethod.value,
      ...(isJudgeScoring.value
        ? {}
        : { temperature: temperature.value, reasoning_effort: reasoningEffort.value }),
      runs_per_test: runsPerTest.value,
      judge_credential_id: judged ? judgeCredentialId.value : null,
      judge_model: judged ? judgeModel.value.trim() : null,
    });
    emit("run-completed", run);
    if (run.status !== "completed") {
      pollIntervalId = setInterval(async () => {
        try {
          const updated = await evalsApi.getRun(run.id);
          emit("run-completed", updated);
          if (updated.status === "completed") {
            if (pollIntervalId) clearInterval(pollIntervalId);
            pollIntervalId = null;
          }
        } catch {
          if (pollIntervalId) clearInterval(pollIntervalId);
          pollIntervalId = null;
        }
      }, 1500);
    }
  } catch (error: unknown) {
    runError.value = runErrorMessage(error);
    console.error("Run failed:", error);
  } finally {
    isRunning.value = false;
  }
}
</script>

<template>
  <div class="h-full flex flex-col overflow-hidden border-r border-border/40">
    <div class="p-4 border-b border-border/40 shrink-0">
      <Label class="text-xs font-medium text-muted-foreground mb-2 block">
        Suite name
      </Label>
      <Input
        v-model="suiteName"
        data-testid="eval-suite-name"
        placeholder="Enter suite name..."
        class="font-medium"
      />
    </div>
    <div class="flex-1 min-h-0 overflow-y-auto pb-4">
      <div class="p-4 border-b border-border/40">
        <Label class="text-xs font-medium text-muted-foreground mb-2 block">
          System Prompt
        </Label>
        <Textarea
          :model-value="displaySystemPrompt"
          class="min-h-[120px] font-mono text-sm"
          placeholder="Enter your system prompt..."
          :rows="6"
          :disabled="isViewingHistory"
          @update:model-value="(v) => { if (!isViewingHistory) systemPrompt = v }"
        />
        <Button
          variant="outline"
          size="sm"
          class="mt-2 w-full"
          :disabled="isViewingHistory || !selectedCredentialId"
          @click="openOptimizeDialog"
        >
          Optimize Prompt
        </Button>
      </div>
      <div class="p-4 pb-2 space-y-4">
        <div>
          <Label class="text-xs font-medium text-muted-foreground mb-2 block">
            Credential
          </Label>
          <Select
            v-model="selectedCredentialId"
            :options="credentials.map((c) => ({ value: c.id, label: c.name }))"
            placeholder="Select credential"
          />
        </div>
        <div
          ref="modelsDropdownRef"
          class="relative"
        >
          <Label class="text-xs font-medium text-muted-foreground mb-2 block">
            Models
          </Label>
          <button
            type="button"
            class="relative w-full h-10 min-h-[44px] rounded-xl border border-border bg-background px-3 pr-10 text-sm text-left flex items-center focus:outline-none focus:ring-2 focus:ring-primary/20"
            @click="showModelsDropdown = !showModelsDropdown"
          >
            <span class="truncate text-muted-foreground">
              {{ selectedModelIds.size > 0
                ? `${selectedModelIds.size} selected`
                : "Select models" }}
            </span>
            <ChevronDown class="absolute right-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground pointer-events-none shrink-0" />
          </button>
          <div
            v-if="showModelsDropdown"
            class="absolute top-full left-0 right-0 mt-1 rounded-xl border border-border bg-card shadow-lg z-10 max-h-48 overflow-y-auto py-2"
          >
            <label
              v-for="m in models"
              :key="m.id"
              class="flex items-center gap-2 px-3 py-2 hover:bg-muted/50 cursor-pointer"
            >
              <input
                type="checkbox"
                :checked="selectedModelIds.has(m.id)"
                @change="toggleModel(m.id)"
              >
              <span class="text-sm">{{ m.name }}</span>
            </label>
          </div>
        </div>
        <div>
          <Label class="text-xs font-medium text-muted-foreground mb-2 block">
            Scoring Method
          </Label>
          <Select
            v-model="scoringMethod"
            :options="SCORING_OPTIONS.map((o) => ({ value: o.value, label: o.label }))"
          />
        </div>
        <EvalsJudgeFields
          v-if="isJudgeScoring"
          v-model:credential-id="judgeCredentialId"
          v-model:model="judgeModel"
        />
        <template v-else>
          <div>
            <Label class="text-xs font-medium text-muted-foreground mb-2 block">
              Temperature: {{ displayTemperature.toFixed(1) }}
            </Label>
            <input
              :value="displayTemperature"
              type="range"
              min="0"
              max="2"
              step="0.1"
              class="w-full h-6"
              :disabled="isViewingHistory"
              @input="(e) => { if (!isViewingHistory) temperature = parseFloat((e.target as HTMLInputElement).value) }"
            >
            <p class="text-xs text-muted-foreground mt-1">
              For non-reasoning models
            </p>
          </div>
          <div>
            <Label class="text-xs font-medium text-muted-foreground mb-2 block">
              Reasoning Effort
            </Label>
            <Select
              :model-value="displayReasoningEffort"
              :options="REASONING_EFFORT_OPTIONS.map((o) => ({ value: o.value, label: o.label }))"
              :disabled="isViewingHistory"
              @update:model-value="(v) => { if (!isViewingHistory) reasoningEffort = v as ReasoningEffort }"
            />
            <p class="text-xs text-muted-foreground mt-1">
              For reasoning models (GPT-5, o1, o3)
            </p>
          </div>
        </template>
        <div>
          <Label class="text-xs font-medium text-muted-foreground mb-2 block">
            Runs per test
          </Label>
          <Input
            :model-value="String(runsPerTest)"
            type="number"
            min="1"
            max="20"
            class="w-full"
            @update:model-value="(v) => { const n = parseInt(v, 10); runsPerTest = isNaN(n) ? 1 : Math.max(1, Math.min(20, n)); }"
          />
        </div>
      </div>
    </div>
    <div class="shrink-0 border-t border-border/40">
      <p
        v-if="runError"
        class="px-4 py-2 text-xs text-destructive"
        data-testid="eval-run-error"
      >
        {{ runError }}
      </p>
      <Button
        class="w-full"
        variant="gradient"
        :loading="isRunning"
        :disabled="props.isRunInProgress || !selectedCredentialId || selectedModelIds.size === 0 || (props.suite.test_cases?.length ?? 0) === 0 || judgeIncomplete"
        @click="handleRunEvals"
      >
        {{ showEditButton ? "Re-Run Evals" : "Run Evals" }}
      </Button>
    </div>
  </div>

  <Dialog
    :open="optimizeDialogOpen"
    title="Optimize Prompt"
    size="2xl"
    @close="optimizeDialogOpen = false"
  >
    <div class="space-y-4">
      <div>
        <Label class="text-xs font-medium text-muted-foreground mb-2 block">
          Model
        </Label>
        <Select
          v-model="selectedOptimizeModelId"
          :options="models.map((m) => ({ value: m.id, label: m.name }))"
          placeholder="Select model"
        />
      </div>
      <Button
        variant="outline"
        class="w-full"
        :loading="isOptimizing"
        :disabled="!selectedOptimizeModelId"
        @click="runOptimize"
      >
        Optimize
      </Button>
      <div v-if="optimizedPrompt">
        <Label class="text-xs font-medium text-muted-foreground mb-2 block">
          Optimized Prompt
        </Label>
        <Textarea
          v-model="optimizedPrompt"
          class="min-h-[200px] font-mono text-sm"
          :rows="12"
        />
      </div>
      <div class="flex gap-2 justify-end">
        <Button
          variant="outline"
          @click="optimizeDialogOpen = false"
        >
          Cancel
        </Button>
        <Button
          :disabled="!optimizedPrompt"
          @click="applyOptimizedPrompt"
        >
          Apply
        </Button>
      </div>
    </div>
  </Dialog>
</template>
