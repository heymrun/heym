import axios, { AxiosError, type AxiosInstance, type AxiosResponse } from "axios";

import { randomUUID } from "@/lib/uuid";

/** The last event of a heartbeat stream (`backend/app/services/result_stream.py`). */
export interface ResultStreamEvent {
  type: "result" | "error";
  result?: unknown;
  status?: number;
  detail?: unknown;
}

export interface ResultStreamOptions {
  /** Waits before each reconnect after a dropped connection; its length caps the attempts. */
  reconnectDelaysMs?: readonly number[];
}

export const LOST_CONNECTION_MESSAGE =
  "The connection to Heym was lost before the answer arrived. Try again.";

const RECONNECT_DELAYS_MS: readonly number[] = [1_000, 2_000, 4_000, 8_000, 15_000];
// What a proxy answers when the server behind it restarted or went away (Cloudflare: 52x).
const PROXY_FAILURE_STATUSES = new Set([502, 503, 504, 520, 521, 522, 523, 524]);
// The key of a request whose connection dropped stays here, so sending the same request again
// follows the run it started instead of starting another one.
const pendingKeys = new Map<string, string>();

/** The result or error event in a heartbeat stream's text; null when the stream was cut. */
export function parseResultStream(text: string): ResultStreamEvent | null {
  let last: ResultStreamEvent | null = null;
  for (const block of text.replace(/\r\n/g, "\n").split("\n\n")) {
    const data = block
      .split("\n")
      .filter((line) => line.startsWith("data:"))
      .map((line) => line.slice(5).trimStart())
      .join("\n");
    if (!data) continue;
    try {
      const event = JSON.parse(data) as ResultStreamEvent;
      if (event.type === "result" || event.type === "error") last = event;
    } catch {
      // A partial frame from a cut connection: the caller reconnects.
    }
  }
  return last;
}

function errorFromEvent(event: ResultStreamEvent, response: AxiosResponse): AxiosError {
  const status = Number(event.status) || 500;
  return new AxiosError(
    `Request failed with status code ${status}`,
    status >= 500 ? AxiosError.ERR_BAD_RESPONSE : AxiosError.ERR_BAD_REQUEST,
    response.config,
    response.request,
    { ...response, status, statusText: "", data: { detail: event.detail } },
  );
}

function connectionLost(error: unknown): boolean {
  if (!axios.isAxiosError(error) || error.code === AxiosError.ERR_CANCELED) return false;
  return !error.response || PROXY_FAILURE_STATUSES.has(error.response.status);
}

function wait(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/**
 * POST to a Heym AI endpoint that can outlast a proxy's timeout, and return its result.
 *
 * Heym answers `Accept: text/event-stream` with heartbeats until the work ends, so Cloudflare
 * and other proxies never see an idle connection. A refusal or failure is thrown as the
 * AxiosError a JSON call would have thrown, with the same `response.data.detail`. When the
 * connection drops, the same `Idempotency-Key` is sent again: Heym joins the run already
 * going or returns its stored answer, so the change is made once.
 */
export async function postResultStream<T>(
  client: AxiosInstance,
  url: string,
  body: unknown,
  options: ResultStreamOptions = {},
): Promise<T> {
  const request = `${url}\n${JSON.stringify(body ?? null)}`;
  const key = pendingKeys.get(request) ?? randomUUID();
  pendingKeys.set(request, key);
  const delays = options.reconnectDelaysMs ?? RECONNECT_DELAYS_MS;
  for (let attempt = 0; ; attempt += 1) {
    let response: AxiosResponse<unknown> | null = null;
    try {
      response = await client.post<unknown>(url, body, {
        headers: { Accept: "text/event-stream", "Idempotency-Key": key },
        timeout: 0,
      });
    } catch (error: unknown) {
      if (!connectionLost(error)) {
        pendingKeys.delete(request);
        throw error;
      }
    }
    if (response !== null) {
      // A server that does not stream answers JSON, which axios has already parsed.
      if (typeof response.data !== "string") {
        pendingKeys.delete(request);
        return response.data as T;
      }
      const event = parseResultStream(response.data);
      if (event !== null) {
        pendingKeys.delete(request);
        if (event.type === "error") throw errorFromEvent(event, response);
        return event.result as T;
      }
    }
    if (attempt >= delays.length) {
      throw new AxiosError(LOST_CONNECTION_MESSAGE, AxiosError.ERR_NETWORK);
    }
    await wait(delays[attempt]);
  }
}
