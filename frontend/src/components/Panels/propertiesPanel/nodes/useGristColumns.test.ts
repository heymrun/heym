import { nextTick, ref } from "vue";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { WorkflowNode } from "@/types/workflow";
import { gristApi } from "@/services/api";
import { useGristColumns, type GristColumn } from "./useGristColumns";

vi.mock("@/services/api", () => ({
  gristApi: {
    getColumns: vi.fn(),
  },
}));

const mockedGetColumns = vi.mocked(gristApi.getColumns);

function makeGristNode(overrides: Partial<WorkflowNode["data"]> = {}): WorkflowNode {
  return {
    id: "grist-1",
    type: "grist",
    position: { x: 0, y: 0 },
    data: {
      label: "Grist",
      credentialId: "cred-1",
      gristOperation: "createRecord",
      gristDocId: "doc-1",
      gristTableId: "Table1",
      ...overrides,
    },
  };
}

async function flushPromises(): Promise<void> {
  await Promise.resolve();
  await Promise.resolve();
  await nextTick();
}

describe("useGristColumns", () => {
  beforeEach(() => {
    mockedGetColumns.mockReset();
  });

  it("does not load columns when credentialId, docId, or tableId is missing", async () => {
    const selectedNode = ref<WorkflowNode | null>(
      makeGristNode({ credentialId: "" }),
    );
    const { gristColumns } = useGristColumns(selectedNode);
    await flushPromises();

    expect(mockedGetColumns).not.toHaveBeenCalled();
    expect(gristColumns.value).toEqual([]);

    selectedNode.value = makeGristNode({ credentialId: "cred-1", gristDocId: "" });
    await flushPromises();
    expect(mockedGetColumns).not.toHaveBeenCalled();

    selectedNode.value = makeGristNode({ credentialId: "cred-1", gristTableId: "" });
    await flushPromises();
    expect(mockedGetColumns).not.toHaveBeenCalled();
  });

  it("loads columns with the node's credentialId and reloads when credentialId changes", async () => {
    const firstCols: GristColumn[] = [
      { id: "First_Name", name: "First Name", type: "Text" },
    ];
    const secondCols: GristColumn[] = [
      { id: "Account_ID", name: "Account ID", type: "Int" },
    ];
    mockedGetColumns
      .mockResolvedValueOnce(firstCols)
      .mockResolvedValueOnce(secondCols);

    const selectedNode = ref<WorkflowNode | null>(makeGristNode());
    const { gristColumns } = useGristColumns(selectedNode);
    await flushPromises();

    expect(mockedGetColumns).toHaveBeenNthCalledWith(1, "doc-1", "Table1", "cred-1");
    expect(gristColumns.value).toEqual(firstCols);

    selectedNode.value = makeGristNode({ credentialId: "cred-2" });
    await flushPromises();

    expect(mockedGetColumns).toHaveBeenNthCalledWith(2, "doc-1", "Table1", "cred-2");
    expect(gristColumns.value).toEqual(secondCols);
  });

  it("clears columns when credentialId is cleared or request fails", async () => {
    mockedGetColumns.mockResolvedValueOnce([
      { id: "Email", name: "Email", type: "Text" },
    ]);

    const selectedNode = ref<WorkflowNode | null>(makeGristNode());
    const { gristColumns } = useGristColumns(selectedNode);
    await flushPromises();
    expect(gristColumns.value).toHaveLength(1);

    selectedNode.value = makeGristNode({ credentialId: "" });
    await flushPromises();
    expect(gristColumns.value).toEqual([]);

    mockedGetColumns.mockRejectedValueOnce(new Error("404"));
    selectedNode.value = makeGristNode({ credentialId: "cred-missing" });
    await flushPromises();
    expect(gristColumns.value).toEqual([]);
  });

  it("ignores stale responses when credentialId changes mid-flight", async () => {
    let resolveFirst!: (cols: GristColumn[]) => void;
    let resolveSecond!: (cols: GristColumn[]) => void;
    mockedGetColumns
      .mockImplementationOnce(
        () =>
          new Promise<GristColumn[]>((resolve) => {
            resolveFirst = resolve;
          }),
      )
      .mockImplementationOnce(
        () =>
          new Promise<GristColumn[]>((resolve) => {
            resolveSecond = resolve;
          }),
      );

    const selectedNode = ref<WorkflowNode | null>(makeGristNode({ credentialId: "cred-1" }));
    const { gristColumns } = useGristColumns(selectedNode);
    await nextTick();

    selectedNode.value = makeGristNode({ credentialId: "cred-2" });
    await nextTick();

    const newerCols: GristColumn[] = [{ id: "New_Col", name: "New Col", type: "Text" }];
    const staleCols: GristColumn[] = [{ id: "Old_Col", name: "Old Col", type: "Text" }];

    resolveSecond(newerCols);
    await flushPromises();
    expect(gristColumns.value).toEqual(newerCols);

    resolveFirst(staleCols);
    await flushPromises();
    expect(gristColumns.value).toEqual(newerCols);
  });
});
