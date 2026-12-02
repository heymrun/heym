const UUID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export class StreamHttpError extends Error {
  readonly status: number;

  constructor(status: number, message?: string) {
    super(message || `HTTP error! status: ${status}`);
    this.name = "StreamHttpError";
    this.status = status;
  }
}

/**
 * Returns true for client HTTP errors that will never recover on stream reconnect
 * (malformed IDs, missing runs, or revoked access). Transient statuses like 408,
 * 429, and 5xx remain retryable.
 */
export function isTerminalStreamHttpStatus(status: number): boolean {
  return (
    status === 400 ||
    status === 401 ||
    status === 403 ||
    status === 404 ||
    status === 422
  );
}

/** Returns true when the given string is a canonical hyphenated UUID. */
export function isUuid(value: string): boolean {
  return UUID_PATTERN.test(value);
}
