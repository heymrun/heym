import type { CredentialListItem, LLMModel } from "@/types/credential";
import type { ReasoningEffort } from "@/types/workflow";

const EFFORT_ORDER: ReasoningEffort[] = ["none", "low", "medium", "high", "xhigh", "max"];

/**
 * The effort a model runs with when the node holds one it does not offer: the closest lower one,
 * as `agent_platform_thinking_level` picks it on the server. Empty means the model's default.
 */
export function effortForModel(
  stored: ReasoningEffort | undefined,
  offered: ReasoningEffort[],
): ReasoningEffort | "" {
  if (!stored || offered.length === 0) return "";
  const rank = EFFORT_ORDER.indexOf(stored);
  const reachable = offered.filter((effort) => EFFORT_ORDER.indexOf(effort) <= rank);
  return reachable[reachable.length - 1] ?? offered[0];
}

/** The model to preselect without a preference: the provider's default, else the last listed. */
export function defaultModelId(models: LLMModel[]): string {
  const marked = models.find((model) => model.is_default);
  return (marked ?? models[models.length - 1])?.id ?? "";
}

/**
 * True when a model ID may be typed. Google's Agent Platform does not list its models for an API
 * key, so Heym offers a short list of its own and a newer model has to be typed.
 */
export function acceptsTypedModelId(credential: CredentialListItem | undefined): boolean {
  return credential?.type === "google" && !!credential.public_fields?.project_id;
}
