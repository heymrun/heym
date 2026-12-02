import { describe, expect, it } from "vitest";

import {
  isTerminalStreamHttpStatus,
  isUuid,
  StreamHttpError,
} from "./streamErrors";

describe("StreamHttpError", () => {
  it("stores the HTTP status and defaults the message", () => {
    const err = new StreamHttpError(422);
    expect(err).toBeInstanceOf(Error);
    expect(err.name).toBe("StreamHttpError");
    expect(err.status).toBe(422);
    expect(err.message).toBe("HTTP error! status: 422");
  });

  it("preserves a custom detail message", () => {
    const err = new StreamHttpError(404, "Execution not found");
    expect(err.status).toBe(404);
    expect(err.message).toBe("Execution not found");
  });
});

describe("isTerminalStreamHttpStatus", () => {
  it("treats non-retryable client statuses as terminal", () => {
    expect(isTerminalStreamHttpStatus(400)).toBe(true);
    expect(isTerminalStreamHttpStatus(401)).toBe(true);
    expect(isTerminalStreamHttpStatus(403)).toBe(true);
    expect(isTerminalStreamHttpStatus(404)).toBe(true);
    expect(isTerminalStreamHttpStatus(422)).toBe(true);
  });

  it("keeps transient and server statuses retryable", () => {
    expect(isTerminalStreamHttpStatus(408)).toBe(false);
    expect(isTerminalStreamHttpStatus(423)).toBe(false);
    expect(isTerminalStreamHttpStatus(429)).toBe(false);
    expect(isTerminalStreamHttpStatus(500)).toBe(false);
    expect(isTerminalStreamHttpStatus(502)).toBe(false);
    expect(isTerminalStreamHttpStatus(503)).toBe(false);
  });
});

describe("isUuid", () => {
  it("accepts canonical UUIDs regardless of case", () => {
    expect(isUuid("33e594d3-b049-479a-bf49-3e3de176abab")).toBe(true);
    expect(isUuid("33E594D3-B049-479A-BF49-3E3DE176ABAB")).toBe(true);
  });

  it("rejects malformed or trailing-garbage execution ids", () => {
    expect(isUuid("33e594d3-b049-479a-bf49-3e3de176ababasda")).toBe(false);
    expect(isUuid("not-a-uuid")).toBe(false);
    expect(isUuid("")).toBe(false);
  });
});
