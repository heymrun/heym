import type { UpdateTeamRequest } from "@/types/team";

/**
 * Builds the PATCH payload for editing a team.
 *
 * Includes `description` only when the trimmed value actually changed from the
 * stored trimmed value, so renaming from a stale tab preserves edits made in
 * the meantime while clearing or whitespace-only edits send `null`.
 */
export function buildTeamUpdatePayload(
  previousDescription: string | null | undefined,
  name: string,
  description: string,
): UpdateTeamRequest {
  const payload: UpdateTeamRequest = {
    name: name.trim(),
  };
  const next = description.trim() || null;
  const previous = previousDescription?.trim() || null;
  if (next !== previous) {
    payload.description = next;
  }
  return payload;
}
