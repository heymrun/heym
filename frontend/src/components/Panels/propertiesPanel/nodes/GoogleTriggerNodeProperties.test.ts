import { createSSRApp, h, ref, type Component } from "vue";
import { describe, expect, it, vi } from "vitest";
import { renderToString } from "vue/server-renderer";

import type { NodeData, NodeType } from "@/types/workflow";

const mockSelectedNode = ref<{ id: string; type: NodeType; data: NodeData } | null>(null);

vi.mock("../usePropertiesPanelController", () => ({
  usePropertiesPanelContext: () => ({
    selectedNode: mockSelectedNode,
    isWorkflowOwner: ref(true),
    googleDriveCredentialOptions: ref([{ value: "", label: "Select credential..." }]),
    googleSheetsCredentialOptions: ref([{ value: "", label: "Select credential..." }]),
    updateNodeData: vi.fn(),
  }),
}));

import GoogleDriveTriggerNodeProperties from "./GoogleDriveTriggerNodeProperties.vue";
import GoogleSheetsTriggerNodeProperties from "./GoogleSheetsTriggerNodeProperties.vue";

async function renderPanel(component: Component, type: NodeType, data: NodeData): Promise<string> {
  mockSelectedNode.value = { id: "n1", type, data };
  const app = createSSRApp({ render: () => h(component) });
  return renderToString(app);
}

describe("GoogleTriggerNodeProperties inline event warning", () => {
  it("warns in Drive file scope when only created is selected", async () => {
    const html = await renderPanel(GoogleDriveTriggerNodeProperties, "googleDriveTrigger", {
      label: "driveTrigger",
      credentialId: "cred-1",
      gdtScope: "file",
      gdtFileId: "file-1",
      gdtEvents: ["created"],
    });

    expect(html).toContain('data-testid="gdt-no-events-warning"');
    expect(html).toContain("No event selected: no runs will start");
  });

  it("warns in Drive folder scope when no event is selected", async () => {
    const html = await renderPanel(GoogleDriveTriggerNodeProperties, "googleDriveTrigger", {
      label: "driveTrigger",
      credentialId: "cred-1",
      gdtScope: "folder",
      gdtEvents: [],
    });

    expect(html).toContain('data-testid="gdt-no-events-warning"');
  });

  it("hides the Drive warning when an event for the current scope is selected", async () => {
    const folderHtml = await renderPanel(GoogleDriveTriggerNodeProperties, "googleDriveTrigger", {
      label: "driveTrigger",
      credentialId: "cred-1",
      gdtScope: "folder",
      gdtEvents: ["created"],
    });
    expect(folderHtml).not.toContain('data-testid="gdt-no-events-warning"');
    expect(folderHtml).toContain("checked");

    const fileHtml = await renderPanel(GoogleDriveTriggerNodeProperties, "googleDriveTrigger", {
      label: "driveTrigger",
      credentialId: "cred-1",
      gdtScope: "file",
      gdtFileId: "file-1",
      gdtEvents: ["created", "updated"],
    });
    expect(fileHtml).not.toContain('data-testid="gdt-no-events-warning"');
  });

  it("warns in Sheets when no event is selected and hides the warning when one is selected", async () => {
    const emptyHtml = await renderPanel(GoogleSheetsTriggerNodeProperties, "googleSheetsTrigger", {
      label: "sheetsTrigger",
      credentialId: "cred-1",
      gstSpreadsheetId: "sheet-1",
      gstEvents: [],
    });
    expect(emptyHtml).toContain('data-testid="gst-no-events-warning"');
    expect(emptyHtml).toContain("No event selected: no runs will start");

    const selectedHtml = await renderPanel(GoogleSheetsTriggerNodeProperties, "googleSheetsTrigger", {
      label: "sheetsTrigger",
      credentialId: "cred-1",
      gstSpreadsheetId: "sheet-1",
      gstEvents: ["created"],
    });
    expect(selectedHtml).not.toContain('data-testid="gst-no-events-warning"');
  });
});
