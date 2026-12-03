import { describe, expect, it } from "vitest";

import { parseCsvPreview } from "@/lib/csvPreview";

describe("parseCsvPreview", () => {
  it("parses a plain unquoted file into trimmed headers and rows", () => {
    expect(parseCsvPreview("a, b\n1,2\n3,4\n")).toEqual({
      headers: ["a", "b"],
      rows: [
        ["1", "2"],
        ["3", "4"],
      ],
    });
  });

  it("keeps quoted commas in a single cell", () => {
    expect(parseCsvPreview('name,notes\nAda,"hello, world"\n')).toEqual({
      headers: ["name", "notes"],
      rows: [["Ada", "hello, world"]],
    });
  });

  it("unescapes doubled quotes inside quoted cells", () => {
    expect(parseCsvPreview('name,quote\nAda,"she said ""hello"""\n')).toEqual({
      headers: ["name", "quote"],
      rows: [["Ada", 'she said "hello"']],
    });
  });

  it("keeps LF and CRLF line breaks inside quoted cells", () => {
    expect(parseCsvPreview('name,bio\nAda,"line 1\nline 2"\nBob,ok\n')).toEqual({
      headers: ["name", "bio"],
      rows: [
        ["Ada", "line 1\nline 2"],
        ["Bob", "ok"],
      ],
    });

    expect(parseCsvPreview('name,bio\r\nAda,"line 1\r\nline 2"\r\nBob,ok\r\n')).toEqual({
      headers: ["name", "bio"],
      rows: [
        ["Ada", "line 1\r\nline 2"],
        ["Bob", "ok"],
      ],
    });
  });

  // Cases preserved from csvLines.test.ts (#1154)
  it("splits a CR-only file into header and rows", () => {
    expect(parseCsvPreview("score,name\r10,Ada\r20,Bob\r")).toEqual({
      headers: ["score", "name"],
      rows: [
        ["10", "Ada"],
        ["20", "Bob"],
      ],
    });
  });

  it("handles CRLF and LF without producing blank rows", () => {
    expect(parseCsvPreview("a,b\r\n1,2\n3,4\r\n")).toEqual({
      headers: ["a", "b"],
      rows: [
        ["1", "2"],
        ["3", "4"],
      ],
    });
  });

  it("keeps a CR inside a quoted cell of an LF file", () => {
    expect(parseCsvPreview('name,score\nAda,"line one\rline two"\n')).toEqual({
      headers: ["name", "score"],
      rows: [["Ada", "line one\rline two"]],
    });
  });

  it("does not throw on an unterminated quote at EOF", () => {
    expect(() => parseCsvPreview('name,notes\nAda,"unterminated')).not.toThrow();
    expect(parseCsvPreview('name,notes\nAda,"unterminated')).toEqual({
      headers: ["name", "notes"],
      rows: [["Ada", "unterminated"]],
    });
  });

  it("parses an exported JSON column row without shifting columns", () => {
    const exported =
      'id,payload,active\r\n1,"{""tags"": [""a"", ""b""], ""nested"": {""k"": ""v,1""}}",true\r\n';
    expect(parseCsvPreview(exported)).toEqual({
      headers: ["id", "payload", "active"],
      rows: [["1", '{"tags": ["a", "b"], "nested": {"k": "v,1"}}', "true"]],
    });
  });

  it("stops after the header and 5 preview rows", () => {
    const csv = ["id,name", "1,a", "2,b", "3,c", "4,d", "5,e", "6,f", "7,g"].join("\n");
    expect(parseCsvPreview(csv)).toEqual({
      headers: ["id", "name"],
      rows: [
        ["1", "a"],
        ["2", "b"],
        ["3", "c"],
        ["4", "d"],
        ["5", "e"],
      ],
    });
  });

  it("returns empty headers and rows for empty or whitespace-only files", () => {
    expect(parseCsvPreview("")).toEqual({ headers: [], rows: [] });
    expect(parseCsvPreview("   \r\n\n  ")).toEqual({ headers: [], rows: [] });
  });

  it("strips a leading UTF-8 BOM from the first header", () => {
    expect(parseCsvPreview("\uFEFFname,notes\nAda,ok\n")).toEqual({
      headers: ["name", "notes"],
      rows: [["Ada", "ok"]],
    });
  });
});
