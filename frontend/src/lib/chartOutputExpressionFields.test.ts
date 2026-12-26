import { describe, expect, it } from "vitest";

import { getChartOutputExpressionFields } from "@/lib/chartOutputExpressionFields";

function keys(chartType: Parameters<typeof getChartOutputExpressionFields>[0]): string[] {
  return getChartOutputExpressionFields(chartType).map((field) => field.key);
}

describe("getChartOutputExpressionFields", () => {
  it("offers the structured data path, title and URL for both diagrams", () => {
    expect(keys("gantt")).toEqual(["dataPath", "title", "url"]);
    expect(keys("erDiagram")).toEqual(["dataPath", "title", "url"]);
  });

  it("offers the status column and the link button for tables", () => {
    expect(keys("table")).toEqual([
      "dataPath",
      "statusColumn",
      "linkColumn",
      "linkLabel",
      "title",
      "url",
    ]);
  });

  it("offers the HTML template first for the html widget", () => {
    expect(keys("html")).toEqual(["html", "valueField", "dataPath", "title", "url"]);
  });

  it("keeps the fields of the other chart types", () => {
    expect(keys(undefined)).toEqual(["dataPath", "labelField", "valueField", "title", "url"]);
    expect(keys("gauge")).toEqual(["dataPath", "valueField", "min", "max", "unit", "title", "url"]);
  });

  it("leaves the static text of a text widget out of the expression fields", () => {
    expect(keys("text")).toEqual(["valueField", "dataPath", "title", "url"]);
  });

  it("has no expression fields for the human review widget", () => {
    expect(keys("hitl")).toEqual([]);
  });
});
