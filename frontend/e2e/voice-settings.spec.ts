import { expect, test } from "@playwright/test";

import { prepareAuthenticatedPage } from "./support";

test("saves a built-in voice, which needs no credential", async ({ page }) => {
  await prepareAuthenticatedPage(page);
  const sampled: string[] = [];
  await page.route("**/api/voice/tts/stream**", async (route) => {
    sampled.push(new URL(route.request().url()).searchParams.get("voice_id") ?? "");
    await route.fulfill({ status: 200, contentType: "audio/mpeg", body: "" });
  });

  try {
    await page.goto("/");
    await page.getByTitle("Settings").click();
    await page.getByRole("button", { name: "Voice", exact: true }).click();

    // Without a saved voice, the one that works right away is selected.
    const provider = page.getByTestId("voice-provider-field").getByRole("combobox");
    await expect(provider).toHaveValue("heym");

    const voice = page.getByTestId("voice-built-in-field");
    await voice.getByRole("combobox").selectOption({ label: "Male 3" });
    await voice.getByRole("button", { name: "Listen" }).click();
    await expect.poll(() => sampled[0]).toBe("heym:M3");

    await page.getByRole("button", { name: "Save Voice Settings" }).click();
    await expect(page.getByText("Voice provider")).toBeHidden();

    const me = (await (await page.request.get("/api/auth/me")).json()) as {
      tts_credential_id: string | null;
      tts_voice_id: string | null;
    };
    expect(me.tts_credential_id).toBeNull();
    expect(me.tts_voice_id).toBe("heym:M3");

    // ElevenLabs still needs a credential and a voice of its own.
    await page.getByTitle("Settings").click();
    await page.getByRole("button", { name: "Voice", exact: true }).click();
    await provider.selectOption({ label: "ElevenLabs" });
    await expect(page.getByText("ElevenLabs Credential")).toBeVisible();
    await expect(page.getByRole("button", { name: "Save Voice Settings" })).toBeDisabled();
  } finally {
    await page.request.put("/api/auth/me", {
      data: { tts_credential_id: null, tts_voice_id: null },
    });
  }
});
