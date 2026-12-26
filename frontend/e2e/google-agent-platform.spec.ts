import { expect, test, type Page, type Request } from "@playwright/test";

import {
  createWorkflow,
  deleteCredential,
  deleteWorkflow,
  expectOk,
  prepareAuthenticatedPage,
} from "./support";

const KEY = "e2e-agent-platform-key";

interface CredentialRequest {
  config: Record<string, string>;
}

test.beforeEach(async ({ page }) => {
  await prepareAuthenticatedPage(page);
});

async function openGoogleForm(page: Page, name: string): Promise<void> {
  await page.goto("/?tab=credentials");
  await page.getByRole("button", { name: /New Credential|Add Credential/ }).first().click();
  await page.getByLabel("Name").fill(name);
  const type = page.locator("#cred-type");
  await type.click();
  await type.fill("Google AI");
  await page.getByRole("option", { name: "Google AI", exact: true }).click();
}

/** Presses `button` and returns what the dialog sent, and the stored credential. */
async function save(
  page: Page,
  button: string,
): Promise<{ sent: CredentialRequest; id: string }> {
  const isSave = (request: Request): boolean =>
    ["POST", "PUT", "PATCH"].includes(request.method()) &&
    new URL(request.url()).pathname.startsWith("/api/credentials");
  const response = page.waitForResponse((candidate) => isSave(candidate.request()));
  await page.getByRole("button", { name: button, exact: true }).click();
  const answer = await response;
  expect(answer.ok(), await answer.text()).toBeTruthy();
  const { id } = (await answer.json()) as { id: string };
  return { sent: answer.request().postDataJSON() as CredentialRequest, id };
}

test("saves a Google Cloud project and changes its location without the key", async ({ page }) => {
  await openGoogleForm(page, `e2e-agent-platform-${Date.now()}`);
  const create = page.getByRole("button", { name: "Create", exact: true });
  await page.getByLabel("API Key").fill(KEY);
  await expect(page.locator("#cred-google-project")).toBeHidden();
  await expect(create).toBeEnabled();

  await page.locator("#cred-google-endpoint select").selectOption("agent_platform");
  await expect(create).toBeDisabled();
  await page.locator("#cred-google-project").fill("1058211821740");
  await expect(page.getByText("This is the project number.")).toBeVisible();
  await expect(create).toBeDisabled();
  await page.locator("#cred-google-project").fill("demo-project");
  await expect(create).toBeEnabled();

  const created = await save(page, "Create");
  try {
    expect(created.sent.config).toEqual({
      api_key: KEY,
      project_id: "demo-project",
      location: "global",
    });

    await page.getByTestId(`credential-card-${created.id}`).click();
    await expect(page.locator("#cred-google-endpoint select")).toHaveValue("agent_platform");
    await expect(page.locator("#cred-google-project")).toHaveValue("demo-project");
    await expect(page.getByLabel("API Key")).toHaveValue("");
    await page.locator("#cred-google-location select").selectOption("eu");
    const edited = await save(page, "Save Changes");
    expect(edited.sent.config).toEqual({
      api_key: "",
      project_id: "demo-project",
      location: "eu",
    });

    const models = await page.request.get(`/api/credentials/${created.id}/models`);
    await expectOk(models);
    const ids = ((await models.json()) as { id: string }[]).map((model) => model.id);
    expect(ids[0]).toBe("gemini-4-hydrogen");
    expect(ids).not.toContain("gemini-helium");
  } finally {
    await deleteCredential(page, created.id);
  }
});

test("a new AI Studio credential is saved with its key alone", async ({ page }) => {
  await openGoogleForm(page, `e2e-ai-studio-${Date.now()}`);
  await page.getByLabel("API Key").fill(KEY);

  const created = await save(page, "Create");

  await deleteCredential(page, created.id);
  expect(created.sent.config).toEqual({ api_key: KEY });
});

test("the LLM node lists Gemini Helium first and takes a typed model ID", async ({ page }) => {
  const created = await page.request.post("/api/credentials", {
    data: {
      name: `e2e-agent-platform-node-${Date.now()}`,
      type: "google",
      config: { api_key: KEY, project_id: "demo-project", location: "global" },
    },
  });
  await expectOk(created);
  const { id } = (await created.json()) as { id: string };
  const workflow = await createWorkflow(page, `Agent Platform ${Date.now()}`, [
    {
      id: "llm-node",
      type: "llm",
      position: { x: 100, y: 150 },
      data: { label: "LLM Node", credentialId: id, model: "" },
    },
  ]);

  try {
    await page.goto(`/workflows/${workflow.id}`);
    await expect(page.locator(".vue-flow__node")).toHaveCount(1);
    await page.getByRole("button", { name: "Properties", exact: true }).click();
    await page.locator('.vue-flow__node[data-id="llm-node"]').click();

    const model = page.getByPlaceholder("Select model...").first();
    await model.click();
    const options = page.getByRole("listbox").getByRole("option");
    await expect(options.first()).toHaveText("Gemini Helium");

    await options.first().click();
    await expect(page.locator("#llm-temperature")).toBeVisible();
    const effort = page.getByTestId("model-effort").locator("select");
    await expect(effort).toHaveValue("");
    await expect(effort.locator("option")).toHaveText([
      "Model default",
      "Low",
      "Medium",
      "High",
      "Extra high",
    ]);
    await effort.selectOption("high");
    await expect(page.locator("#llm-temperature")).toBeVisible();
    await expect(page.getByText("Gemini already keeps its reasoning")).toBeVisible();

    await model.click();
    const search = page.getByPlaceholder("Search models...").first();
    await search.fill("gemini-5-preview");
    await options.filter({ hasText: 'Use "gemini-5-preview"' }).click();

    const saved = page.waitForRequest(
      (request) =>
        request.method() === "PUT" &&
        new URL(request.url()).pathname === `/api/workflows/${workflow.id}`,
    );
    await page.getByRole("button", { name: "Save", exact: true }).click();
    const body = (await saved).postDataJSON() as {
      nodes: { data: { model: string; reasoningEffort?: string } }[];
    };
    expect(body.nodes[0].data.model).toBe("gemini-5-preview");
    expect(body.nodes[0].data.reasoningEffort).toBe("high");
    await expect(page.locator('input[role="combobox"]').first()).toHaveValue("gemini-5-preview");
  } finally {
    await deleteWorkflow(page, workflow.id);
    await deleteCredential(page, id);
  }
});
