/** The connection to a chat stream ended before the server said that the turn is over. */
export class StreamLostError extends Error {}

const RECONNECT_DELAYS_MS: readonly number[] = [1_000, 2_000, 3_000, 5_000];
// An update of the server takes a few minutes at most, with its database migrations.
const GIVE_UP_AFTER_MS = 10 * 60_000;
// An open stream brings a sign of life every ten seconds (`CHAT_STREAM_KEEPALIVE_SECONDS`).
const SILENT_AFTER_MS = 35_000;
// What a proxy answers when the server behind it restarts or is gone (Cloudflare: 52x).
const PROXY_FAILURES = new Set([502, 503, 504, 520, 521, 522, 523, 524]);

export function isProxyFailure(status: number): boolean {
  return PROXY_FAILURES.has(status);
}

/** Whether the server was not reached, so asking again makes sense. fetch reports that as a TypeError. */
function isLost(error: unknown): boolean {
  return error instanceof StreamLostError || error instanceof TypeError;
}

/** The stream's next part. A server that went away without closing the connection stays silent. */
export async function readPart(
  reader: ReadableStreamDefaultReader<Uint8Array>,
): Promise<ReadableStreamReadResult<Uint8Array>> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const silence = new Promise<never>((_resolve, reject) => {
    timer = setTimeout(() => reject(new StreamLostError()), SILENT_AFTER_MS);
  });
  try {
    return await Promise.race([reader.read(), silence]);
  } catch (error) {
    void reader.cancel().catch(() => {});
    throw error;
  } finally {
    clearTimeout(timer);
  }
}

function pause(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(finish, ms);
    function finish(): void {
      clearTimeout(timer);
      signal.removeEventListener("abort", finish);
      resolve();
    }
    signal.addEventListener("abort", finish);
  });
}

/**
 * Follow a chat stream to its end, also across a restart of the server: when the connection is
 * lost, it is opened again until the server answers. `open` reports with `opened` that it is
 * connected; the server then sends the turn from its start again.
 */
export async function followStream(
  open: (opened: () => void) => Promise<void>,
  onLost: () => void,
  signal: AbortSignal,
): Promise<void> {
  let lostSince: number | null = null;
  let attempt = 0;
  for (;;) {
    try {
      await open(() => {
        lostSince = null;
        attempt = 0;
      });
      return;
    } catch (error) {
      lostSince ??= Date.now();
      const patient = Date.now() - lostSince < GIVE_UP_AFTER_MS;
      if (signal.aborted || !isLost(error) || !patient) throw error;
    }
    onLost();
    await pause(RECONNECT_DELAYS_MS[Math.min(attempt, RECONNECT_DELAYS_MS.length - 1)], signal);
    if (signal.aborted) return;
    attempt += 1;
  }
}
