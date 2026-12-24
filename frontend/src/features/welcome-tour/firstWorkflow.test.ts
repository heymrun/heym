import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { checkNewcomer } from "@/features/welcome-tour/firstWorkflow";

const ANNA = "anna-id";
const BEN = "ben-id";
const OWN = { is_owner: true };
const SHARED = { is_owner: false };

function memoryStorage(): Pick<Storage, "getItem" | "setItem"> {
  const values = new Map<string, string>();
  return {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => void values.set(key, value),
  };
}

describe("checkNewcomer", () => {
  beforeEach(() => vi.stubGlobal("localStorage", memoryStorage()));
  afterEach(() => vi.unstubAllGlobals());

  it("greets somebody without a workflow on every visit", () => {
    expect(checkNewcomer(ANNA, [])).toBe(true);
    expect(checkNewcomer(ANNA, [])).toBe(true);
  });

  it("stops with the first workflow, also after it was deleted", () => {
    expect(checkNewcomer(ANNA, [OWN])).toBe(false);
    expect(checkNewcomer(ANNA, [])).toBe(false);
  });

  it("does not count workflows that somebody else shared", () => {
    expect(checkNewcomer(ANNA, [SHARED])).toBe(true);
    expect(checkNewcomer(ANNA, [SHARED, OWN])).toBe(false);
  });

  it("counts a row that does not say who owns it", () => {
    expect(checkNewcomer(ANNA, [{}])).toBe(false);
  });

  it("keeps two accounts in one browser apart", () => {
    expect(checkNewcomer(ANNA, [OWN])).toBe(false);
    expect(checkNewcomer(BEN, [])).toBe(true);
  });

  it("works when the browser refuses storage", () => {
    const refuse = (): never => {
      throw new Error("denied");
    };
    vi.stubGlobal("localStorage", { getItem: refuse, setItem: refuse });

    expect(checkNewcomer(ANNA, [])).toBe(true);
    expect(checkNewcomer(ANNA, [OWN])).toBe(false);
  });
});
