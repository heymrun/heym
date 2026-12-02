import { ref, watch, type Ref } from "vue";

import type { WorkflowNode } from "@/types/workflow";
import { gristApi } from "@/services/api";

export interface GristColumn {
  id: string;
  name: string;
  type: string;
}

export interface UseGristColumnsResult {
  gristColumns: Ref<GristColumn[]>;
  fetchGristColumns: () => Promise<void>;
}

/**
 * Loads Grist table columns for the currently selected Grist node using its
 * configured credential, document ID, and table ID, and guards against stale
 * responses when any of those fields change mid-flight.
 */
export function useGristColumns(
  selectedNode: Ref<WorkflowNode | null | undefined>,
): UseGristColumnsResult {
  const gristColumns = ref<GristColumn[]>([]);
  let latestRequestId = 0;

  async function fetchGristColumns(): Promise<void> {
    const requestId = ++latestRequestId;
    const node = selectedNode.value;
    if (!node || node.type !== "grist") {
      gristColumns.value = [];
      return;
    }

    const credentialId = node.data.credentialId;
    const docId = node.data.gristDocId;
    const tableId = node.data.gristTableId;

    if (!credentialId || !docId || !tableId) {
      gristColumns.value = [];
      return;
    }

    try {
      const columns = await gristApi.getColumns(docId, tableId, credentialId);
      if (requestId !== latestRequestId) return;
      gristColumns.value = columns;
    } catch {
      if (requestId !== latestRequestId) return;
      gristColumns.value = [];
    }
  }

  watch(
    () => [
      selectedNode.value?.id,
      selectedNode.value?.type,
      selectedNode.value?.data.credentialId,
      selectedNode.value?.data.gristDocId,
      selectedNode.value?.data.gristTableId,
    ],
    () => {
      void fetchGristColumns();
    },
    { immediate: true },
  );

  return {
    gristColumns,
    fetchGristColumns,
  };
}
