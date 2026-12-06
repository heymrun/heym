/** The widget cache duration is a whole number of seconds, `0` meaning no caching. */
export const CACHE_TTL_MAX_SECONDS = 2147483647;

export const CACHE_TTL_ERROR = "Cache duration must be a whole number of seconds, 0 or more.";

export type CacheTtlResult = { value: number; error: null } | { value: null; error: string };

/** Turns what the field holds into the value to send: empty means 0, anything else must be a whole number >= 0. */
export function parseCacheTtl(raw: number | string | null | undefined): CacheTtlResult {
  if (raw === null || raw === undefined || raw === "") return { value: 0, error: null };
  const value = Number(raw);
  if (!Number.isInteger(value) || value < 0 || value > CACHE_TTL_MAX_SECONDS) {
    return { value: null, error: CACHE_TTL_ERROR };
  }
  return { value, error: null };
}

/** A stored negative value already behaves like 0, so the dialog shows it as 0 and it stays saveable. */
export function displayCacheTtl(stored: number): number {
  return Number.isFinite(stored) && stored > 0 ? stored : 0;
}
