import { readFile } from "node:fs/promises";

import { describe, expect, it } from "vitest";

import { getGristExpressionFieldCount } from "@/lib/gristExpressionFields";

describe("getGristExpressionFieldCount", () => {
  it("excludes the system id slot for createRecord and updateRecord in selective mode", () => {
    expect(
      getGristExpressionFieldCount({
        operation: "createRecord",
        recordDataInputMode: "selective",
        columnCount: 3,
      }),
    ).toBe(5);

    expect(
      getGristExpressionFieldCount({
        operation: "updateRecord",
        recordDataInputMode: "selective",
        columnCount: 3,
      }),
    ).toBe(6);
  });

  it("keeps raw mode counts for createRecord and updateRecord", () => {
    expect(
      getGristExpressionFieldCount({
        operation: "createRecord",
        recordDataInputMode: "raw",
        columnCount: 3,
      }),
    ).toBe(3);

    expect(
      getGristExpressionFieldCount({
        operation: "updateRecord",
        recordDataInputMode: "raw",
        columnCount: 3,
      }),
    ).toBe(4);
  });

  it("keeps the id filter slot for getRecords in selective mode", () => {
    expect(
      getGristExpressionFieldCount({
        operation: "getRecords",
        filterInputMode: "selective",
        columnCount: 3,
      }),
    ).toBe(7);

    expect(
      getGristExpressionFieldCount({
        operation: "getRecords",
        filterInputMode: "raw",
        columnCount: 3,
      }),
    ).toBe(4);
  });

  it("passes show-id-field=false only to the Record Data JsonInputPanel in GristNodeProperties", async () => {
    const source = await readFile(
      new URL("../components/Panels/propertiesPanel/nodes/GristNodeProperties.vue", import.meta.url),
      "utf8",
    );

    expect(source).toMatch(
      /ref="gristRecordDataJsonInputRef"[\s\S]*?:show-id-field="false"[\s\S]*?\/>/,
    );
    expect(source).not.toMatch(
      /ref="gristFilterJsonInputRef"[\s\S]*?:show-id-field="false"[\s\S]*?\/>/,
    );
  });
});
