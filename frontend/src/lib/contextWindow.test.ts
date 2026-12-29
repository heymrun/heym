import { describe, expect, it } from "vitest";

import { formatContextWindow, parseContextWindow } from "./contextWindow";

describe("parseContextWindow", () => {
  it.each([
    ["200000", 200_000],
    ["200,000", 200_000],
    ["200.000", 200_000],
    ["1.048.576", 1_048_576],
    [" 200 000 ", 200_000],
    ["200K", 200_000],
    ["200 k", 200_000],
    ["1M", 1_000_000],
    ["1.05M", 1_050_000],
    ["1,05m", 1_050_000],
    ["1000", 1_000],
  ])("reads %s", (text, tokens) => {
    expect(parseContextWindow(text)).toBe(tokens);
  });

  it.each(["", "128", "0", "-200000", "1.05", "1,000.000", "20,00", "200KB", "1e6", "abc", "500M"])(
    "refuses %s",
    (text) => {
      expect(parseContextWindow(text)).toBeNull();
    },
  );
});

describe("formatContextWindow", () => {
  it.each([
    [null, "—"],
    [202_752, "203K"],
    [999_999, "1M"],
    [1_048_576, "1.05M"],
  ])("shows %s as %s", (tokens, text) => {
    expect(formatContextWindow(tokens)).toBe(text);
  });
});
