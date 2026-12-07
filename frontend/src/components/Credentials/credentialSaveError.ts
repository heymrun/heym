import { responseDetail } from "@/lib/responseDetail";

/**
 * Formats a credential save error for display in CredentialDialog, preferring the
 * backend `detail` message over the generic Axios error message.
 */
export function credentialSaveErrorMessage(err: unknown): string {
  const detail = responseDetail(err);
  if (detail) {
    return detail;
  }
  if (err instanceof Error) {
    return err.message;
  }
  return "Failed to save credential";
}
