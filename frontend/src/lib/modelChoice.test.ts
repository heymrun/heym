import { describe, expect, it } from "vitest";

import type { CredentialListItem, LLMModel } from "@/types/credential";

import { acceptsTypedModelId, defaultModelId, effortForModel } from "@/lib/modelChoice";

function model(id: string, isDefault = false): LLMModel {
  return { id, name: id, is_reasoning: false, is_default: isDefault, supports_batch: false };
}

function credential(changes: Partial<CredentialListItem>): CredentialListItem {
  return {
    id: "c1",
    name: "Gemini",
    type: "google",
    masked_value: null,
    header_key: null,
    created_at: "",
    ...changes,
  };
}

describe("defaultModelId", () => {
  it("takes the provider's default", () => {
    expect(defaultModelId([model("a"), model("b", true), model("c")])).toBe("b");
  });

  it("takes the last model when none is marked, as before", () => {
    expect(defaultModelId([model("a"), model("b")])).toBe("b");
    expect(defaultModelId([])).toBe("");
  });
});

describe("acceptsTypedModelId", () => {
  it("is for Google credentials with a Google Cloud project only", () => {
    expect(acceptsTypedModelId(credential({ public_fields: { project_id: "demo-project" } }))).toBe(
      true,
    );
    expect(acceptsTypedModelId(credential({ public_fields: { project_id: null } }))).toBe(false);
    expect(acceptsTypedModelId(credential({}))).toBe(false);
    expect(
      acceptsTypedModelId(
        credential({ type: "custom", public_fields: { project_id: "demo-project" } }),
      ),
    ).toBe(false);
    expect(acceptsTypedModelId(undefined)).toBe(false);
  });
});

describe("effortForModel", () => {
  it("keeps an offered effort and takes the closest lower one otherwise", () => {
    expect(effortForModel("medium", ["low", "medium", "high"])).toBe("medium");
    expect(effortForModel("max", ["low", "medium", "high", "xhigh"])).toBe("xhigh");
    expect(effortForModel("xhigh", ["low", "medium", "high"])).toBe("high");
    expect(effortForModel("none", ["low", "medium", "high"])).toBe("low");
  });

  it("is empty for the model's default and for a model without efforts", () => {
    expect(effortForModel(undefined, ["low", "high"])).toBe("");
    expect(effortForModel("high", [])).toBe("");
  });
});
