import axios, { AxiosError, type AxiosInstance } from "axios";
import { describe, expect, it, vi } from "vitest";

import {
  LOST_CONNECTION_MESSAGE,
  parseResultStream,
  postResultStream,
} from "@/services/resultStream";

const NO_WAIT = { reconnectDelaysMs: [0, 0, 0] };

function sse(...frames: string[]): string {
  return frames.join("");
}

const beat = ": heartbeat\n\n";
const result = (value: unknown): string => `data: ${JSON.stringify({ type: "result", result: value })}\n\n`;

function clientAnswering(...answers: Array<unknown>): { client: AxiosInstance; post: ReturnType<typeof vi.fn> } {
  const post = vi.fn();
  for (const answer of answers) {
    if (answer instanceof Error) post.mockRejectedValueOnce(answer);
    else post.mockResolvedValueOnce({ data: answer, status: 200, statusText: "OK", headers: {}, config: {} });
  }
  return { client: { post } as unknown as AxiosInstance, post };
}

function keyOf(post: ReturnType<typeof vi.fn>, call: number): string {
  return post.mock.calls[call][2].headers["Idempotency-Key"] as string;
}

function proxyFailure(status: number): AxiosError {
  return new AxiosError("Bad gateway", AxiosError.ERR_BAD_RESPONSE, undefined, undefined, {
    status,
    statusText: "",
    data: "<html>",
    headers: {},
    config: {} as never,
  });
}

describe("parseResultStream", () => {
  it("returns the final event after any number of heartbeats", () => {
    expect(parseResultStream(sse(beat, beat, result({ total: 42 })))).toEqual({
      type: "result",
      result: { total: 42 },
    });
  });

  it("reads error events and CRLF line endings", () => {
    const text = ': heartbeat\r\n\r\ndata: {"type":"error","status":404,"detail":"Workflow not found"}\r\n\r\n';
    expect(parseResultStream(text)).toEqual({ type: "error", status: 404, detail: "Workflow not found" });
  });

  it("returns null for a stream cut before its final event", () => {
    expect(parseResultStream(sse(beat, beat))).toBeNull();
    expect(parseResultStream(sse(beat, 'data: {"type":"res'))).toBeNull();
  });
});

describe("postResultStream", () => {
  it("asks for the heartbeat stream without a client timeout and returns its result", async () => {
    const { client, post } = clientAnswering(sse(beat, beat, result({ instructions: "Be brief." })));
    await expect(postResultStream(client, "/chats/instructions/draft", { title: "Sales" })).resolves.toEqual({
      instructions: "Be brief.",
    });
    expect(post).toHaveBeenCalledTimes(1);
    const [url, body, config] = post.mock.calls[0];
    expect([url, body]).toEqual(["/chats/instructions/draft", { title: "Sales" }]);
    expect(config.headers.Accept).toBe("text/event-stream");
    expect(keyOf(post, 0)).toMatch(/^[A-Za-z0-9_.:-]{8,128}$/);
    expect(config.timeout).toBe(0);
  });

  it("returns a JSON answer from a server that does not stream", async () => {
    const { client } = clientAnswering({ expression: "$input.total" });
    await expect(postResultStream(client, "/expressions/generate", {})).resolves.toEqual({
      expression: "$input.total",
    });
  });

  it("throws an error event as the AxiosError a JSON call would have thrown", async () => {
    const { client, post } = clientAnswering(
      sse(beat, 'data: {"type":"error","status":502,"detail":"The model request failed."}\n\n'),
    );
    const error = await postResultStream(client, "/x", {}).catch((caught: unknown) => caught);
    expect(axios.isAxiosError(error)).toBe(true);
    expect((error as AxiosError).response?.status).toBe(502);
    expect((error as AxiosError<{ detail: string }>).response?.data.detail).toBe("The model request failed.");
    expect(post).toHaveBeenCalledTimes(1);
  });

  it("reconnects with the same key after a dropped connection, a cut stream or a proxy failure", async () => {
    const { client, post } = clientAnswering(
      new AxiosError("Network Error", AxiosError.ERR_NETWORK),
      sse(beat, beat),
      proxyFailure(524),
      sse(beat, result({ entities_applied: 2 })),
    );
    await expect(postResultStream(client, "/memory/ai-insert", { text: "Ada" }, NO_WAIT)).resolves.toEqual({
      entities_applied: 2,
    });
    expect(post).toHaveBeenCalledTimes(4);
    expect(new Set([0, 1, 2, 3].map((call) => keyOf(post, call))).size).toBe(1);
  });

  it("does not resend a refusal or a cancelled request", async () => {
    const refusal = new AxiosError("Forbidden", AxiosError.ERR_BAD_REQUEST, undefined, undefined, {
      status: 403,
      statusText: "",
      data: { detail: "No access" },
      headers: {},
      config: {} as never,
    });
    for (const error of [refusal, new axios.CanceledError("Following someone")]) {
      const { client, post } = clientAnswering(error);
      await expect(postResultStream(client, "/x", {}, NO_WAIT)).rejects.toBe(error);
      expect(post).toHaveBeenCalledTimes(1);
    }
  });

  it("gives up with a clear message and keeps the key for the same request sent again", async () => {
    const lost = (): AxiosError => new AxiosError("Network Error", AxiosError.ERR_NETWORK);
    const { client, post } = clientAnswering(
      lost(),
      lost(),
      lost(),
      lost(),
      sse(beat, result({ id: "w1" })),
      sse(beat, result({ id: "w2" })),
    );
    await expect(postResultStream(client, "/widgets/ai-generate", { prompt: "Sales" }, NO_WAIT)).rejects.toThrow(
      LOST_CONNECTION_MESSAGE,
    );
    expect(post).toHaveBeenCalledTimes(4);

    await expect(postResultStream(client, "/widgets/ai-generate", { prompt: "Sales" }, NO_WAIT)).resolves.toEqual({
      id: "w1",
    });
    expect(keyOf(post, 4)).toBe(keyOf(post, 0));

    // Once answered, the same request again is a new one.
    await postResultStream(client, "/widgets/ai-generate", { prompt: "Sales" }, NO_WAIT);
    expect(keyOf(post, 5)).not.toBe(keyOf(post, 0));
  });
});
