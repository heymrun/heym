<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { RefreshCw } from "lucide-vue-next";

import AgentSuiteToolAssertions from "@/components/Evals/AgentSuite/AgentSuiteToolAssertions.vue";
import {
  baselineSourceLabel,
  formatCount,
  formatMs,
  formatRunTime,
  formatUsd,
} from "@/components/Evals/AgentSuite/agentSuiteFormat";
import { validateWholeNumber } from "@/components/Panels/propertiesPanel/wholeNumberSetting";
import Button from "@/components/ui/Button.vue";
import Input from "@/components/ui/Input.vue";
import type { AgentBaseline, AgentThresholds, AgentToolUsage, ToolAssertion } from "@/types/evals";

type ThresholdKey = keyof AgentThresholds;

interface Props {
  tools: AgentToolUsage[];
  runCount: number;
  assertions: ToolAssertion[];
  thresholds: AgentThresholds;
  suggested: AgentThresholds;
  baseline: AgentBaseline | null;
  /** The snapshot a saved suite compares against; absent while creating one. */
  savedBaseline?: AgentBaseline | null;
  refreshing?: boolean;
}

const props = withDefaults(defineProps<Props>(), { savedBaseline: null, refreshing: false });

const emit = defineEmits<{
  (e: "update:assertions", value: ToolAssertion[]): void;
  (e: "update:thresholds", value: AgentThresholds): void;
  (e: "update:valid", value: boolean): void;
  (e: "refresh-baseline"): void;
}>();

interface ThresholdFieldConfig {
  key: ThresholdKey;
  label: string;
  unit: string;
  wholeNumber: boolean;
  min: number;
  step: string;
  baselineText: (baseline: AgentBaseline) => string;
}

const THRESHOLD_FIELDS: ThresholdFieldConfig[] = [
  {
    key: "latency_ms",
    label: "Latency",
    unit: "ms",
    wholeNumber: true,
    min: 1,
    step: "1",
    baselineText: (b) => `Baseline p95 ${formatMs(b.latency_p95_ms)}`,
  },
  {
    key: "cost_usd",
    label: "Cost",
    unit: "USD",
    wholeNumber: false,
    min: 0,
    step: "0.0001",
    baselineText: (b) => `Baseline p95 ${formatUsd(b.cost_p95_usd)}`,
  },
  {
    key: "total_tokens",
    label: "Total tokens",
    unit: "tokens",
    wholeNumber: true,
    min: 1,
    step: "1",
    baselineText: (b) => `Baseline p95 ${formatCount(b.tokens_p95)}`,
  },
  {
    key: "tool_calls",
    label: "Tool calls",
    unit: "calls",
    wholeNumber: true,
    min: 0,
    step: "1",
    baselineText: (b) => `Baseline max ${formatCount(b.tool_calls_max)}`,
  },
];

const DECIMAL_RE = /^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/;

function validateCostInput(raw: string): { isValid: boolean; value: number | null; error: string | null } {
  const trimmed = raw.trim();
  if (trimmed === "" || !DECIMAL_RE.test(trimmed)) {
    return { isValid: false, value: null, error: "Cost must be 0 or more" };
  }
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed) || parsed < 0) {
    return { isValid: false, value: null, error: "Cost must be 0 or more" };
  }
  return { isValid: true, value: parsed, error: null };
}

const draftInputs = ref<Partial<Record<ThresholdKey, string>>>({});
const fieldErrors = ref<Partial<Record<ThresholdKey, string>>>({});
let internalUpdateKey: ThresholdKey | null = null;

const hasErrors = computed((): boolean => Object.keys(fieldErrors.value).length > 0);

watch(
  hasErrors,
  (invalid) => {
    emit("update:valid", !invalid);
  },
  { immediate: true, flush: "sync" },
);

watch(
  () => props.thresholds,
  (next, prev) => {
    for (const field of THRESHOLD_FIELDS) {
      if (field.key === internalUpdateKey) continue;
      if (next[field.key] === null || next[field.key] !== prev?.[field.key]) {
        delete draftInputs.value[field.key];
        delete fieldErrors.value[field.key];
      }
    }
  },
  { deep: true, flush: "sync" },
);

function inputDisplayValue(key: ThresholdKey): string {
  const draft = draftInputs.value[key];
  if (draft !== undefined) return draft;
  const val = props.thresholds[key];
  return val === null ? "" : String(val);
}

function toggleThreshold(key: ThresholdKey, enabled: boolean): void {
  const fallback = key === "cost_usd" ? 0.01 : 1;
  delete draftInputs.value[key];
  delete fieldErrors.value[key];
  if (enabled) {
    const suggested = props.suggested[key];
    const field = THRESHOLD_FIELDS.find((f) => f.key === key);
    const validSuggested =
      suggested !== null &&
      suggested !== undefined &&
      (!field || suggested >= field.min);
    emit("update:thresholds", {
      ...props.thresholds,
      [key]: validSuggested ? suggested : fallback,
    });
    return;
  }
  emit("update:thresholds", {
    ...props.thresholds,
    [key]: null,
  });
}

function setThreshold(field: ThresholdFieldConfig, raw: string): void {
  draftInputs.value = { ...draftInputs.value, [field.key]: raw };
  const result = field.wholeNumber
    ? validateWholeNumber(raw, { min: field.min, fieldName: field.label })
    : validateCostInput(raw);
  if (!result.isValid || result.value === null) {
    fieldErrors.value = {
      ...fieldErrors.value,
      [field.key]: result.error ?? `${field.label} is invalid`,
    };
    return;
  }
  const nextErrors = { ...fieldErrors.value };
  delete nextErrors[field.key];
  fieldErrors.value = nextErrors;
  internalUpdateKey = field.key;
  try {
    emit("update:thresholds", { ...props.thresholds, [field.key]: result.value });
  } finally {
    internalUpdateKey = null;
  }
}
</script>

<template>
  <div class="space-y-6">
    <AgentSuiteToolAssertions
      :tools="tools"
      :run-count="runCount"
      :assertions="assertions"
      @update:assertions="(value) => emit('update:assertions', value)"
    />

    <section>
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h3 class="text-sm font-medium text-foreground">
          Thresholds
        </h3>
        <div
          v-if="savedBaseline"
          class="flex items-center gap-2 text-xs text-muted-foreground"
        >
          <span v-if="savedBaseline.captured_at">
            Saved baseline: {{ formatRunTime(savedBaseline.captured_at) }} ·
            {{ baselineSourceLabel(savedBaseline) }}
          </span>
          <Button
            variant="outline"
            size="sm"
            class="gap-1.5"
            :loading="refreshing"
            data-testid="agent-suite-refresh-baseline"
            @click="emit('refresh-baseline')"
          >
            <RefreshCw class="h-3.5 w-3.5" />
            Use latest runs as baseline
          </Button>
        </div>
      </div>
      <p class="mb-3 mt-1 text-xs text-muted-foreground">
        Upper bounds per run, suggested 20% above the baseline. A run of an unpriced model skips
        the cost check.
      </p>
      <div class="divide-y divide-border/40 rounded-xl border border-border/60">
        <div
          v-for="field in THRESHOLD_FIELDS"
          :key="field.key"
          class="px-3 py-2.5"
        >
          <div class="flex flex-wrap items-center gap-3">
            <label class="flex w-40 cursor-pointer items-center gap-2 text-sm text-foreground">
              <input
                type="checkbox"
                :checked="thresholds[field.key] !== null"
                :data-testid="`agent-suite-threshold-${field.key}`"
                @change="toggleThreshold(field.key, ($event.target as HTMLInputElement).checked)"
              >
              {{ field.label }}
            </label>
            <div class="flex items-center gap-2">
              <span class="text-xs text-muted-foreground">≤</span>
              <Input
                :model-value="inputDisplayValue(field.key)"
                type="number"
                :min="String(field.min)"
                :step="field.step"
                class="w-32"
                :class="fieldErrors[field.key] ? 'border-destructive focus-visible:ring-destructive' : ''"
                :disabled="thresholds[field.key] === null"
                :data-testid="`agent-suite-threshold-input-${field.key}`"
                @update:model-value="(v) => setThreshold(field, v)"
              />
              <span class="text-xs text-muted-foreground">{{ field.unit }}</span>
            </div>
            <span
              v-if="baseline && baseline.run_count > 0"
              class="ml-auto text-xs text-muted-foreground"
            >
              {{ field.baselineText(baseline) }}
            </span>
          </div>
          <p
            v-if="fieldErrors[field.key]"
            class="mt-1 pl-40 text-xs text-destructive"
            :data-testid="`agent-suite-threshold-error-${field.key}`"
          >
            {{ fieldErrors[field.key] }}
          </p>
        </div>
      </div>
    </section>
  </div>
</template>
