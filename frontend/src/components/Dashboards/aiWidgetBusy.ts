import type { Ref } from "vue";

/**
 * Run an AI widget request while `busy` is true. Failures are swallowed so the
 * dialog stays open for a retry; `busy` is always cleared afterwards, which
 * re-enables the dialog's submit button.
 */
export async function withBusy(busy: Ref<boolean>, task: () => Promise<void>): Promise<void> {
  if (busy.value) return;
  busy.value = true;
  try {
    await task();
  } catch {
    // keep the dialog open on failure so the user can retry
  } finally {
    busy.value = false;
  }
}
