export interface GristExpressionFieldCountParams {
  operation: string;
  recordDataInputMode?: "raw" | "selective";
  filterInputMode?: "raw" | "selective";
  columnCount: number;
}

/** Returns total expression-evaluate dialog slots for the current Grist node operation and mode. */
export function getGristExpressionFieldCount({
  operation,
  recordDataInputMode = "raw",
  filterInputMode = "raw",
  columnCount,
}: GristExpressionFieldCountParams): number {
  const recordRaw = recordDataInputMode === "raw";
  const filterRaw = filterInputMode === "raw";
  const selectiveRecordSlots = columnCount;
  const selectiveFilterSlots = 1 + columnCount;

  if (!operation || operation === "listTables") {
    return 1;
  }
  if (operation === "listColumns") {
    return 2;
  }
  if (operation === "getRecord") {
    return 3;
  }
  if (operation === "updateRecord") {
    return recordRaw ? 4 : 3 + selectiveRecordSlots;
  }
  if (operation === "createRecord") {
    return recordRaw ? 3 : 2 + selectiveRecordSlots;
  }
  if (operation === "createRecords" || operation === "updateRecords") {
    return 3;
  }
  if (operation === "deleteRecord") {
    return 4;
  }
  if (operation === "getRecords") {
    return filterRaw ? 4 : 2 + selectiveFilterSlots + 1;
  }
  return 1;
}
