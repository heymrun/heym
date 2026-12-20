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

const GITHUB_LIST_OPERATIONS = new Set<string>([
  ...GITHUB_ISSUE_LIST_OPERATIONS,
  ...GITHUB_PULL_REQUEST_LIST_OPERATIONS,
]);

const GITHUB_ISSUE_SORT_VALUES = new Set(["created", "updated", "comments"]);
const GITHUB_PULL_REQUEST_SORT_VALUES = new Set([
  "created",
  "updated",
  "popularity",
  "long-running",
]);
const GITHUB_LIST_STATE_VALUES = new Set(["open", "closed", "all"]);
const GITHUB_UPDATE_ISSUE_STATE_VALUES = new Set(["open", "closed"]);

export interface GitHubOperationChangePatch {
  githubOperation: NodeData["githubOperation"];
  githubSort?: string;
  githubState?: string;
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

/** Return the `githubState` value to keep when switching to `operation`. */
export function githubStateForOperation(
  operation: string | undefined,
  currentState: string | undefined,
  previousOperation?: string | undefined,
): string {
  const value = currentState ?? "";
  const trimmed = value.trim();
  if (!trimmed || trimmed.startsWith("$")) return value;
  if (operation === "updateIssue") {
    // List filters must not carry into Edit Issue, even when both share "open"/"closed".
    if (previousOperation && GITHUB_LIST_OPERATIONS.has(previousOperation)) return "";
    return GITHUB_UPDATE_ISSUE_STATE_VALUES.has(value) ? value : "";
  }
  if (operation && GITHUB_LIST_OPERATIONS.has(operation)) {
    return GITHUB_LIST_STATE_VALUES.has(value) ? value : "";
  }
  return value;
}

/** Build the single node-data patch for changing a GitHub node's operation. */
export function githubOperationChangePatch(
  operation: NodeData["githubOperation"],
  currentSort: string | undefined,
  currentState?: string | undefined,
  previousOperation?: NodeData["githubOperation"],
): GitHubOperationChangePatch {
  const patch: GitHubOperationChangePatch = { githubOperation: operation };
  const nextSort = githubSortForOperation(operation, currentSort);
  if (nextSort !== (currentSort ?? "")) {
    patch.githubSort = nextSort;
  }
  const nextState = githubStateForOperation(operation, currentState, previousOperation);
  if (nextState !== (currentState ?? "")) {
    patch.githubState = nextState;
  }
  return patch;
}
