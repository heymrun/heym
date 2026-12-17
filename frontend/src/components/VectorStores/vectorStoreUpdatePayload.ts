export interface VectorStoreUpdatePayload {
  name?: string;
  description?: string | null;
}

/**
 * Builds the PUT payload for editing a vector store.
 *
 * Includes `description` only when the trimmed value actually changed from the
 * stored trimmed value, so renaming from a stale tab preserves edits made in
 * the meantime while clearing or whitespace-only edits send `null`.
 */
export function buildVectorStoreUpdatePayload(
  previousDescription: string | null | undefined,
  name: string,
  description: string,
): VectorStoreUpdatePayload {
  const payload: VectorStoreUpdatePayload = {
    name: name.trim(),
  };
  const next = description.trim() || null;
  const previous = previousDescription?.trim() || null;
  if (next !== previous) {
    payload.description = next;
  }
  return payload;
}
