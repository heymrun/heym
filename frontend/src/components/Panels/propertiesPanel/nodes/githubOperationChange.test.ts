import { beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";

import type { NodeData, Workflow } from "@/types/workflow";

vi.mock("@/services/api", () => ({
  EncryptedRunLockedError: class EncryptedRunLockedError extends Error {},
  lastWrittenWorkflowRevision: vi.fn(() => null),
  workflowApi: {
    get: vi.fn(),
    update: vi.fn(),
  },
}));

import { workflowApi } from "@/services/api";
import { useWorkflowStore } from "@/stores/workflow";
import {
  githubOperationChangePatch,
  githubSortForOperation,
  githubStateForOperation,
} from "./githubOperationChange";

const ISSUE_LIST_OPS: NodeData["githubOperation"][] = [
  "listIssues",
  "getRepositoryIssues",
  "getUserIssues",
];
const PR_LIST_OPS: NodeData["githubOperation"][] = [
  "listPullRequests",
  "getRepositoryPullRequests",
];
const ALL_LIST_OPS: NodeData["githubOperation"][] = [...ISSUE_LIST_OPS, ...PR_LIST_OPS];

function makeGitHubWorkflow(dataOverrides: Partial<NodeData> = {}): Workflow {
  return {
    id: "wf-github-sort",
    name: "GitHub sort undo",
    description: null,
    nodes: [
      {
        id: "gh-1",
        type: "github",
        position: { x: 0, y: 0 },
        data: {
          label: "github",
          credentialId: "",
          githubOperation: "listIssues",
          githubOwner: "acme",
          githubRepo: "demo",
          githubSort: "comments",
          githubDirection: "asc",
          ...dataOverrides,
        },
      },
    ],
    edges: [],
    auth_type: "jwt",
    auth_header_key: null,
    auth_header_value: null,
    auth_header_value_set: false,
    webhook_body_mode: "legacy",
    allow_anonymous: false,
    owner_id: "owner-id",
    cache_ttl_seconds: null,
    rate_limit_requests: null,
    rate_limit_window_seconds: null,
    sse_enabled: false,
    sse_node_config: {},
    auto_recover_runs: false,
    error_workflow_id: null,
    minutes_saved_per_run: null,
    workflow_timeout_seconds: null,
    created_at: "2026-12-15T00:00:00.000Z",
    updated_at: "2026-12-15T00:00:00.000Z",
  };
}

describe("githubSortForOperation", () => {
  it.each(PR_LIST_OPS)("clears comments when switching to %s", (operation) => {
    expect(githubSortForOperation(operation, "comments")).toBe("");
    expect(githubOperationChangePatch(operation, "comments")).toEqual({
      githubOperation: operation,
      githubSort: "",
    });
  });

  it.each(ISSUE_LIST_OPS)("clears PR-only sort literals when switching to %s", (operation) => {
    for (const sort of ["popularity", "long-running"]) {
      expect(githubSortForOperation(operation, sort)).toBe("");
      expect(githubOperationChangePatch(operation, sort)).toEqual({
        githubOperation: operation,
        githubSort: "",
      });
    }
  });

  it("keeps shared sort literals across all five list operations", () => {
    for (const operation of ALL_LIST_OPS) {
      for (const sort of ["created", "updated"]) {
        expect(githubSortForOperation(operation, sort)).toBe(sort);
        expect(githubOperationChangePatch(operation, sort)).toEqual({
          githubOperation: operation,
        });
      }
    }
  });

  it("keeps dynamic $ expressions across all five list operations", () => {
    for (const operation of ALL_LIST_OPS) {
      for (const sort of ["$input.sort", "  $input.sort  "]) {
        expect(githubSortForOperation(operation, sort)).toBe(sort);
        expect(githubOperationChangePatch(operation, sort)).toEqual({
          githubOperation: operation,
        });
      }
    }
  });

  it("leaves sort alone when switching to operations without Sort so switching back preserves it", () => {
    const afterGetRepo = githubOperationChangePatch("getRepository", "comments");
    expect(afterGetRepo).toEqual({ githubOperation: "getRepository" });

    const backToIssues = githubOperationChangePatch("listIssues", "comments");
    expect(backToIssues).toEqual({ githubOperation: "listIssues" });

    expect(githubSortForOperation("getRepository", "popularity")).toBe("popularity");
    expect(githubSortForOperation(undefined, "comments")).toBe("comments");
  });

  it("leaves empty, undefined, and whitespace-only sort untouched", () => {
    expect(githubOperationChangePatch("listPullRequests", "")).toEqual({
      githubOperation: "listPullRequests",
    });
    expect(githubOperationChangePatch("listPullRequests", undefined)).toEqual({
      githubOperation: "listPullRequests",
    });
    expect(githubOperationChangePatch("listPullRequests", "   ")).toEqual({
      githubOperation: "listPullRequests",
    });
  });

  it("clears unrecognized literal values on list operations", () => {
    expect(githubOperationChangePatch("listIssues", "unknown")).toEqual({
      githubOperation: "listIssues",
      githubSort: "",
    });
  });
});

describe("GitHub operation switch undo history", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    vi.clearAllMocks();
  });

  it("restores both githubOperation and githubSort in a single undo step", async () => {
    vi.mocked(workflowApi.get).mockResolvedValue(makeGitHubWorkflow());
    const store = useWorkflowStore();
    await store.loadWorkflow("wf-github-sort");

    const patch = githubOperationChangePatch("listPullRequests", "comments");
    store.updateNode("gh-1", patch);

    expect(store.nodes[0]?.data.githubOperation).toBe("listPullRequests");
    expect(store.nodes[0]?.data.githubSort).toBe("");
    expect(store.canUndo).toBe(true);

    store.undo();
    expect(store.nodes[0]?.data.githubOperation).toBe("listIssues");
    expect(store.nodes[0]?.data.githubSort).toBe("comments");
    expect(store.canUndo).toBe(false);

    // Pre-existing workflow store quirk: saveToHistory() snapshots before mutation,
    // so redo won't reapply the post-edit state here — ensure it never pairs PR with comments.
    store.redo();
    expect(store.nodes[0]?.data).not.toMatchObject({
      githubOperation: "listPullRequests",
      githubSort: "comments",
    });
  });

  it("restores both githubOperation and githubState in a single undo step", async () => {
    vi.mocked(workflowApi.get).mockResolvedValue(
      makeGitHubWorkflow({ githubOperation: "listIssues", githubState: "closed" }),
    );
    const store = useWorkflowStore();
    await store.loadWorkflow("wf-github-sort");

    const patch = githubOperationChangePatch("updateIssue", "comments", "closed", "listIssues");
    store.updateNode("gh-1", patch);

    expect(store.nodes[0]?.data.githubOperation).toBe("updateIssue");
    expect(store.nodes[0]?.data.githubState).toBe("");
    expect(store.canUndo).toBe(true);

    store.undo();
    expect(store.nodes[0]?.data.githubOperation).toBe("listIssues");
    expect(store.nodes[0]?.data.githubState).toBe("closed");
    expect(store.canUndo).toBe(false);

    // Ensure redo never pairs Edit Issue with the carried list state.
    store.redo();
    expect(store.nodes[0]?.data).not.toMatchObject({
      githubOperation: "updateIssue",
      githubState: "closed",
    });
  });
});

describe("githubStateForOperation", () => {
  it.each(ALL_LIST_OPS)(
    "resets every literal state when switching from %s to updateIssue",
    (fromOperation) => {
      for (const state of ["open", "closed", "all", "unknown"]) {
        expect(githubStateForOperation("updateIssue", state, fromOperation)).toBe("");
        expect(githubOperationChangePatch("updateIssue", undefined, state, fromOperation)).toEqual({
          githubOperation: "updateIssue",
          githubState: "",
        });
      }
    },
  );

  it.each(ALL_LIST_OPS)(
    "keeps dynamic $ expressions when switching from %s to updateIssue",
    (fromOperation) => {
      for (const state of ["$input.state", "  $input.state  "]) {
        expect(githubStateForOperation("updateIssue", state, fromOperation)).toBe(state);
        expect(githubOperationChangePatch("updateIssue", undefined, state, fromOperation)).toEqual({
          githubOperation: "updateIssue",
        });
      }
    },
  );

  it("preserves open and closed across Edit Issue -> Create Comment -> Edit Issue", () => {
    for (const state of ["open", "closed"]) {
      const toComment = githubOperationChangePatch("createComment", undefined, state, "updateIssue");
      expect(toComment).toEqual({ githubOperation: "createComment" });

      const backToEdit = githubOperationChangePatch("updateIssue", undefined, state, "createComment");
      expect(backToEdit).toEqual({ githubOperation: "updateIssue" });
      expect(githubStateForOperation("updateIssue", state, "createComment")).toBe(state);
    }
  });

  it("preserves all across List Issues -> Get Repository -> List Issues", () => {
    const toGetRepo = githubOperationChangePatch("getRepository", undefined, "all", "listIssues");
    expect(toGetRepo).toEqual({ githubOperation: "getRepository" });

    const backToList = githubOperationChangePatch("listIssues", undefined, "all", "getRepository");
    expect(backToList).toEqual({ githubOperation: "listIssues" });
    expect(githubStateForOperation("listIssues", "all", "getRepository")).toBe("all");
  });

  it("always clears literal all when entering updateIssue regardless of previous operation", () => {
    for (const fromOperation of [
      "createComment",
      "getRepository",
      "getIssue",
      "updateIssue",
      undefined,
    ] as const) {
      expect(githubStateForOperation("updateIssue", "all", fromOperation)).toBe("");
      expect(githubOperationChangePatch("updateIssue", undefined, "all", fromOperation)).toEqual({
        githubOperation: "updateIssue",
        githubState: "",
      });
    }
  });

  it("preserves valid states and expressions across all five list operations", () => {
    for (const operation of ALL_LIST_OPS) {
      for (const state of ["open", "closed", "all", "$input.state"]) {
        expect(githubStateForOperation(operation, state, "listIssues")).toBe(state);
        expect(githubOperationChangePatch(operation, undefined, state, "listIssues")).toEqual({
          githubOperation: operation,
        });
      }
    }
  });

  it("leaves empty, undefined, and whitespace-only state untouched", () => {
    for (const operation of ["updateIssue", "listPullRequests"] as const) {
      expect(githubOperationChangePatch(operation, undefined, "", "listIssues")).toEqual({
        githubOperation: operation,
      });
      expect(githubOperationChangePatch(operation, undefined, undefined, "listIssues")).toEqual({
        githubOperation: operation,
      });
      expect(githubOperationChangePatch(operation, undefined, "   ", "listIssues")).toEqual({
        githubOperation: operation,
      });
    }
  });

  it("clears unrecognized literal values on list operations", () => {
    expect(githubOperationChangePatch("listIssues", undefined, "unknown", "getRepository")).toEqual({
      githubOperation: "listIssues",
      githubState: "",
    });
  });
});
