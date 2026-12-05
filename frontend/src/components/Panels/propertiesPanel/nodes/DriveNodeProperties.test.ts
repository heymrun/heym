import { createSSRApp, h, ref } from "vue";
import { renderToString } from "vue/server-renderer";

import { beforeEach, describe, expect, it, vi } from "vitest";

import type { WorkflowNode } from "@/types/workflow";

import DriveNodeProperties from "./DriveNodeProperties.vue";

type DriveOperation = NonNullable<WorkflowNode["data"]["driveOperation"]>;

const mockSelectedNode = ref<WorkflowNode | null>(null);
const mockUpdateNodeData = vi.fn();

vi.mock("@/components/ui/AgentFieldToggle.vue", () => ({
  default: () => h("div"),
}));

vi.mock("@/components/ui/ExpressionInput.vue", () => ({
  default: () => h("div"),
}));

vi.mock("../usePropertiesPanelController", () => ({
  usePropertiesPanelContext: () => ({
    workflowStore: { nodes: [], nodeResults: {}, edges: [] },
    driveFileOptions: [],
    driveFileIdExpressionInputRef: ref(null),
    drivePasswordExpressionInputRef: ref(null),
    driveFilenameExpressionInputRef: ref(null),
    driveBase64ContentExpressionInputRef: ref(null),
    selectedNode: mockSelectedNode,
    selectedNodeEvaluateDialogLabel: "driveStep",
    driveExpressionFieldCount: 0,
    isDriveFileIdAgentProvided: false,
    handleDriveExpressionFieldNavigate: vi.fn(),
    onDriveRegisterExpressionFieldIndex: vi.fn(),
    driveOperationOptions: [],
    updateNodeData: mockUpdateNodeData,
  }),
}));

function createDriveNode(driveOperation?: DriveOperation): WorkflowNode {
  return {
    id: "drive-1",
    type: "drive",
    position: { x: 0, y: 0 },
    data: {
      label: "driveStep",
      ...(driveOperation ? { driveOperation } : {}),
    },
  } as WorkflowNode;
}

async function renderDriveProperties(): Promise<string> {
  const app = createSSRApp({
    render: () => h(DriveNodeProperties),
  });
  const html = await renderToString(app);
  return html.replace(/&quot;/g, '"').replace(/<!--[\s\S]*?-->/g, "");
}

describe("DriveNodeProperties output hints", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("shows id, filename, status success, and operation for get, downloadUrl, and save", async () => {
    for (const operation of ["get", "downloadUrl", "save"] as const) {
      mockSelectedNode.value = createDriveNode(operation);

      const html = await renderDriveProperties();

      expect(html).toContain('$driveStep.status - "success"');
      expect(html).toContain(`$driveStep.operation - "${operation}"`);
      expect(html).toContain("$driveStep.id -");
      expect(html).toContain("$driveStep.filename - file name");
      expect(html).toContain("$driveStep.mime_type - MIME type");
      expect(html).toContain("$driveStep.size_bytes - file size");
      expect(html).toContain("$driveStep.download_url -");
      expect(html).not.toContain("$driveStep.file_id");
      expect(html).not.toContain('"deleted"');
      expect(html).not.toContain('"updated"');
      if (operation === "get") {
        expect(html).toContain("$driveStep.file_base64 -");
      } else {
        expect(html).not.toContain("$driveStep.file_base64");
      }
    }
  });

  it("shows status, operation, files, count, and files[0] fields for getAll", async () => {
    mockSelectedNode.value = createDriveNode("getAll");

    const html = await renderDriveProperties();

    expect(html).toContain('$driveStep.status - "success"');
    expect(html).toContain('$driveStep.operation - "getAll"');
    expect(html).toContain("$driveStep.files - file metadata array");
    expect(html).toContain("$driveStep.count - number of files");
    expect(html).toContain("$driveStep.files[0].id - file UUID");
    expect(html).toContain("$driveStep.files[0].filename - file name");
    expect(html).not.toContain("$driveStep.filename -");
    expect(html).not.toContain("$driveStep.file_id");
    expect(html).not.toContain("$driveStep.id -");
  });

  it("shows status success, operation, file_id, and filename for write operations", async () => {
    const writeOps: DriveOperation[] = [
      "delete",
      "setPassword",
      "setTtl",
      "setMaxDownloads",
      "shareWithMyTeams",
      "unshareWithMyTeams",
    ];

    for (const operation of writeOps) {
      mockSelectedNode.value = createDriveNode(operation);

      const html = await renderDriveProperties();

      expect(html).toContain('$driveStep.status - "success"');
      expect(html).toContain(`$driveStep.operation - "${operation}"`);
      expect(html).toContain("$driveStep.file_id -");
      expect(html).toContain("$driveStep.filename - file name");
      expect(html).not.toContain("$driveStep.id -");
      expect(html).not.toContain('"deleted"');
      expect(html).not.toContain('"updated"');

      if (operation === "setPassword" || operation === "setTtl" || operation === "setMaxDownloads") {
        expect(html).toContain("$driveStep.download_url - new access URL");
      } else {
        expect(html).not.toContain("$driveStep.download_url");
      }

      if (operation === "shareWithMyTeams" || operation === "unshareWithMyTeams") {
        expect(html).toContain("$driveStep.shared_team_count -");
      } else {
        expect(html).not.toContain("$driveStep.shared_team_count");
      }
    }
  });

  it("prompts to select an operation when none is configured", async () => {
    mockSelectedNode.value = createDriveNode();

    const html = await renderDriveProperties();

    expect(html).toContain("Select an operation to see output fields");
  });
});
