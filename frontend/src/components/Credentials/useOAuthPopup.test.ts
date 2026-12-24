import { describe, expect, it } from "vitest";

import type { Credential } from "@/types/credential";

import { returnsElsewhere, signedInSince } from "@/components/Credentials/useOAuthPopup";

const AUTH = "https://accounts.google.com/o/oauth2/v2/auth";

function credential(over: Partial<Credential> = {}): Credential {
  return {
    id: "credential-1",
    name: "Sheets",
    type: "google_sheets",
    masked_value: "connected",
    header_key: null,
    created_at: "2026-12-01T08:00:00Z",
    updated_at: "2026-12-01T08:00:00Z",
    ...over,
  };
}

describe("returnsElsewhere", () => {
  it("compares the callback's origin with the page that shows the dialog", () => {
    const callback = encodeURIComponent("https://heym.example.com/api/credentials/linear/oauth/callback");
    const url = `${AUTH}?client_id=a&redirect_uri=${callback}`;

    expect(returnsElsewhere(url, "https://heym.example.com")).toBe(false);
    expect(returnsElsewhere(url, "https://work.example.com")).toBe(true);
  });

  it("expects the message when the address says nothing", () => {
    expect(returnsElsewhere(AUTH, "https://heym.example.com")).toBe(false);
    expect(returnsElsewhere("not an address", "https://heym.example.com")).toBe(false);
  });
});

describe("signedInSince", () => {
  it("takes the first sign-in as soon as the account is connected", () => {
    expect(signedInSince(null, credential({ masked_value: "1234567**" }))).toBe(false);
    expect(signedInSince(null, credential())).toBe(true);
    expect(signedInSince(null, credential({ masked_value: "connected (sam@example.com)" }))).toBe(true);
  });

  it("waits for a new sign-in while the old one is still stored", () => {
    const ended = credential({ sign_in_ended: true });

    expect(signedInSince(ended, ended)).toBe(false);
    expect(signedInSince(ended, credential({ sign_in_ended: true, updated_at: "2026-12-02T08:00:00Z" }))).toBe(false);
    expect(signedInSince(credential(), credential())).toBe(false);
    expect(signedInSince(ended, credential({ updated_at: "2026-12-02T08:00:00Z" }))).toBe(true);
  });
});
