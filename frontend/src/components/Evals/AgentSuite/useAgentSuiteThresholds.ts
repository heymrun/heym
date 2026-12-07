import { computed, reactive, watch, type Ref } from "vue";

import { validateWholeNumber } from "@/components/Panels/propertiesPanel/wholeNumberSetting";
import type { AgentThresholds } from "@/types/evals";

export type AgentThresholdKey = keyof AgentThresholds;

interface AgentThresholdRule {
  label: string;
  integer: boolean;
  /** Inclusive minimum for typed input. */
  min: number;
}

/** Validation rules for the Checks step, aligned with `AgentThresholdsModel`. */
export const AGENT_SUITE_THRESHOLD_RULES: Record<AgentThresholdKey, AgentThresholdRule> = {
  latency_ms: { label: "Latency", integer: true, min: 1 },
  cost_usd: { label: "Cost", integer: false, min: 0 },
  total_tokens: { label: "Total tokens", integer: true, min: 1 },
  tool_calls: { label: "Tool calls", integer: true, min: 0 },
};

const THRESHOLD_KEYS = Object.keys(AGENT_SUITE_THRESHOLD_RULES) as AgentThresholdKey[];

export interface UseAgentSuiteThresholdsOptions {
  thresholds: Ref<AgentThresholds>;
  onThresholds: (value: AgentThresholds) => void;
  onValid: (valid: boolean) => void;
}

export interface UseAgentSuiteThresholdsResult {
  drafts: Record<AgentThresholdKey, string>;
  errors: Ref<Record<AgentThresholdKey, string | null>>;
  isValid: Ref<boolean>;
  setThreshold: (key: AgentThresholdKey, raw: string) => void;
}

function formatValue(value: number | null): string {
  return value === null ? "" : String(value);
}

/** Cost stays a float: any finite number of 0 or more, decimals included. */
function validateCost(raw: string): string | null {
  const trimmed = raw.trim();
  if (trimmed === "") return "Cost must be 0 or more";
  if (!/^[+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(trimmed)) {
    return "Cost must be 0 or more";
  }
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed) || parsed < 0) return "Cost must be 0 or more";
  return null;
}

/**
 * Drafts and validation for the Agent Suite Checks step.
 *
 * Keeps what the user typed, shows an inline error under the field, and only
 * emits valid values — so an enabled field with invalid input (including an
 * empty box) blocks Create / Save. Values the user never typed — a fractional
 * latency saved through Chat, a suggested cost with 6 decimals — are never
 * validated and stay saveable.
 */
export function useAgentSuiteThresholds(
  options: UseAgentSuiteThresholdsOptions,
): UseAgentSuiteThresholdsResult {
  const drafts = reactive<Record<AgentThresholdKey, string>>({
    latency_ms: formatValue(options.thresholds.value.latency_ms),
    cost_usd: formatValue(options.thresholds.value.cost_usd),
    total_tokens: formatValue(options.thresholds.value.total_tokens),
    tool_calls: formatValue(options.thresholds.value.tool_calls),
  });
  const touched = reactive<Record<AgentThresholdKey, boolean>>({
    latency_ms: false,
    cost_usd: false,
    total_tokens: false,
    tool_calls: false,
  });
  const baselines: Record<AgentThresholdKey, string> = { ...drafts };

  watch(
    () => options.thresholds.value,
    (next) => {
      for (const key of THRESHOLD_KEYS) {
        const formatted = formatValue(next[key]);
        if (formatted !== baselines[key]) {
          baselines[key] = formatted;
          drafts[key] = formatted;
          touched[key] = false;
        }
      }
    },
    { flush: "sync" },
  );

  function validateField(key: AgentThresholdKey): string | null {
    // A disabled field has nothing to validate, and a value the user never
    // typed must stay saveable: only typed input is validated.
    if (options.thresholds.value[key] === null || !touched[key]) return null;
    const rule = AGENT_SUITE_THRESHOLD_RULES[key];
    if (!rule.integer) return validateCost(drafts[key]);
    return validateWholeNumber(drafts[key], { min: rule.min, fieldName: rule.label }).error;
  }

  const errors = computed<Record<AgentThresholdKey, string | null>>(() => ({
    latency_ms: validateField("latency_ms"),
    cost_usd: validateField("cost_usd"),
    total_tokens: validateField("total_tokens"),
    tool_calls: validateField("tool_calls"),
  }));

  const isValid = computed<boolean>(() =>
    THRESHOLD_KEYS.every((key) => errors.value[key] === null),
  );

  watch(isValid, (valid) => options.onValid(valid), { immediate: true, flush: "sync" });

  function setThreshold(key: AgentThresholdKey, raw: string): void {
    if (options.thresholds.value[key] === null) return;
    drafts[key] = raw;
    touched[key] = true;
    const rule = AGENT_SUITE_THRESHOLD_RULES[key];
    if (rule.integer) {
      const validation = validateWholeNumber(raw, { min: rule.min, fieldName: rule.label });
      if (!validation.isValid || validation.value === null) return;
      options.onThresholds({ ...options.thresholds.value, [key]: validation.value });
      return;
    }
    if (validateCost(raw) !== null) return;
    options.onThresholds({ ...options.thresholds.value, [key]: Number(raw.trim()) });
  }

  return { drafts, errors, isValid, setThreshold };
}
