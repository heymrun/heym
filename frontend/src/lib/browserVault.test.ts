import { describe, expect, it } from "vitest";

import { baseSite } from "@/lib/browserVault";

describe("baseSite", () => {
  it.each([
    ["https://www.linkedin.com/login", "linkedin.com"],
    ["linkedin.com/signin?next=/feed", "linkedin.com"],
    ["  HTTPS://App.Example.com:8443/orders ", "app.example.com"],
    ["http://localhost:3000", "localhost"],
    // A name of two parts that starts with www is a website of its own.
    ["www.com", "www.com"],
    ["", ""],
    ["https://", ""],
    ["not a website", ""],
  ])("reads %j as %j", (address, site) => {
    expect(baseSite(address)).toBe(site);
  });
});
