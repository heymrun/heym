import { createSSRApp, defineComponent, h, ref } from "vue";
import { renderToString } from "vue/server-renderer";

import { beforeEach, describe, expect, it, vi } from "vitest";

import type { WorkflowNode } from "@/types/workflow";

import NotionNodeProperties from "./NotionNodeProperties.vue";

const mockSelectedNode = ref<WorkflowNode | null>(null);
const mockNotionDataSourceSearch = ref("");
const mockNotionDataSourcesHasMore = ref(false);
const mockNotionPageSearch = ref("");
const mockNotionPagesHasMore = ref(false);
const mockUpdateNodeData = vi.fn();
const capturedExpressionInputs = new Map<string, string | undefined>();

vi.mock("@/components/ui/AgentFieldToggle.vue", () => ({
  default: () => h("div"),
}));

vi.mock("@/components/ui/ExpressionInput.vue", () => ({
  default: defineComponent({
    props: {
      fieldKey: { type: String, default: undefined },
      modelValue: { type: String, default: undefined },
    },
    setup(props) {
      return () => {
        if (props.fieldKey) {
          capturedExpressionInputs.set(props.fieldKey, props.modelValue);
        }
        return h("div", {
          "data-field-key": props.fieldKey,
          "data-model-value": props.modelValue,
        });
      };
    },
  }),
}));

vi.mock("../usePropertiesPanelController", () => ({
  usePropertiesPanelContext: () => ({
    workflowStore: { nodes: [], nodeResults: {}, edges: [] },
    loadingNotionDataSources: ref(false),
    notionDataSourcesError: ref<string | null>(null),
    notionDataSourceSearch: mockNotionDataSourceSearch,
    notionDataSourcesHasMore: mockNotionDataSourcesHasMore,
    loadingNotionPages: ref(false),
    notionPagesError: ref<string | null>(null),
    notionPageSearch: mockNotionPageSearch,
    notionPagesHasMore: mockNotionPagesHasMore,
    notionQueryExpressionInputRef: ref(null),
    notionPageIdExpressionInputRef: ref(null),
    notionDatabaseIdExpressionInputRef: ref(null),
    notionDatabaseExpressionInputRef: ref(null),
    notionDataSourceIdExpressionInputRef: ref(null),
    notionDataSourceExpressionInputRef: ref(null),
    notionBlockIdExpressionInputRef: ref(null),
    notionPropertiesExpressionInputRef: ref(null),
    notionParentPageIdExpressionInputRef: ref(null),
    notionBlockExpressionInputRef: ref(null),
    notionIconExpressionInputRef: ref(null),
    notionCoverExpressionInputRef: ref(null),
    notionChildrenExpressionInputRef: ref(null),
    notionFilterExpressionInputRef: ref(null),
    notionSortExpressionInputRef: ref(null),
    notionSortsExpressionInputRef: ref(null),
    notionStartCursorExpressionInputRef: ref(null),
    notionAfterBlockIdExpressionInputRef: ref(null),
    loadNotionDataSourcesForSelectedNode: vi.fn(),
    loadNotionPagesForSelectedNode: vi.fn(),
    selectedNode: mockSelectedNode,
    notionExpressionNavBindings: () => ({}),
    handleNotionExpressionFieldNavigate: vi.fn(),
    onNotionRegisterExpressionFieldIndex: vi.fn(),
    notionCredentialOptions: ref([{ value: "cred-1", label: "Notion Workspace" }]),
    notionOperationGroups: [],
    notionDataSourceOptions: ref([{ value: "ds-1", label: "Tasks Data Source" }]),
    notionAppendPositionOptions: [],
    notionPageOptions: ref([{ value: "page-1", label: "Parent Workspace Page" }]),
    updateNodeData: mockUpdateNodeData,
  }),
}));

function createNotionNode(data: Partial<WorkflowNode["data"]> = {}): WorkflowNode {
  return {
    id: "notion-1",
    type: "notion",
    position: { x: 0, y: 0 },
    data: {
      label: "notionStep",
      credentialId: "cred-1",
      ...data,
    },
  } as WorkflowNode;
}

async function renderNotionProperties(): Promise<string> {
  capturedExpressionInputs.clear();
  const app = createSSRApp({
    render: () => h(NotionNodeProperties),
  });
  const html = await renderToString(app);
  return html.replace(/&quot;/g, '"').replace(/<!--[\s\S]*?-->/g, "");
}

function extractSection(html: string, startMarker: string, endMarker: string): string {
  const start = html.indexOf(startMarker);
  expect(start).toBeGreaterThan(-1);
  const end = html.indexOf(endMarker, start);
  expect(end).toBeGreaterThan(start);
  return html.slice(start, end);
}

describe("NotionNodeProperties Data Source field modes", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockNotionDataSourcesHasMore.value = false;
    mockNotionDataSourceSearch.value = "";
    mockNotionPagesHasMore.value = false;
    mockNotionPageSearch.value = "";
  });

  it("renders dropdown and search without ExpressionInput in selector mode when no more pages exist", async () => {
    mockNotionDataSourcesHasMore.value = false;
    mockSelectedNode.value = createNotionNode({
      notionOperation: "queryDataSource",
      notionDataSourceId: "ds-1",
    });

    const html = await renderNotionProperties();
    const section = extractSection(html, ">Data Source<", ">Filter (JSON object)<");

    expect(section).toContain("<select");
    expect(section).toContain("Tasks Data Source");
    expect(section).toContain('placeholder="Search data sources..."');
    expect(section).not.toContain("Load more");
    expect(section).not.toContain('data-field-key="notionDataSourceId"');
    expect(capturedExpressionInputs.has("notionDataSourceId")).toBe(false);
  });

  it("renders Load more without ExpressionInput in selector mode when more pages exist", async () => {
    mockNotionDataSourcesHasMore.value = true;
    mockSelectedNode.value = createNotionNode({
      notionOperation: "queryDataSource",
      notionDataSourceInputMode: "select",
      notionDataSourceId: "ds-1",
    });

    const html = await renderNotionProperties();
    const section = extractSection(html, ">Data Source<", ">Filter (JSON object)<");

    expect(section).toContain("<select");
    expect(section).toContain('placeholder="Search data sources..."');
    expect(section).toContain("Load more");
    expect(section).not.toContain('data-field-key="notionDataSourceId"');
    expect(capturedExpressionInputs.has("notionDataSourceId")).toBe(false);
  });

  it("renders only ExpressionInput in expression mode without dropdown, search, or Load more", async () => {
    mockNotionDataSourcesHasMore.value = true;
    mockSelectedNode.value = createNotionNode({
      notionOperation: "queryDataSource",
      notionDataSourceInputMode: "expression",
      notionDataSourceId: "$input.dataSourceId",
    });

    const html = await renderNotionProperties();
    const section = extractSection(html, ">Data Source<", ">Filter (JSON object)<");

    expect(section).toContain('data-field-key="notionDataSourceId"');
    expect(capturedExpressionInputs.get("notionDataSourceId")).toBe("$input.dataSourceId");
    expect(section).not.toContain("<select");
    expect(section).not.toContain("Tasks Data Source");
    expect(section).not.toContain('placeholder="Search data sources..."');
    expect(section).not.toContain("Load more");
  });
});

describe("NotionNodeProperties Parent Page field modes", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockNotionDataSourcesHasMore.value = false;
    mockNotionDataSourceSearch.value = "";
    mockNotionPagesHasMore.value = false;
    mockNotionPageSearch.value = "";
  });

  it("renders dropdown and search without ExpressionInput in selector mode when no more pages exist", async () => {
    mockNotionPagesHasMore.value = false;
    mockSelectedNode.value = createNotionNode({
      notionOperation: "createPage",
      notionParentPageId: "page-1",
    });

    const html = await renderNotionProperties();
    const section = extractSection(html, ">Parent Page<", ">Properties (JSON object)<");

    expect(section).toContain("<select");
    expect(section).toContain("Parent Workspace Page");
    expect(section).toContain('placeholder="Search pages..."');
    expect(section).not.toContain("Load more");
    expect(section).not.toContain('data-field-key="notionParentPageId"');
    expect(capturedExpressionInputs.has("notionParentPageId")).toBe(false);
  });

  it("renders Load more without ExpressionInput in selector mode when more pages exist", async () => {
    mockNotionPagesHasMore.value = true;
    mockSelectedNode.value = createNotionNode({
      notionOperation: "createPage",
      notionParentPageInputMode: "select",
      notionParentPageId: "page-1",
    });

    const html = await renderNotionProperties();
    const section = extractSection(html, ">Parent Page<", ">Properties (JSON object)<");

    expect(section).toContain("<select");
    expect(section).toContain('placeholder="Search pages..."');
    expect(section).toContain("Load more");
    expect(section).not.toContain('data-field-key="notionParentPageId"');
    expect(capturedExpressionInputs.has("notionParentPageId")).toBe(false);
  });

  it("renders only ExpressionInput in expression mode without dropdown, search, or Load more", async () => {
    mockNotionPagesHasMore.value = true;
    mockSelectedNode.value = createNotionNode({
      notionOperation: "createPage",
      notionParentPageInputMode: "expression",
      notionParentPageId: "$input.parentPageId",
    });

    const html = await renderNotionProperties();
    const section = extractSection(html, ">Parent Page<", ">Properties (JSON object)<");

    expect(section).toContain('data-field-key="notionParentPageId"');
    expect(capturedExpressionInputs.get("notionParentPageId")).toBe("$input.parentPageId");
    expect(section).not.toContain("<select");
    expect(section).not.toContain("Parent Workspace Page");
    expect(section).not.toContain('placeholder="Search pages..."');
    expect(section).not.toContain("Load more");
  });

  it("renders Data Source for createPage, retrieveDataSource, updateDataSource, and queryDataSource, and Parent Page only for createPage", async () => {
    for (const operation of [
      "createPage",
      "retrieveDataSource",
      "updateDataSource",
      "queryDataSource",
    ] as const) {
      mockSelectedNode.value = createNotionNode({ notionOperation: operation });
      const html = await renderNotionProperties();
      expect(html).toContain(">Data Source<");
      if (operation === "createPage") {
        expect(html).toContain(">Parent Page<");
      } else {
        expect(html).not.toContain(">Parent Page<");
      }
    }

    mockSelectedNode.value = createNotionNode({ notionOperation: "createDatabase" });
    const createDatabaseHtml = await renderNotionProperties();
    expect(createDatabaseHtml).not.toContain(">Data Source<");
    expect(createDatabaseHtml).not.toContain(">Parent Page<");
  });
});
