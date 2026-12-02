import { describe, expect, it } from "vitest";

import { splitCsvLines } from "@/lib/csvLines";

describe("splitCsvLines", () => {
  it("splits a CR-only file into header and rows", () => {
    expect(splitCsvLines("score,name\r10,Ada\r20,Bob\r")).toEqual([
      "score,name",
      "10,Ada",
      "20,Bob",
    ]);
  });

  it("handles CRLF and LF without producing blank lines", () => {
    expect(splitCsvLines("a,b\r\n1,2\n3,4\r\n")).toEqual(["a,b", "1,2", "3,4"]);
  });

  it("keeps a CR inside a quoted cell of an LF file", () => {
    expect(splitCsvLines('name,score\nAda,"line one\rline two"\n')).toEqual([
      "name,score",
      'Ada,"line one\rline two"',
    ]);
  });
});
