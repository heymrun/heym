import { describe, expect, it } from "vitest";

import type { CredentialListItem } from "@/types/credential";
import { resolveSupabaseSchemaPlaceholder } from "./supabaseSchema";

function makeSupabaseCredential(
  id: string,
  supabaseSchema?: string,
): CredentialListItem {
  return {
    id,
    name: `Supabase ${id}`,
    type: "supabase",
    masked_value: null,
    header_key: null,
    created_at: "2026-01-01T00:00:00Z",
    public_fields:
      supabaseSchema !== undefined
        ? { supabase_url: "https://example.supabase.co", supabase_schema: supabaseSchema }
        : { supabase_url: "https://example.supabase.co" },
  };
}

describe("resolveSupabaseSchemaPlaceholder", () => {
  it("falls back to public when no credential is selected", () => {
    const credentials = [makeSupabaseCredential("cred-1", "analytics")];
    expect(resolveSupabaseSchemaPlaceholder(credentials, "")).toBe("public");
    expect(resolveSupabaseSchemaPlaceholder(credentials, undefined)).toBe("public");
  });

  it('returns "credential default" when the selected credential is not in the list', () => {
    const credentials = [makeSupabaseCredential("cred-1", "analytics")];
    expect(resolveSupabaseSchemaPlaceholder(credentials, "cred-missing")).toBe("credential default");
  });

  it("returns the selected credential's configured supabase_schema", () => {
    const credentials = [
      makeSupabaseCredential("cred-1", "analytics"),
      makeSupabaseCredential("cred-2", "billing"),
    ];
    expect(resolveSupabaseSchemaPlaceholder(credentials, "cred-1")).toBe("analytics");
    expect(resolveSupabaseSchemaPlaceholder(credentials, "cred-2")).toBe("billing");
  });

  it("falls back to public when the selected credential has a blank or missing schema", () => {
    const credentials = [
      makeSupabaseCredential("cred-empty", "  "),
      makeSupabaseCredential("cred-missing-field"),
    ];
    expect(resolveSupabaseSchemaPlaceholder(credentials, "cred-empty")).toBe("public");
    expect(resolveSupabaseSchemaPlaceholder(credentials, "cred-missing-field")).toBe("public");
  });
});
