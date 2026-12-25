import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { followStream, isProxyFailure, readPart, StreamLostError } from "@/lib/chatReconnect";

describe("followStream", () => {
  beforeEach(() => void vi.useFakeTimers());
  afterEach(() => void vi.useRealTimers());

  it("opens the stream again until the server is back", async () => {
    const answers = [new StreamLostError(), new TypeError("Failed to fetch"), null];
    const open = vi.fn(async (opened: () => void): Promise<void> => {
      const failure = answers.shift();
      if (failure) throw failure;
      opened();
    });
    const lost = vi.fn();
    const followed = followStream(open, lost, new AbortController().signal);
    await vi.advanceTimersByTimeAsync(10_000);
    await followed;
    expect(open).toHaveBeenCalledTimes(3);
    expect(lost).toHaveBeenCalledTimes(2);
  });

  it("does not repeat a request the server refused", async () => {
    const open = vi.fn(async (): Promise<void> => {
      throw new Error("Forbidden");
    });
    await expect(followStream(open, () => {}, new AbortController().signal)).rejects.toThrow("Forbidden");
    expect(open).toHaveBeenCalledTimes(1);
  });

  it("gives up after ten minutes without the server, counted from the last connection", async () => {
    let connected = true;
    const open = vi.fn(async (opened: () => void): Promise<void> => {
      if (connected) opened();
      throw new StreamLostError();
    });
    const outcome = vi.fn();
    void followStream(open, () => {}, new AbortController().signal).catch(outcome);
    await vi.advanceTimersByTimeAsync(20 * 60_000);
    expect(outcome).not.toHaveBeenCalled();
    connected = false;
    await vi.advanceTimersByTimeAsync(9 * 60_000);
    expect(outcome).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(2 * 60_000);
    expect(outcome).toHaveBeenCalledOnce();
  });

  it("stops waiting when the reader leaves", async () => {
    const controller = new AbortController();
    const open = vi.fn(async (): Promise<void> => {
      throw new StreamLostError();
    });
    const followed = followStream(open, () => {}, controller.signal);
    await vi.advanceTimersByTimeAsync(0);
    controller.abort();
    await followed;
    expect(open).toHaveBeenCalledTimes(1);
  });
});

describe("readPart", () => {
  beforeEach(() => void vi.useFakeTimers());
  afterEach(() => void vi.useRealTimers());

  it("gives up a stream without a sign of life and lets go of it", async () => {
    const cancelled = vi.fn();
    const stream = new ReadableStream<Uint8Array>({ start: (sink) => sink.enqueue(new Uint8Array([1])), cancel: cancelled });
    const reader = stream.getReader();
    expect((await readPart(reader)).value).toEqual(new Uint8Array([1]));
    const next = readPart(reader).catch((error: unknown) => error);
    await vi.advanceTimersByTimeAsync(30_000);
    expect(cancelled).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(10_000);
    expect(await next).toBeInstanceOf(StreamLostError);
    expect(cancelled).toHaveBeenCalledOnce();
  });
});

describe("isProxyFailure", () => {
  it("tells a server that is away from one that answered", () => {
    expect([502, 503, 504, 521].every(isProxyFailure)).toBe(true);
    expect([401, 404, 500].some(isProxyFailure)).toBe(false);
  });
});
