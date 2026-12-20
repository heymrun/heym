import { createSSRApp, defineComponent, h, ref } from "vue";
import { renderToString } from "vue/server-renderer";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { NodeData, WorkflowNode } from "@/types/workflow";

const mockSelectedNode = ref<WorkflowNode | null>(null);
const mockUpdateNode = vi.fn();
const mockUpdateNodeData = vi.fn();
let capturedOperationUpdate: ((value: string | undefined) => void) | undefined;

vi.mock("@/components/ui/AgentFieldToggle.vue", () => ({
  default: () => h("div"),
}));

vi.mock("@/components/ui/ExpressionInput.vue", () => ({
  default: () => h("div"),
}));

vi.mock("@/components/ui/SearchableSelect.vue", () => ({
  default: defineComponent({
    props: {
      modelValue: { type: String, default: undefined },
    },
    emits: ["update:modelValue"],
    setup(_props, { emit }) {
      capturedOperationUpdate = (value: string | undefined): void => {
        emit("update:modelValue", value);
      };
      return () => h("div");
    },
  }),
}));

vi.mock("../usePropertiesPanelController", () => ({
  usePropertiesPanelContext: () => ({
    workflowStore: {
      nodes: [],
      nodeResults: {},
      edges: [],
      updateNode: mockUpdateNode,
    },
    githubOwnerExpressionInputRef: ref(null),
    githubRepoExpressionInputRef: ref(null),
    githubOrganizationExpressionInputRef: ref(null),
    githubInviteEmailExpressionInputRef: ref(null),
    githubIssueNumberExpressionInputRef: ref(null),
    githubAssigneeExpressionInputRef: ref(null),
    githubCreatorExpressionInputRef: ref(null),
    githubMentionedExpressionInputRef: ref(null),
    githubLabelsFilterExpressionInputRef: ref(null),
    githubSinceExpressionInputRef: ref(null),
    githubCursorExpressionInputRef: ref(null),
    githubTitleExpressionInputRef: ref(null),
    githubBodyExpressionInputRef: ref(null),
    githubCommentBodyExpressionInputRef: ref(null),
    githubLabelsExpressionInputRef: ref(null),
    githubAssigneesExpressionInputRef: ref(null),
    githubHeadExpressionInputRef: ref(null),
    githubBaseExpressionInputRef: ref(null),
    githubPullRequestNumberExpressionInputRef: ref(null),
    githubReviewIdExpressionInputRef: ref(null),
    githubReviewBodyExpressionInputRef: ref(null),
    githubCommitIdExpressionInputRef: ref(null),
    githubFilePathExpressionInputRef: ref(null),
    githubFileContentExpressionInputRef: ref(null),
    githubCommitMessageExpressionInputRef: ref(null),
    githubBranchExpressionInputRef: ref(null),
    githubTagNameExpressionInputRef: ref(null),
    githubReleaseIdExpressionInputRef: ref(null),
    githubWorkflowIdExpressionInputRef: ref(null),
    githubWorkflowInputsExpressionInputRef: ref(null),
    selectedNode: mockSelectedNode,
    githubExpressionNavBindings: () => ({}),
    handleGitHubExpressionFieldNavigate: vi.fn(),
    onGitHubRegisterExpressionFieldIndex: vi.fn(),
    githubCredentialOptions: ref([{ value: "cred-1", label: "GitHub" }]),
    githubOperationGroups: [],
    githubStateOptions: [
      { value: "open", label: "Open" },
      { value: "closed", label: "Closed" },
      { value: "all", label: "All" },
    ],
    githubIssueSortOptions: [{ value: "", label: "Default" }],
    githubPullRequestSortOptions: [{ value: "", label: "Default" }],
    githubDirectionOptions: [{ value: "", label: "Default" }],
    githubUpdateIssueStateOptions: [
      { value: "", label: "Don't change" },
      { value: "open", label: "Open" },
      { value: "closed", label: "Closed" },
    ],
    githubIssueStateReasonOptions: [{ value: "", label: "Don't change" }],
    githubLockReasonOptions: [{ value: "", label: "No reason" }],
    githubReviewEventOptions: [{ value: "APPROVE", label: "Approve" }],
    isGitHubRepoRequired: () => false,
    isGitHubOwnerRequired: () => false,
    usesGitHubPerPage: () => false,
    usesGitHubCursor: () => false,
    updateNodeData: mockUpdateNodeData,
  }),
}));

import GithubNodeProperties from "./GithubNodeProperties.vue";

function makeNode(data: Partial<NodeData>): WorkflowNode {
  return {
    id: "gh-1",
    type: "github",
    position: { x: 0, y: 0 },
    data: {
      label: "github",
      credentialId: "cred-1",
      ...data,
    },
  } as WorkflowNode;
}

async function renderProperties(data: Partial<NodeData>): Promise<string> {
  mockSelectedNode.value = makeNode(data);
  const app = createSSRApp({ render: () => h(GithubNodeProperties) });
  return renderToString(app);
}

describe("GithubNodeProperties State select and operation switching", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    capturedOperationUpdate = undefined;
  });

  it("renders Don't change without a Select... placeholder on Edit Issue when githubState is empty", async () => {
    const html = await renderProperties({
      githubOperation: "updateIssue",
      githubState: "",
    });

    const stateStart = html.indexOf('data-testid="github-state"');
    expect(stateStart).toBeGreaterThan(-1);
    const stateEnd = html.indexOf("</select>", stateStart);
    expect(stateEnd).toBeGreaterThan(stateStart);
    const stateSelectHtml = html.slice(stateStart, stateEnd);

    expect(stateSelectHtml).toContain('<select value=""');
    expect(stateSelectHtml).not.toContain("Select...");
    expect(stateSelectHtml).toMatch(/<option value="">Don(&#39;|')t change<\/option>/);
    expect(stateSelectHtml.match(/<option value=""/g)).toHaveLength(1);
  });

  it("updates operation and clears literal state in a single workflowStore.updateNode call", async () => {
    await renderProperties({
      githubOperation: "listIssues",
      githubState: "closed",
    });

    expect(capturedOperationUpdate).toBeDefined();
    capturedOperationUpdate?.("updateIssue");

    expect(mockUpdateNode).toHaveBeenCalledTimes(1);
    expect(mockUpdateNode).toHaveBeenCalledWith("gh-1", {
      githubOperation: "updateIssue",
      githubState: "",
    });
  });

  it("skips workflowStore.updateNode when switching to the already active operation and state", async () => {
    await renderProperties({
      githubOperation: "updateIssue",
      githubState: "closed",
    });

    capturedOperationUpdate?.("updateIssue");

    expect(mockUpdateNode).not.toHaveBeenCalled();
  });
});
