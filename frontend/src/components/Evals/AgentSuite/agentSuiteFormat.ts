import axios from "axios";

import type { AgentBaseline, AgentThresholds, ToolKind } from "@/types/evals";
import type { Workflow } from "@/types/workflow";
import { TOOL_INPUT_HANDLE, isBlockedAsTool } from "@/lib/canvasConnectionRules";

export const EMPTY_THRESHOLDS: AgentThresholds = {
  latency_ms: null,
  cost_usd: null,
  total_tokens: null,
  tool_calls: null,
};

export const RUN_LIMIT_OPTIONS = [10, 20, 50];

const DASH = "—";

export function formatMs(value: number | null | undefined): string {
  if (value === null || value === undefined) return DASH;
  if (value >= 1000) return `${(value / 1000).toFixed(value >= 10000 ? 1 : 2)} s`;
  return `${Math.round(value)} ms`;
}

export function formatUsd(value: number | null | undefined): string {
  if (value === null || value === undefined) return DASH;
  if (value > 0 && value < 0.0001) return "<$0.0001";
  return `$${value.toFixed(4)}`;
}

export function formatCount(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined) return DASH;
  return value.toLocaleString(undefined, {
    minimumFractionDigits: 0,
    maximumFractionDigits: digits,
  });
}

export function formatDeltaPct(value: number | null | undefined): string {
  if (value === null || value === undefined) return "";
  if (value === 0) return "0%";
  return `${value > 0 ? "+" : "−"}${Math.abs(value).toFixed(Math.abs(value) < 10 ? 1 : 0)}%`;
}

export function formatRunTime(iso: string): string {
  return new Date(iso).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** Nodes wired to the agent's tool input, which the agent calls as tools, in edge order. */
export function nodeToolLabels(workflow: Pick<Workflow, "nodes" | "edges">, agentNodeId: string): string[] {
  const byId = new Map(workflow.nodes.map((node) => [node.id, node]));
  const labels: string[] = [];
  for (const edge of workflow.edges) {
    if (edge.target !== agentNodeId || edge.targetHandle !== TOOL_INPUT_HANDLE) continue;
    const node = byId.get(edge.source);
    if (!node || isBlockedAsTool(node.type)) continue;
    labels.push(node.data.label || node.id);
  }
  return labels;
}

/** Where a saved baseline came from; one saved before sources existed is the latest runs. */
export function baselineSourceLabel(baseline: Pick<AgentBaseline, "source">): string {
  if (baseline.source === "manual") return "entered manually";
  if (baseline.source === "suite_run") return "from a suite run";
  return "from the latest runs";
}

export function traceLink(traceId: string): { path: string; query: Record<string, string> } {
  return { path: "/", query: { tab: "traces", traceId } };
}

function formatValidationLoc(loc: unknown): string {
  if (!Array.isArray(loc)) return "";
  return loc
    .map((part) => String(part))
    .filter(
      (part, index) => !(index === 0 && (part === "body" || part === "query" || part === "path")),
    )
    .join(".");
}

export function apiErrorText(error: unknown, fallback: string): string {
  const detail: unknown = axios.isAxiosError(error) ? error.response?.data?.detail : null;
  if (typeof detail === "string" && detail.trim()) {
    return detail;
  }
  if (Array.isArray(detail)) {
    const messages: string[] = [];
    for (const item of detail) {
      if (typeof item === "string" && item.trim()) {
        messages.push(item.trim());
        continue;
      }
      if (item && typeof item === "object" && "msg" in item) {
        const msg = (item as { msg?: unknown }).msg;
        if (typeof msg !== "string" || !msg.trim()) continue;
        const loc = formatValidationLoc((item as { loc?: unknown }).loc);
        messages.push(loc ? `${loc}: ${msg.trim()}` : msg.trim());
      }
    }
    const unique = Array.from(new Set(messages));
    if (unique.length > 0) {
      return unique.join("; ");
    }
  }
  return fallback;
}

export interface ThresholdValidationRule {
  label: string;
  integer: boolean;
  positive: boolean;
}

export interface ThresholdValidationResult {
  value: number | null;
  error: string | null;
}

const DECIMAL_NUMBER_RE = /^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/;
const INTEGER_RE = /^[+-]?\d+$/;

export function validateThresholdInput(
  raw: string,
  rule: ThresholdValidationRule,
): ThresholdValidationResult {
  const trimmed = raw.trim();
  if (trimmed === "") {
    return { value: null, error: `${rule.label} is required when enabled` };
  }

  if (rule.integer) {
    if (!INTEGER_RE.test(trimmed)) {
      return {
        value: null,
        error: `${rule.label} must be a whole number of ${rule.positive ? 1 : 0} or more`,
      };
    }
    const parsed = Number(trimmed);
    const min = rule.positive ? 1 : 0;
    if (!Number.isSafeInteger(parsed) || parsed < min) {
      return {
        value: null,
        error: `${rule.label} must be a whole number of ${min} or more`,
      };
    }
    return { value: parsed, error: null };
  }

  if (!DECIMAL_NUMBER_RE.test(trimmed)) {
    return {
      value: null,
      error: rule.positive
        ? `${rule.label} must be greater than 0`
        : `${rule.label} must be 0 or greater`,
    };
  }
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed) || (rule.positive ? parsed <= 0 : parsed < 0)) {
    return {
      value: null,
      error: rule.positive
        ? `${rule.label} must be greater than 0`
        : `${rule.label} must be 0 or greater`,
    };
  }
  return { value: parsed, error: null };
}

export const TOOL_KIND_LABELS: Record<ToolKind, string> = {
  tool: "Tool",
  mcp: "MCP",
  sub_agent: "Sub-agent",
  sub_workflow: "Sub-workflow",
  skill: "Skill",
  node: "Node",
  review: "Review",
};

export function toolKey(kind: ToolKind, name: string): string {
  return `${kind}:${name}`;
}

export function inputText(value: unknown): string {
  if (value === null || value === undefined) return "";
  return typeof value === "string" ? value : JSON.stringify(value);
}

/** A value that was not text in the previous run goes back as JSON when it still parses. */
export function parseInputValue(previous: unknown, text: string): unknown {
  if (previous === undefined || typeof previous === "string") return text;
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}
