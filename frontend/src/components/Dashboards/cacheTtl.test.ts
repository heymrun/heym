import { describe, expect, it } from "vitest";

import {
  CACHE_TTL_ERROR,
  CACHE_TTL_MAX_SECONDS,
  displayCacheTtl,
  parseCacheTtl,
} from "@/components/Dashboards/cacheTtl";

describe("parseCacheTtl", () => {
  it.each([-60, 1.9, CACHE_TTL_MAX_SECONDS + 1, Number.NaN, "abc"])(
    "refuses %s with the inline message",
    (raw) => {
      expect(parseCacheTtl(raw)).toEqual({ value: null, error: CACHE_TTL_ERROR });
    },
  );

  it.each([
    [0, 0],
    ["", 0],
    [null, 0],
    [90, 90],
    ["30", 30],
    [CACHE_TTL_MAX_SECONDS, CACHE_TTL_MAX_SECONDS],
  ])("accepts %s as %s", (raw, expected) => {
    expect(parseCacheTtl(raw)).toEqual({ value: expected, error: null });
  });
});

describe("displayCacheTtl", () => {
  it("shows a stored negative value as 0 so renaming the widget still saves", () => {
    expect(displayCacheTtl(-60)).toBe(0);
    expect(parseCacheTtl(displayCacheTtl(-60))).toEqual({ value: 0, error: null });
  });

  it("keeps a valid stored value", () => {
    expect(displayCacheTtl(300)).toBe(300);
    expect(displayCacheTtl(0)).toBe(0);
  });
});
