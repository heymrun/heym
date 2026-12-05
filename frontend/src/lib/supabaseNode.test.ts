import { readFile } from "node:fs/promises";

import { describe, expect, it } from "vitest";

import { NODE_DEFINITIONS } from "@/types/node";

describe("Supabase node defaults", () => {
  it("starts with an empty supabaseSchema so the credential default schema is not shadowed", () => {
    expect(NODE_DEFINITIONS.supabase.defaultData.supabaseSchema).toBe("");
  });

  it("reuses NODE_DEFINITIONS.supabase.defaultData in WorkflowCanvas drag-and-drop defaults", async () => {
    const source = await readFile(
      new URL("../components/Canvas/WorkflowCanvas.vue", import.meta.url),
      "utf8",
    );
    expect(source).toMatch(/supabase:\s*\{\s*\.\.\.NODE_DEFINITIONS\.supabase\.defaultData\s*\},/);
  });
});
