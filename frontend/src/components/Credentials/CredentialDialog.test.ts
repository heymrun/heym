import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

import { credentialSaveErrorMessage } from "@/components/Credentials/credentialSaveError";

describe("CredentialDialog save error formatting", () => {
  it("prefers response.data.detail for Axios errors", () => {
    const axiosError = Object.assign(new Error("Request failed with status code 400"), {
      isAxiosError: true,
      response: {
        data: {
          detail: "Grist credential requires api_key",
        },
      },
    });

    expect(credentialSaveErrorMessage(axiosError)).toBe("Grist credential requires api_key");
  });

  it("falls back to err.message when no detail is present", () => {
    const err = new Error("Network Error");
    expect(credentialSaveErrorMessage(err)).toBe("Network Error");
  });

  it("falls back to a generic message for non-Error values", () => {
    expect(credentialSaveErrorMessage("unexpected")).toBe("Failed to save credential");
  });

  it("is wired into CredentialDialog.vue", () => {
    const source = readFileSync(
      resolve(__dirname, "CredentialDialog.vue"),
      "utf-8",
    );
    expect(source).toContain("credentialSaveErrorMessage");
  });

  it("describes Telegram secret_token as required for Telegram Trigger webhooks", () => {
    const source = readFileSync(
      resolve(__dirname, "CredentialDialog.vue"),
      "utf-8",
    );
    expect(source).toContain("Required for Telegram Trigger webhooks");
    expect(source).toContain("Optional only for outbound-only bots.");
    expect(source).toContain("Leave blank while editing to keep the existing token.");
    expect(source).not.toContain("Optional extra verification secret");
    expect(source).not.toContain("Optional. If set, Telegram must send the same secret");
  });
});
