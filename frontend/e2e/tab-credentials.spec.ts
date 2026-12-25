import { expect, test } from "@playwright/test";

import {
  acceptNextDialog,
  createWorkflow,
  deleteCredential,
  deleteWorkflow,
  expectOk,
  prepareAuthenticatedPage,
  selectSearchableOption,
} from "./support";

test.beforeEach(async ({ page }) => {
  await prepareAuthenticatedPage(page);
});

async function openCredentialDialog(page: import("@playwright/test").Page): Promise<void> {
  await page.goto("/?tab=credentials");
  await expect(
    page.getByRole("main").getByRole("heading", { name: "Credentials", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: /New Credential|Add Credential/ }).first().click();
}

async function selectCredentialType(
  page: import("@playwright/test").Page,
  optionLabel: string,
): Promise<void> {
  const combobox = page.locator("#cred-type");
  await combobox.click();
  await combobox.fill(optionLabel);
  const listboxId = await combobox.getAttribute("aria-controls");
  const listbox = listboxId ? page.locator(`#${listboxId}`) : page.getByRole("listbox");
  await listbox.getByRole("option", { name: optionLabel, exact: true }).click();
  await expect(combobox).toHaveValue(optionLabel);
}

async function reselectCurrentCredentialType(
  page: import("@playwright/test").Page,
): Promise<void> {
  const combobox = page.locator("#cred-type");
  const optionLabel = await combobox.inputValue();
  await combobox.click();
  const listboxId = await combobox.getAttribute("aria-controls");
  const listbox = listboxId ? page.locator(`#${listboxId}`) : page.getByRole("listbox");
  await listbox.getByRole("option", { name: optionLabel, exact: true }).click();
  await expect(combobox).toHaveValue(optionLabel);
}

test("keeps the credential type when the selected option is clicked again", async ({ page }) => {
  await openCredentialDialog(page);
  await selectCredentialType(page, "Header Authorization");
  await expect(page.getByLabel("Header Key")).toBeVisible();

  await reselectCurrentCredentialType(page);

  await expect(page.locator("#cred-type")).toHaveValue("Header Authorization");
  await expect(page.getByLabel("Header Key")).toBeVisible();
});

test("creates and deletes a bearer credential", async ({ page }) => {
  const credentialName = `e2e-bearer-${Date.now()}`;

  await openCredentialDialog(page);
  await page.getByLabel("Name").fill(credentialName);
  await selectCredentialType(page, "Authorization Bearer Token");
  await page.getByLabel("Bearer Token").fill("e2e-secret-token");

  const credentialResponsePromise = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      new URL(response.url()).pathname === "/api/credentials",
  );
  await page.getByRole("button", { name: "Create", exact: true }).click();
  const credential = (await (await credentialResponsePromise).json()) as { id: string };

  const credentialCard = page.getByTestId(`credential-card-${credential.id}`);
  await expect(credentialCard).toBeVisible();
  await acceptNextDialog(
    page,
    () => page.getByTestId(`credential-delete-${credential.id}`).click(),
    "Are you sure you want to delete this credential?",
  );
  await expect(credentialCard).toBeHidden();
});

test("creates a header credential with type-specific fields and deletes it", async ({ page }) => {
  const credentialName = `e2e-header-${Date.now()}`;

  await openCredentialDialog(page);
  await page.getByLabel("Name").fill(credentialName);

  // Switching the type swaps in type-specific fields (Header Key/Value).
  await selectCredentialType(page, "Header Authorization");
  await page.getByLabel("Header Key").fill("X-Custom-Header");
  await page.getByLabel("Header Value").fill("e2e-header-value");

  const credentialResponsePromise = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      new URL(response.url()).pathname === "/api/credentials",
  );
  await page.getByRole("button", { name: "Create", exact: true }).click();
  const credential = (await (await credentialResponsePromise).json()) as { id: string };

  const credentialCard = page.getByTestId(`credential-card-${credential.id}`);
  await expect(credentialCard).toBeVisible();
  await expect(credentialCard).toContainText(credentialName);

  await acceptNextDialog(
    page,
    () => page.getByTestId(`credential-delete-${credential.id}`).click(),
    "Are you sure you want to delete this credential?",
  );
  await expect(credentialCard).toBeHidden();
});

test("creates and deletes a Linear credential", async ({ page }) => {
  const credentialName = `e2e-linear-${Date.now()}`;

  await openCredentialDialog(page);
  await page.getByLabel("Name").fill(credentialName);
  await selectCredentialType(page, "Linear");
  await page.getByLabel("API Key").fill("lin_api_e2e_test");
  await expect(page.getByTestId("linear-test-connection-button")).toBeVisible();

  await page.route("**/api/credentials/test", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        success: true,
        message: "Connected as E2E User",
      }),
    });
  });

  const testResponsePromise = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      new URL(response.url()).pathname === "/api/credentials/test",
  );
  await page.getByTestId("linear-test-connection-button").click();
  await testResponsePromise;
  await expect(page.getByText("Connected as E2E User")).toBeVisible();

  const credentialResponsePromise = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      new URL(response.url()).pathname === "/api/credentials",
  );
  await page.getByRole("button", { name: "Create", exact: true }).click();
  const credential = (await (await credentialResponsePromise).json()) as { id: string };

  const credentialCard = page.getByTestId(`credential-card-${credential.id}`);
  await expect(credentialCard).toBeVisible();
  await expect(credentialCard).toContainText(credentialName);
  await expect(credentialCard).toContainText("Linear");

  await acceptNextDialog(
    page,
    () => page.getByTestId(`credential-delete-${credential.id}`).click(),
    "Are you sure you want to delete this credential?",
  );
  await expect(credentialCard).toBeHidden();
});

test("creates and deletes a Sentry credential with base URL and test connection", async ({
  page,
}) => {
  const credentialName = `e2e-sentry-${Date.now()}`;

  await openCredentialDialog(page);
  await page.getByLabel("Name").fill(credentialName);
  await selectCredentialType(page, "Sentry");
  await page.getByLabel("API Key").fill("sntrys_e2e_test");
  await page.getByLabel("Sentry Base URL (Optional)").fill("https://sentry.example.com");
  await expect(page.getByTestId("sentry-test-connection-button")).toBeVisible();

  await page.route("**/api/credentials/test", async (route) => {
    const payload = route.request().postDataJSON() as {
      type?: string;
      config?: { api_token?: string; base_url?: string };
    };
    expect(payload.type).toBe("sentry");
    expect(payload.config?.api_token).toBe("sntrys_e2e_test");
    expect(payload.config?.base_url).toBe("https://sentry.example.com");
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        success: true,
        message: "Connected. 2 organization(s) visible.",
      }),
    });
  });

  const testResponsePromise = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      new URL(response.url()).pathname === "/api/credentials/test",
  );
  await page.getByTestId("sentry-test-connection-button").click();
  await testResponsePromise;
  await expect(page.getByText("Connected. 2 organization(s) visible.")).toBeVisible();

  const credentialResponsePromise = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      new URL(response.url()).pathname === "/api/credentials",
  );
  await page.getByRole("button", { name: "Create", exact: true }).click();
  const credential = (await (await credentialResponsePromise).json()) as { id: string };

  const credentialCard = page.getByTestId(`credential-card-${credential.id}`);
  await expect(credentialCard).toBeVisible();
  await expect(credentialCard).toContainText(credentialName);
  await expect(credentialCard).toContainText("Sentry");

  await acceptNextDialog(
    page,
    () => page.getByTestId(`credential-delete-${credential.id}`).click(),
    "Are you sure you want to delete this credential?",
  );
  await expect(credentialCard).toBeHidden();
});

test("creates and deletes a Notion internal token credential", async ({ page }) => {
  const credentialName = `e2e-notion-${Date.now()}`;

  await openCredentialDialog(page);
  await page.getByLabel("Name").fill(credentialName);
  await selectCredentialType(page, "Notion (Token or OAuth)");
  await expect(page.locator('label[for="cred-notion-token"]')).toBeVisible();
  await page.getByLabel("Internal Integration Token").fill("ntn_e2e_internal_token");

  const credentialResponsePromise = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      new URL(response.url()).pathname === "/api/credentials",
  );
  await page.getByRole("button", { name: "Create", exact: true }).click();
  const credential = (await (await credentialResponsePromise).json()) as { id: string };

  const credentialCard = page.getByTestId(`credential-card-${credential.id}`);
  await expect(credentialCard).toBeVisible();
  await expect(credentialCard).toContainText(credentialName);

  await acceptNextDialog(
    page,
    () => page.getByTestId(`credential-delete-${credential.id}`).click(),
    "Are you sure you want to delete this credential?",
  );
  await expect(credentialCard).toBeHidden();
});

test("shows Linear test connection failure message", async ({ page }) => {
  await openCredentialDialog(page);
  await page.getByLabel("Name").fill(`e2e-linear-fail-${Date.now()}`);
  await selectCredentialType(page, "Linear");
  await page.getByLabel("API Key").fill("lin_api_invalid");

  await page.route("**/api/credentials/test", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        success: false,
        message: "Linear API error: Not authorized",
      }),
    });
  });

  await page.getByTestId("linear-test-connection-button").click();
  await expect(
    page.locator(".text-xs.text-destructive", {
      hasText: "Linear API error: Not authorized",
    }),
  ).toBeVisible();
});

test("filters credentials by name with the search input", async ({ page }) => {
  const credentialName = `e2e-search-${Date.now()}`;
  const createResponse = await page.request.post("/api/credentials", {
    data: { name: credentialName, type: "openai", config: { api_key: "sk-e2e-test" } },
  });
  await expectOk(createResponse);
  const credential = (await createResponse.json()) as { id: string };

  try {
    await page.goto("/?tab=credentials");
    const searchInput = page.locator("#credential-search");
    await expect(searchInput).toBeVisible();

    await searchInput.fill(credentialName);
    await expect(page.getByTestId(`credential-card-${credential.id}`)).toBeVisible();

    await searchInput.fill("definitely-not-present-credential");
    await expect(page.getByText("No credentials found")).toBeVisible();

    await page.keyboard.press("Escape");
    await expect(searchInput).toHaveValue("");
    await expect(searchInput).not.toBeFocused();
    await expect(page.getByTestId(`credential-card-${credential.id}`)).toBeVisible();

    await page.locator("body").click({ position: { x: 5, y: 5 } });
    await page.keyboard.press("Control+f");
    await expect(searchInput).toBeFocused();
  } finally {
    await deleteCredential(page, credential.id);
  }
});

test("tests an existing Linear credential without re-entering the API key", async ({ page }) => {
  const credentialName = `e2e-linear-edit-${Date.now()}`;
  const createResponse = await page.request.post("/api/credentials", {
    data: {
      name: credentialName,
      type: "linear",
      config: { api_key: "lin_api_e2e_stored" },
    },
  });
  await expectOk(createResponse);
  const credential = (await createResponse.json()) as { id: string };

  try {
    await page.goto("/?tab=credentials");
    await page.getByTestId(`credential-card-${credential.id}`).click();
    await expect(page.getByRole("heading", { name: "Edit Credential" })).toBeVisible();

    await page.route("**/api/credentials/test", async (route) => {
      const payload = route.request().postDataJSON() as {
        type?: string;
        config?: { api_key?: string };
        credential_id?: string;
      };
      expect(payload.type).toBe("linear");
      expect(payload.credential_id).toBe(credential.id);
      expect(payload.config?.api_key ?? "").toBe("");
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          message: "Connected as Stored User",
        }),
      });
    });

    await page.getByTestId("linear-test-connection-button").click();
    await expect(page.getByText("Connected as Stored User")).toBeVisible();
  } finally {
    await page.request.delete(`/api/credentials/${credential.id}`);
  }
});

test("configures a Notion node with a saved credential and operation", async ({ page }) => {
  const credentialName = `e2e-notion-node-${Date.now()}`;
  const credentialResponse = await page.request.post("/api/credentials", {
    data: {
      name: credentialName,
      type: "notion",
      config: { api_token: "ntn_e2e_node_token" },
    },
  });
  await expectOk(credentialResponse);
  const credential = (await credentialResponse.json()) as { id: string };
  const workflow = await createWorkflow(page, `Notion Workflow ${Date.now()}`, [
    {
      id: "notion-node",
      type: "notion",
      position: { x: 200, y: 150 },
      data: {
        label: "notion",
        credentialId: credential.id,
        notionOperation: "search",
        notionQuery: "Roadmap",
      },
    },
  ]);

  try {
    await page.route("**/api/credentials/*/notion/data-sources**", async (route) => {
      await route.fulfill({
        json: { data_sources: [], next_cursor: null, has_more: false, success: true },
      });
    });
    await page.route("**/api/credentials/*/notion/pages**", async (route) => {
      await route.fulfill({
        json: { pages: [], next_cursor: null, has_more: false, success: true },
      });
    });
    await page.goto(`/workflows/${workflow.id}`);
    const notionNode = page.locator('.vue-flow__node[data-id="notion-node"]');
    await expect(notionNode).toBeVisible();
    const searchQueryDialogHeading = page.getByRole("heading", { name: "notion – Search Query" });

    await notionNode.dblclick();
    await expect(searchQueryDialogHeading).toBeHidden();

    const propertiesPanel = page.locator(".properties-panel");
    await expect(propertiesPanel.getByText("Notion", { exact: true })).toBeVisible();
    const selects = propertiesPanel.locator("select");
    await expect(selects.nth(0)).toHaveValue(credential.id);
    const operationField = page.getByTestId("notion-operation-field");
    await expect(operationField.getByRole("combobox")).toHaveValue("Search");
    await expect(propertiesPanel.getByText("Search Query", { exact: true })).toBeVisible();

    await notionNode.dblclick();
    await expect(searchQueryDialogHeading).toBeVisible();
    await page.keyboard.press("Escape");

    await selectSearchableOption(page, operationField, "Get Page");
    await expect(propertiesPanel.getByText("Page ID", { exact: true })).toBeVisible();
    await notionNode.dblclick();
    await expect(page.getByRole("heading", { name: "notion – Page ID" })).toBeVisible();
    await page.keyboard.press("Escape");
    await page.getByTestId("save-workflow-button").click();
    await expect(page.getByTestId("save-workflow-button")).toBeDisabled();
  } finally {
    await deleteWorkflow(page, workflow.id);
    await deleteCredential(page, credential.id);
  }
});

test("signs in to ChatGPT with a device code and saves the Codex credential", async ({
  page,
  context,
}) => {
  const credentialName = `e2e-codex-device-${Date.now()}`;
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  let approved = false;
  await page.route("**/api/credentials/codex/oauth/device/start", (route) =>
    route.fulfill({
      json: {
        user_code: "E2E-CODE1",
        verification_url: "https://auth.openai.com/codex/device",
        interval: 1,
        expires_at: new Date(Date.now() + 15 * 60_000).toISOString(),
        state: "sealed-e2e-state",
      },
    }),
  );
  await page.route("**/api/credentials/codex/oauth/device/poll", async (route) => {
    expect(route.request().postDataJSON()).toEqual({ state: "sealed-e2e-state" });
    await route.fulfill({
      json: approved
        ? {
            status: "complete",
            config: {
              auth_mode: "chatgpt",
              access_token: "e2e-access-token",
              refresh_token: "e2e-refresh-token",
              id_token: "",
              account_id: "acct-e2e",
              expires_at: null,
            },
            account_id: "acct-e2e",
          }
        : { status: "pending", config: null, account_id: "" },
    });
  });
  await context.route("https://auth.openai.com/**", (route) =>
    route.fulfill({ contentType: "text/html", body: "<title>OpenAI</title>" }),
  );

  await openCredentialDialog(page);
  await page.getByLabel("Name").fill(credentialName);
  await selectCredentialType(page, "OpenAI Codex");
  await page.getByTestId("codex-device-sign-in").click();

  await expect(page.getByTestId("codex-device-code")).toHaveText("E2E-CODE1");
  await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe("E2E-CODE1");
  await expect(page.getByRole("button", { name: "Create", exact: true })).toBeDisabled();

  const popupPromise = page.waitForEvent("popup");
  await page.getByTestId("codex-open-openai").click();
  const popup = await popupPromise;
  expect(popup.url()).toBe("https://auth.openai.com/codex/device");
  approved = true;

  await expect(page.getByText(/Connected to ChatGPT \(acct-e2e\)/)).toBeVisible();
  await expect.poll(() => popup.isClosed()).toBe(true);
  await expect(page.getByTestId("codex-device-code-panel")).toBeHidden();

  const credentialResponsePromise = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      new URL(response.url()).pathname === "/api/credentials",
  );
  await page.getByRole("button", { name: "Create", exact: true }).click();
  const credentialResponse = await credentialResponsePromise;
  expect(credentialResponse.status()).toBe(201);
  const credential = (await credentialResponse.json()) as { id: string };
  try {
    await expect(page.getByTestId(`credential-card-${credential.id}`)).toBeVisible();
  } finally {
    await deleteCredential(page, credential.id);
  }
});

test("clears an OpenCode optional base URL without re-entering the API key", async ({ page }) => {
  const credentialName = `e2e-opencode-base-url-${Date.now()}`;
  const customBaseUrl = "https://gateway.example.com/v1";
  const createResponse = await page.request.post("/api/credentials", {
    data: {
      name: credentialName,
      type: "opencode",
      config: { api_key: "oc_e2e_initial", base_url: customBaseUrl },
    },
  });
  await expectOk(createResponse);
  const credential = (await createResponse.json()) as {
    id: string;
    public_fields?: { base_url?: string | null };
  };
  expect(credential.public_fields?.base_url).toBe(customBaseUrl);

  try {
    await page.goto("/?tab=credentials");
    await page.getByTestId(`credential-card-${credential.id}`).click();
    await expect(page.getByRole("heading", { name: "Edit Credential" })).toBeVisible();

    const urlInput = page.getByLabel("Gateway Base URL (Optional)");
    await expect(urlInput).toHaveValue(customBaseUrl);

    await urlInput.fill("");
    const updateResponsePromise = page.waitForResponse(
      (response) =>
        response.request().method() === "PUT" &&
        new URL(response.url()).pathname === `/api/credentials/${credential.id}`,
    );
    await page.getByRole("button", { name: "Save Changes", exact: true }).click();
    const updateResponse = await updateResponsePromise;
    expect(updateResponse.status()).toBe(200);
    expect(
      (updateResponse.request().postDataJSON() as { config?: Record<string, unknown> }).config,
    ).toEqual({ api_key: "", base_url: "" });
    const updated = (await updateResponse.json()) as {
      public_fields?: { base_url?: string | null };
    };
    expect(updated.public_fields?.base_url ?? null).toBeNull();

    await page.reload();
    await page.getByTestId(`credential-card-${credential.id}`).click();
    await expect(page.getByRole("heading", { name: "Edit Credential" })).toBeVisible();
    await expect(page.getByLabel("Gateway Base URL (Optional)")).toHaveValue("");
  } finally {
    await deleteCredential(page, credential.id);
  }
});

test("prefills, preserves on token rotation, and clears GitHub optional base URL", async ({
  page,
}) => {
  const credentialName = `e2e-github-base-url-${Date.now()}`;
  const customBaseUrl = "https://github.example.com/api/v3";
  const createResponse = await page.request.post("/api/credentials", {
    data: {
      name: credentialName,
      type: "github",
      config: { api_key: "ghp_e2e_initial", base_url: customBaseUrl },
    },
  });
  await expectOk(createResponse);
  const credential = (await createResponse.json()) as {
    id: string;
    public_fields?: { base_url?: string | null };
  };
  expect(credential.public_fields?.base_url).toBe(customBaseUrl);

  try {
    await page.goto("/?tab=credentials");
    await page.getByTestId(`credential-card-${credential.id}`).click();
    await expect(page.getByRole("heading", { name: "Edit Credential" })).toBeVisible();

    const urlInput = page.getByLabel("GitHub API Base URL (Optional)");
    await expect(urlInput).toHaveValue(customBaseUrl);

    // Rotate only the token; the prefilled base URL must stay intact.
    await page.getByLabel("API Key").fill("ghp_e2e_rotated");
    const rotateResponsePromise = page.waitForResponse(
      (response) =>
        response.request().method() === "PUT" &&
        new URL(response.url()).pathname === `/api/credentials/${credential.id}`,
    );
    await page.getByRole("button", { name: "Save Changes", exact: true }).click();
    const rotateResponse = await rotateResponsePromise;
    expect(rotateResponse.status()).toBe(200);
    const rotated = (await rotateResponse.json()) as {
      public_fields?: { base_url?: string | null };
    };
    expect(rotated.public_fields?.base_url).toBe(customBaseUrl);

    // Reopen, clear only the base URL without entering a token, and save.
    await page.reload();
    await page.getByTestId(`credential-card-${credential.id}`).click();
    await expect(page.getByRole("heading", { name: "Edit Credential" })).toBeVisible();
    await expect(page.getByLabel("GitHub API Base URL (Optional)")).toHaveValue(customBaseUrl);
    await page.getByLabel("GitHub API Base URL (Optional)").fill("");

    const clearResponsePromise = page.waitForResponse(
      (response) =>
        response.request().method() === "PUT" &&
        new URL(response.url()).pathname === `/api/credentials/${credential.id}`,
    );
    await page.getByRole("button", { name: "Save Changes", exact: true }).click();
    const clearResponse = await clearResponsePromise;
    expect(clearResponse.status()).toBe(200);
    expect(
      (clearResponse.request().postDataJSON() as { config?: Record<string, unknown> }).config,
    ).toEqual({ api_key: "", base_url: "" });
    const cleared = (await clearResponse.json()) as {
      public_fields?: { base_url?: string | null };
    };
    expect(cleared.public_fields?.base_url ?? null).toBeNull();

    await page.reload();
    await page.getByTestId(`credential-card-${credential.id}`).click();
    await expect(page.getByRole("heading", { name: "Edit Credential" })).toBeVisible();
    await expect(page.getByLabel("GitHub API Base URL (Optional)")).toHaveValue("");
  } finally {
    await deleteCredential(page, credential.id);
  }
});

test("prefills, preserves on token rotation, tests cleared, and clears Sentry optional base URL", async ({
  page,
}) => {
  const credentialName = `e2e-sentry-base-url-${Date.now()}`;
  const customBaseUrl = "https://sentry.example.com";
  const createResponse = await page.request.post("/api/credentials", {
    data: {
      name: credentialName,
      type: "sentry",
      config: { api_token: "sntrys_e2e_initial", base_url: customBaseUrl },
    },
  });
  await expectOk(createResponse);
  const credential = (await createResponse.json()) as {
    id: string;
    public_fields?: { base_url?: string | null };
  };
  expect(credential.public_fields?.base_url).toBe(customBaseUrl);

  try {
    await page.goto("/?tab=credentials");
    await page.getByTestId(`credential-card-${credential.id}`).click();
    await expect(page.getByRole("heading", { name: "Edit Credential" })).toBeVisible();

    const urlInput = page.getByLabel("Sentry Base URL (Optional)");
    await expect(urlInput).toHaveValue(customBaseUrl);

    // Rotate only the token; the prefilled base URL must stay intact.
    await page.getByLabel("API Key").fill("sntrys_e2e_rotated");
    const rotateResponsePromise = page.waitForResponse(
      (response) =>
        response.request().method() === "PUT" &&
        new URL(response.url()).pathname === `/api/credentials/${credential.id}`,
    );
    await page.getByRole("button", { name: "Save Changes", exact: true }).click();
    const rotateResponse = await rotateResponsePromise;
    expect(rotateResponse.status()).toBe(200);
    const rotated = (await rotateResponse.json()) as {
      public_fields?: { base_url?: string | null };
    };
    expect(rotated.public_fields?.base_url).toBe(customBaseUrl);

    // Reopen, clear only the base URL, verify Test Connection sends base_url: "", then save.
    await page.reload();
    await page.getByTestId(`credential-card-${credential.id}`).click();
    await expect(page.getByRole("heading", { name: "Edit Credential" })).toBeVisible();
    await expect(page.getByLabel("Sentry Base URL (Optional)")).toHaveValue(customBaseUrl);
    await page.getByLabel("Sentry Base URL (Optional)").fill("");

    await page.route("**/api/credentials/test", async (route) => {
      const payload = route.request().postDataJSON() as {
        type?: string;
        credential_id?: string;
        config?: Record<string, unknown>;
      };
      expect(payload.type).toBe("sentry");
      expect(payload.credential_id).toBe(credential.id);
      expect(payload.config).toEqual({ api_token: "", base_url: "" });
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          message: "Connected. At least one organization is visible.",
        }),
      });
    });

    await page.getByTestId("sentry-test-connection-button").click();
    await expect(page.getByText("Connected. At least one organization is visible.")).toBeVisible();

    const clearResponsePromise = page.waitForResponse(
      (response) =>
        response.request().method() === "PUT" &&
        new URL(response.url()).pathname === `/api/credentials/${credential.id}`,
    );
    await page.getByRole("button", { name: "Save Changes", exact: true }).click();
    const clearResponse = await clearResponsePromise;
    expect(clearResponse.status()).toBe(200);
    expect(
      (clearResponse.request().postDataJSON() as { config?: Record<string, unknown> }).config,
    ).toEqual({ api_token: "", base_url: "" });
    const cleared = (await clearResponse.json()) as {
      public_fields?: { base_url?: string | null };
    };
    expect(cleared.public_fields?.base_url ?? null).toBeNull();

    await page.reload();
    await page.getByTestId(`credential-card-${credential.id}`).click();
    await expect(page.getByRole("heading", { name: "Edit Credential" })).toBeVisible();
    await expect(page.getByLabel("Sentry Base URL (Optional)")).toHaveValue("");
  } finally {
    await deleteCredential(page, credential.id);
  }
});

test("keeps values in a browser agent's vault without showing them again", async ({ page }) => {
  const createResponse = await page.request.post("/api/credentials", {
    data: {
      name: `e2e-browser-vault-${Date.now()}`,
      type: "browser_session",
      config: {
        base_url: "https://www.shop.example/orders",
        cookies: JSON.stringify([{ name: "session", value: "e2e-cookie", domain: ".shop.example" }]),
      },
    },
  });
  await expectOk(createResponse);
  const credential = (await createResponse.json()) as { id: string };
  const vaultPath = `/api/credentials/${credential.id}/vault`;
  const secret = "e2e-vault-secret";
  const answers: string[] = [];
  page.on("response", async (response) => {
    if (new URL(response.url()).pathname.startsWith(vaultPath) && response.status() !== 204) {
      answers.push(await response.text());
    }
  });
  const openAgent = async (): Promise<void> => {
    await page.goto("/?tab=credentials");
    await page.getByTestId(`credential-card-${credential.id}`).click();
    await expect(page.getByRole("heading", { name: "Edit Credential" })).toBeVisible();
  };
  const vault = page.getByTestId("browser-vault");
  const form = page.getByTestId("browser-vault-form");

  try {
    await openAgent();
    await vault.getByRole("button", { name: "Add value" }).click();
    await expect(form.getByLabel("Website")).toHaveValue("shop.example");
    await form.getByLabel("Key").fill("shop_password");
    await form.getByLabel("Description").fill("Password of the shop account");
    await form.getByRole("button", { name: "Save value" }).click();
    await expect(form.getByRole("alert")).toHaveText("Enter a value.");
    await form.getByLabel("Value", { exact: true }).fill(secret);
    await form.getByRole("button", { name: "Save value" }).click();
    await expect(vault.getByRole("listitem")).toContainText("shop_password");

    // Opened again: the key and the description are there, the value is not. Left blank, it stays.
    await openAgent();
    await vault.getByRole("button", { name: "Edit shop_password" }).click();
    await expect(form.getByLabel("Description")).toHaveValue("Password of the shop account");
    await expect(form.getByLabel("Value", { exact: true })).toHaveValue("");
    await form.getByLabel("Description").fill("Password of the team account");
    const update = page.waitForRequest((request) => request.method() === "PUT" && request.url().includes(vaultPath));
    // The dialog's own button saves the open entry too.
    await page.getByRole("button", { name: "Save Changes", exact: true }).click();
    expect(((await update).postDataJSON() as { value: string | null }).value).toBeNull();
    await expect(page.getByRole("heading", { name: "Edit Credential" })).toBeHidden();

    await openAgent();
    const entry = vault.getByRole("listitem");
    await expect(entry).toContainText("Password of the team account");
    await acceptNextDialog(
      page,
      () => vault.getByRole("button", { name: "Delete shop_password" }).click(),
      'Delete "shop_password" from the vault? Its value cannot be restored.',
    );
    await expect(entry).toHaveCount(0);

    expect(answers.length).toBeGreaterThan(3);
    expect(answers.join("\n")).not.toContain(secret);
  } finally {
    await deleteCredential(page, credential.id);
  }
});
