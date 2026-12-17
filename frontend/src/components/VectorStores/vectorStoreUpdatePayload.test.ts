import { describe, expect, it } from "vitest";

import { buildVectorStoreUpdatePayload } from "./vectorStoreUpdatePayload";

describe("buildVectorStoreUpdatePayload", () => {
  it("sends null when a stored description is cleared", () => {
    const payload = buildVectorStoreUpdatePayload("Production docs index", "  Product Docs  ", "");

    expect(payload).toEqual({
      name: "Product Docs",
      description: null,
    });
  });

  it("sends null when a stored description is replaced with whitespace only", () => {
    const payload = buildVectorStoreUpdatePayload("Production docs index", "Product Docs", "   ");

    expect(payload).toEqual({
      name: "Product Docs",
      description: null,
    });
  });

  it("omits description when untouched with a non-empty stored value", () => {
    const payload = buildVectorStoreUpdatePayload(
      "Production docs index",
      "Renamed Docs",
      "Production docs index",
    );

    expect(payload).toEqual({ name: "Renamed Docs" });
    expect("description" in payload).toBe(false);
  });

  it("omits description when untouched with a stored empty string", () => {
    const payload = buildVectorStoreUpdatePayload("", "Renamed Docs", "");

    expect(payload).toEqual({ name: "Renamed Docs" });
    expect("description" in payload).toBe(false);

    const whitespacePayload = buildVectorStoreUpdatePayload("", "Renamed Docs", "   ");
    expect(whitespacePayload).toEqual({ name: "Renamed Docs" });
    expect("description" in whitespacePayload).toBe(false);
  });

  it("omits description when untouched with a stored null or undefined value", () => {
    const nullPayload = buildVectorStoreUpdatePayload(null, "Renamed Docs", "");
    expect(nullPayload).toEqual({ name: "Renamed Docs" });
    expect("description" in nullPayload).toBe(false);

    const undefinedPayload = buildVectorStoreUpdatePayload(undefined, "Renamed Docs", "  ");
    expect(undefinedPayload).toEqual({ name: "Renamed Docs" });
    expect("description" in undefinedPayload).toBe(false);
  });

  it("omits description when stored value has surrounding spaces and trimmed text matches", () => {
    const exactPayload = buildVectorStoreUpdatePayload(
      "  Production docs  ",
      "Renamed Docs",
      "  Production docs  ",
    );
    expect(exactPayload).toEqual({ name: "Renamed Docs" });
    expect("description" in exactPayload).toBe(false);

    const trimmedPayload = buildVectorStoreUpdatePayload(
      "  Production docs  ",
      "Renamed Docs",
      "Production docs",
    );
    expect(trimmedPayload).toEqual({ name: "Renamed Docs" });
    expect("description" in trimmedPayload).toBe(false);
  });

  it("sends trimmed text when description changes", () => {
    const updatedPayload = buildVectorStoreUpdatePayload(
      "Old description",
      "Product Docs",
      "  Updated description  ",
    );
    expect(updatedPayload).toEqual({
      name: "Product Docs",
      description: "Updated description",
    });

    const addedPayload = buildVectorStoreUpdatePayload(
      "",
      "Product Docs",
      "  Added description  ",
    );
    expect(addedPayload).toEqual({
      name: "Product Docs",
      description: "Added description",
    });
  });
});
