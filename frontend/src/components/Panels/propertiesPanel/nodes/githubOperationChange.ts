import type { NodeData } from "@/types/workflow";

const GITHUB_ISSUE_LIST_OPERATIONS = new Set<string>([
  "listIssues",
  "getRepositoryIssues",
  "getUserIssues",
]);

const GITHUB_PULL_REQUEST_LIST_OPERATIONS = new Set<string>([
  "listPullRequests",
  "getRepositoryPullRequests",
]);

const GITHUB_ISSUE_SORT_VALUES = new Set(["created", "updated", "comments"]);
const GITHUB_PULL_REQUEST_SORT_VALUES = new Set([
  "created",
  "updated",
  "popularity",
  "long-running",
]);

export interface GitHubOperationChangePatch {
  githubOperation: NodeData["githubOperation"];
  githubSort?: string;
}

function allowedSortValues(operation: string | undefined): ReadonlySet<string> | null {
  if (!operation) return null;
  if (GITHUB_ISSUE_LIST_OPERATIONS.has(operation)) return GITHUB_ISSUE_SORT_VALUES;
  if (GITHUB_PULL_REQUEST_LIST_OPERATIONS.has(operation)) return GITHUB_PULL_REQUEST_SORT_VALUES;
  return null;
}

/** Return the `githubSort` value to keep when switching to `operation`. */
export function githubSortForOperation(
  operation: string | undefined,
  currentSort: string | undefined,
): string {
  const value = currentSort ?? "";
  const trimmed = value.trim();
  if (!trimmed || trimmed.startsWith("$")) return value;
  const allowed = allowedSortValues(operation);
  if (!allowed || allowed.has(value)) return value;
  return "";
}

/** Build the single node-data patch for changing a GitHub node's operation. */
export function githubOperationChangePatch(
  operation: NodeData["githubOperation"],
  currentSort: string | undefined,
): GitHubOperationChangePatch {
  const nextSort = githubSortForOperation(operation, currentSort);
  if (nextSort !== (currentSort ?? "")) {
    return { githubOperation: operation, githubSort: nextSort };
  }
  return { githubOperation: operation };
}
