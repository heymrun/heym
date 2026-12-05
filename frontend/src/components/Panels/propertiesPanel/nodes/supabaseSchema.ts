import type { CredentialListItem } from "@/types/credential";

/**
 * Resolve the effective schema placeholder for a Supabase node from its selected credential.
 */
export function resolveSupabaseSchemaPlaceholder(
  credentials: CredentialListItem[],
  credentialId?: string | null,
): string {
  const trimmedId = String(credentialId || "").trim();
  if (!trimmedId) {
    return "public";
  }
  const matched = credentials.find((cred) => cred.id === trimmedId);
  if (!matched) {
    return "credential default";
  }
  const configuredSchema = String(matched.public_fields?.supabase_schema || "").trim();
  return configuredSchema || "public";
}
