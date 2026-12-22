import { describe, expect, it } from "vitest";

import { isWebsiteAddress, readCookieExport } from "@/lib/browserCookies";

const SITE = "https://app.shop.example/orders";

describe("readCookieExport", () => {
  it("reads an array and a saved browser state", () => {
    const cookies = [{ name: "sid", value: "1", domain: ".shop.example" }];
    for (const text of [JSON.stringify(cookies), JSON.stringify({ cookies, origins: [] })]) {
      expect(readCookieExport(text, SITE)).toEqual({ cookies, usable: 1, skipped: 0, fitsSite: true, error: "" });
    }
  });

  it("leaves out entries without a name or a value", () => {
    const text = JSON.stringify([{ name: "sid", value: "1" }, { name: "a", value: "" }, { name: "b", value: null }, { value: "x" }, 5]);
    expect(readCookieExport(text, SITE)).toMatchObject({ usable: 1, skipped: 4, error: "" });
  });

  it("says when no cookie is for the website", () => {
    for (const [domain, fits] of [
      [".shop.example", true],
      ["app.shop.example", true],
      ["id.shop.example", false],
      ["myshop.example", false],
    ] as const) {
      expect(readCookieExport(JSON.stringify([{ name: "sid", value: "1", domain }]), SITE).fitsSite).toBe(fits);
    }
    expect(readCookieExport('[{"name":"a","value":"1","domain":"x.example"}]', "").fitsSite).toBe(true);
  });

  it("explains what is wrong and stays quiet while empty", () => {
    expect(readCookieExport("  ", SITE)).toMatchObject({ usable: 0, error: "" });
    for (const text of ["sid=1", "[", '{"sid":"1"}', "null", "[]", '[{"name":"a"}]']) {
      expect(readCookieExport(text, SITE).error).not.toBe("");
    }
  });
});

describe("isWebsiteAddress", () => {
  it("takes websites only", () => {
    for (const address of ["shop.example", SITE, "http://10.0.0.5:8080/a", "localhost:3000"]) expect(isWebsiteAddress(address)).toBe(true);
    for (const address of ["", "a b", "ftp://a.example", "https://a:b@c.example", "https://"]) expect(isWebsiteAddress(address)).toBe(false);
  });
});
