import type { NodeResult } from "@/types/workflow";

/** The review page of a step that waits for a person. */
export function getHitlReviewUrl(output: unknown): string | null {
  const reviewUrl = (output as { reviewUrl?: unknown } | null | undefined)?.reviewUrl;
  return typeof reviewUrl === "string" ? reviewUrl : null;
}

/** The first review page among the steps of a run. */
export function firstReviewUrl(results: readonly Pick<NodeResult, "output">[]): string | null {
  for (const node of results) {
    const url = getHitlReviewUrl(node.output);
    if (url) return url;
  }
  return null;
}
