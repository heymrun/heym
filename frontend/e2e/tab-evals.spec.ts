import { expect, test, type Page } from "@playwright/test";

import {
  acceptNextDialog,
  clearEvalSuites,
  deleteEvalSuite,
  prepareAuthenticatedPage,
} from "./support";

// These tests share one account's eval suites and assert on the global empty
// state, so they must not run concurrently with each other under --fully-parallel.
test.describe.configure({ mode: "serial" });

test.beforeEach(async ({ page }) => {
  await prepareAuthenticatedPage(page);
  await clearEvalSuites(page);
});

test("creates and deletes an eval suite", async ({ page }) => {
  await page.goto("/evals");
  await expect(page.getByText("Create a suite to get started")).toBeVisible();
  await page.getByRole("button", { name: "Prompt suite" }).click();
  await expect(page.getByTestId("eval-suite-name")).toHaveValue("New Eval Suite");

  await acceptNextDialog(
    page,
    () => page.getByTitle("Delete suite").click(),
    "Are you sure you want to delete this eval suite? This cannot be undone.",
  );
  await expect(page.getByText("Create a suite to get started")).toBeVisible();
});

test("edits the suite name and system prompt with autosave", async ({ page }) => {
  const newName = `E2E Suite ${Date.now()}`;
  const systemPrompt = "You are a helpful Playwright assistant.";

  await page.goto("/evals");
  const suiteResponsePromise = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      new URL(response.url()).pathname === "/api/evals/suites",
  );
  await page.getByRole("button", { name: "Prompt suite" }).click();
  const suite = (await (await suiteResponsePromise).json()) as { id: string };

  try {
    // Editing the name auto-saves via a PATCH to the suite.
    const namePatchPromise = page.waitForResponse(
      (response) =>
        response.request().method() === "PATCH" &&
        new URL(response.url()).pathname === `/api/evals/suites/${suite.id}`,
    );
    await page.getByTestId("eval-suite-name").fill(newName);
    await page.getByTestId("eval-suite-name").blur();
    expect((await namePatchPromise).ok()).toBeTruthy();

    // Editing the system prompt auto-saves via another PATCH.
    const promptPatchPromise = page.waitForResponse(
      (response) =>
        response.request().method() === "PATCH" &&
        new URL(response.url()).pathname === `/api/evals/suites/${suite.id}`,
    );
    await page.getByPlaceholder("Enter your system prompt...").fill(systemPrompt);
    await page.getByPlaceholder("Enter your system prompt...").blur();
    expect((await promptPatchPromise).ok()).toBeTruthy();

    // Reload selects the suite and shows the persisted name.
    await page.reload();
    await expect(page.getByTestId("eval-suite-name")).toHaveValue(newName);
  } finally {
    await deleteEvalSuite(page, suite.id);
  }
});

async function createPromptSuite(page: Page, name: string): Promise<string> {
  const response = await page.request.post("/api/evals/suites", { data: { name } });
  expect(response.ok()).toBeTruthy();
  return ((await response.json()) as { id: string }).id;
}

test("a selected suite shows its loading state, never the empty state", async ({ page }) => {
  const suiteId = await createPromptSuite(page, "QA Evals");
  let release = (): void => {};
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route(`**/api/evals/suites/${suiteId}`, async (route) => {
    if (route.request().method() === "GET") await held;
    await route.continue();
  });

  await page.goto(`/evals?suite=${suiteId}`);
  await expect(page.getByTestId("eval-suite-loading")).toBeVisible();
  await expect(page.getByText("Create a suite to get started")).toHaveCount(0);

  release();
  await expect(page.getByTestId("eval-suite-name")).toHaveValue("QA Evals");
});

test("a suite that fails to load offers a retry instead of the empty state", async ({ page }) => {
  const suiteId = await createPromptSuite(page, "QA Evals");
  let failing = true;
  await page.route(`**/api/evals/suites/${suiteId}`, async (route) => {
    if (failing && route.request().method() === "GET") {
      await route.fulfill({ status: 500, json: { detail: "boom" } });
      return;
    }
    await route.continue();
  });

  await page.goto(`/evals?suite=${suiteId}`);
  await expect(page.getByText("Could not load this suite.")).toBeVisible();
  await expect(page.getByText("Create a suite to get started")).toHaveCount(0);

  failing = false;
  await page.getByRole("button", { name: "Retry" }).click();
  await expect(page.getByTestId("eval-suite-name")).toHaveValue("QA Evals");
});

test("a slow answer for the previous suite does not replace the selected one", async ({ page }) => {
  const firstId = await createPromptSuite(page, "First suite");
  await createPromptSuite(page, "Second suite");
  let release = (): void => {};
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route(`**/api/evals/suites/${firstId}`, async (route) => {
    if (route.request().method() === "GET") await held;
    await route.continue();
  });

  await page.goto(`/evals?suite=${firstId}`);
  // The picker's options carry the suite type as a hint, so match the name's start.
  const picker = page.getByTestId("eval-suite-select").getByRole("combobox");
  await picker.click();
  await picker.fill("Second");
  await page.getByRole("option", { name: /^Second suite/ }).click();
  await expect(page.getByTestId("eval-suite-name")).toHaveValue("Second suite");

  const firstAnswer = page.waitForResponse((response) =>
    response.url().endsWith(`/api/evals/suites/${firstId}`),
  );
  release();
  await firstAnswer;
  await expect(page.getByTestId("eval-suite-name")).toHaveValue("Second suite");
});

interface FakeRunOptions {
  status?: string;
  temperature?: number;
}

function fakeRunListItem(
  runId: string,
  name: string,
  options: FakeRunOptions = {},
): Record<string, unknown> {
  const status = options.status ?? "completed";
  return {
    id: runId,
    name,
    models: ["model-a"],
    credential_id: null,
    temperature: options.temperature ?? 0.7,
    reasoning_effort: "medium",
    max_tokens: null,
    runs_per_test: 1,
    judge_credential_id: null,
    status,
    scoring_method: "exact_match",
    judge_model: null,
    created_at: new Date().toISOString(),
    completed_at: status === "running" ? null : new Date().toISOString(),
    pass_count: 1,
    total_count: 1,
  };
}

function fakeRun(
  suiteId: string,
  runId: string,
  name: string,
  options: FakeRunOptions = {},
): Record<string, unknown> {
  const status = options.status ?? "completed";
  return {
    id: runId,
    suite_id: suiteId,
    name,
    system_prompt_snapshot: "Snapshot prompt",
    models: ["model-a"],
    scoring_method: "exact_match",
    temperature: options.temperature ?? 0.7,
    reasoning_effort: "medium",
    max_tokens: null,
    runs_per_test: 1,
    credential_id: null,
    judge_credential_id: null,
    judge_model: null,
    status,
    created_at: new Date().toISOString(),
    completed_at: status === "running" ? null : new Date().toISOString(),
    results: [],
  };
}

async function stubSuiteRuns(page: Page, suiteId: string, runs: unknown[]): Promise<void> {
  await page.route(`**/api/evals/suites/${suiteId}/runs`, async (route) => {
    if (route.request().method() === "GET") {
      await route.fulfill({ json: runs });
      return;
    }
    await route.continue();
  });
}

async function stubRunDetail(page: Page, runId: string, run: unknown): Promise<void> {
  await page.route(`**/api/evals/runs/${runId}`, async (route) => {
    if (route.request().method() === "GET") {
      await route.fulfill({ json: run });
      return;
    }
    await route.continue();
  });
}

async function selectSuiteByName(page: Page, name: string): Promise<void> {
  const picker = page.getByTestId("eval-suite-select").getByRole("combobox");
  await picker.click();
  await picker.fill(name);
  await page.getByRole("option", { name: new RegExp(`^${name}`) }).click();
}

test("viewing a run then switching suite clears the history view", async ({ page }) => {
  const firstId = await createPromptSuite(page, "First suite");
  await createPromptSuite(page, "Second suite");
  await stubSuiteRuns(page, firstId, [fakeRunListItem("e2e-run-1", "Run one")]);
  await stubRunDetail(page, "e2e-run-1", fakeRun(firstId, "e2e-run-1", "Run one"));

  await page.goto(`/evals?suite=${firstId}`);
  await expect(page.getByTestId("eval-suite-name")).toHaveValue("First suite");
  await page.getByTestId("eval-results-history").click();
  await page.getByRole("listitem", { name: /Run one/ }).click();
  await expect(page.getByPlaceholder("Enter your system prompt...")).toBeDisabled();
  await expect(page.getByPlaceholder("Enter your system prompt...")).toHaveValue("Snapshot prompt");

  await selectSuiteByName(page, "Second suite");
  await expect(page.getByTestId("eval-suite-name")).toHaveValue("Second suite");
  await expect(page.getByPlaceholder("Enter your system prompt...")).toBeEnabled();
  await expect(page.getByPlaceholder("Enter your system prompt...")).toHaveValue("");
});

test("switching suite while a run is running does not carry the run over", async ({ page }) => {
  const firstId = await createPromptSuite(page, "First suite");
  await createPromptSuite(page, "Second suite");
  await stubSuiteRuns(page, firstId, [
    fakeRunListItem("e2e-run-running", "Running run", { status: "running" }),
  ]);
  await stubRunDetail(
    page,
    "e2e-run-running",
    fakeRun(firstId, "e2e-run-running", "Running run", { status: "running" }),
  );

  await page.goto(`/evals?suite=${firstId}`);
  await expect(page.getByTestId("eval-suite-name")).toHaveValue("First suite");
  await page.getByTestId("eval-results-history").click();
  await page.getByRole("listitem", { name: /Running run/ }).click();
  await expect(page.getByText("Run evals to see results here")).toHaveCount(0);

  await selectSuiteByName(page, "Second suite");
  await expect(page.getByTestId("eval-suite-name")).toHaveValue("Second suite");
  await expect(page.getByText("Run evals to see results here")).toBeVisible();
  await expect(page.getByPlaceholder("Enter your system prompt...")).toBeEnabled();
});

test("a slow run list does not leak the previous suite's run settings", async ({ page }) => {
  const firstId = await createPromptSuite(page, "First suite");
  const secondId = await createPromptSuite(page, "Second suite");
  await stubSuiteRuns(page, firstId, [
    fakeRunListItem("e2e-run-1", "Run one", { temperature: 1.9 }),
  ]);
  let releaseRuns = (): void => {};
  const runsHeld = new Promise<void>((resolve) => {
    releaseRuns = resolve;
  });
  await page.route(`**/api/evals/suites/${secondId}/runs`, async (route) => {
    if (route.request().method() === "GET") {
      await runsHeld;
      await route.continue();
      return;
    }
    await route.continue();
  });

  try {
    await page.goto(`/evals?suite=${firstId}`);
    await expect(page.getByText("Temperature: 1.9")).toBeVisible();

    await selectSuiteByName(page, "Second suite");
    await expect(page.getByTestId("eval-suite-name")).toHaveValue("Second suite");
    // The second suite's detail answered first while its run list is still
    // held: the panel must show defaults, not the first suite's run settings.
    await expect(page.getByText("Temperature: 0.7")).toBeVisible();

    releaseRuns();
    await expect(page.getByText("Temperature: 0.7")).toBeVisible();
  } finally {
    releaseRuns();
  }
});

test("editing then creating a new suite within 1s still saves to the old suite", async ({ page }) => {
  await page.goto("/evals");
  await page.getByRole("button", { name: "Prompt suite" }).click();
  await expect(page.getByTestId("eval-suite-name")).toHaveValue("New Eval Suite");
  const suites = (await (await page.request.get("/api/evals/suites")).json()) as { id: string }[];
  const oldId = suites[0].id;
  const promptPatchPromise = page.waitForResponse(
    (response) =>
      response.request().method() === "PATCH" &&
      new URL(response.url()).pathname === `/api/evals/suites/${oldId}`,
  );
  try {
    await page.getByPlaceholder("Enter your system prompt...").fill("Prompt saved on switch");
    await page.getByTestId("eval-new-suite").click();
    await page.getByTestId("eval-new-prompt-suite").click();
    await expect(page.getByTestId("eval-suite-name")).toHaveValue("New Eval Suite");
    expect((await promptPatchPromise).ok()).toBeTruthy();

    // The new suite starts empty; the old suite kept the edit.
    await expect(page.getByPlaceholder("Enter your system prompt...")).toHaveValue("");
    const oldSuite = (await (await page.request.get(`/api/evals/suites/${oldId}`)).json()) as {
      system_prompt: string;
    };
    expect(oldSuite.system_prompt).toBe("Prompt saved on switch");
  } finally {
    await clearEvalSuites(page);
  }
});

test("editing input and expected output on the same row saves both", async ({ page }) => {
  const suiteId = await createPromptSuite(page, "TC suite");
  const tcResponse = await page.request.post(`/api/evals/suites/${suiteId}/test-cases`, {
    data: { input: "", expected_output: "", input_mode: "text", expected_mode: "text" },
  });
  expect(tcResponse.ok()).toBeTruthy();
  const tc = (await tcResponse.json()) as { id: string };
  const patchForField = (field: string) =>
    page.waitForResponse((response) => {
      if (
        response.request().method() !== "PATCH" ||
        new URL(response.url()).pathname !== `/api/evals/suites/${suiteId}/test-cases/${tc.id}`
      )
        return false;
      const body = JSON.parse(response.request().postData() ?? "{}") as Record<string, unknown>;
      return field in body;
    });

  await page.goto(`/evals?suite=${suiteId}`);
  const inputPatch = patchForField("input");
  const expectedPatch = patchForField("expected_output");
  await page.getByPlaceholder("Input...").fill("hello input");
  await page.getByPlaceholder("Expected...").fill("hello expected");
  expect((await inputPatch).ok()).toBeTruthy();
  // The input save landing must not erase the expected text still being typed.
  await expect(page.getByPlaceholder("Expected...")).toHaveValue("hello expected");
  expect((await expectedPatch).ok()).toBeTruthy();
  await expect(page.getByPlaceholder("Input...")).toHaveValue("hello input");

  const saved = (await (await page.request.get(`/api/evals/suites/${suiteId}`)).json()) as {
    test_cases: { id: string; input: string; expected_output: string }[];
  };
  const row = saved.test_cases.find((t) => t.id === tc.id);
  expect(row?.input).toBe("hello input");
  expect(row?.expected_output).toBe("hello expected");
});

test("renaming then quickly switching suite updates the suite list", async ({ page }) => {
  const firstId = await createPromptSuite(page, "First suite");
  await createPromptSuite(page, "Second suite");
  await page.goto(`/evals?suite=${firstId}`);
  await expect(page.getByTestId("eval-suite-name")).toHaveValue("First suite");
  const renamePatch = page.waitForResponse(
    (response) =>
      response.request().method() === "PATCH" &&
      new URL(response.url()).pathname === `/api/evals/suites/${firstId}`,
  );
  await page.getByTestId("eval-suite-name").fill("Renamed suite");
  await selectSuiteByName(page, "Second suite");
  await expect(page.getByTestId("eval-suite-name")).toHaveValue("Second suite");
  expect((await renamePatch).ok()).toBeTruthy();
  // The picker list shows the renamed first suite.
  const picker = page.getByTestId("eval-suite-select").getByRole("combobox");
  await picker.click();
  await picker.fill("Renamed");
  await expect(page.getByRole("option", { name: /^Renamed suite/ })).toBeVisible();
});

test("a new prompt suite keeps the previous suite's run settings", async ({ page }) => {
  const suiteId = await createPromptSuite(page, "Settings suite");
  try {
    await page.goto(`/evals?suite=${suiteId}`);
    await expect(page.getByTestId("eval-suite-name")).toHaveValue("Settings suite");
    await page.getByTestId("eval-temperature").fill("1.5");
    await page.getByTestId("eval-runs-per-test").fill("3");
    await expect(page.getByText("Temperature: 1.5")).toBeVisible();

    await page.getByTestId("eval-new-suite").click();
    await page.getByTestId("eval-new-prompt-suite").click();
    await expect(page.getByTestId("eval-suite-name")).toHaveValue("New Eval Suite");
    await expect(page.getByText("Temperature: 1.5")).toBeVisible();
    await expect(page.getByTestId("eval-runs-per-test")).toHaveValue("3");
  } finally {
    await clearEvalSuites(page);
  }
});
