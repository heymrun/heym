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

async function pickSuite(page: Page, name: string): Promise<void> {
  const picker = page.getByTestId("eval-suite-select").getByRole("combobox");
  await picker.click();
  await picker.fill(name);
  await page.getByRole("option", { name: new RegExp(`^${name}`) }).click();
}

test("viewing a past run then switching suites clears history view on the next suite", async ({ page }) => {
  const suiteA = await createPromptSuite(page, "History A");
  const suiteBRes = await page.request.post("/api/evals/suites", {
    data: { name: "Editor B", system_prompt: "Prompt for B" },
  });
  expect(suiteBRes.ok()).toBeTruthy();
  const suiteB = ((await suiteBRes.json()) as { id: string }).id;

  const runId = "00000000-0000-4000-8000-000000000101";
  await page.route(`**/api/evals/suites/${suiteA}/runs`, (route) =>
    route.fulfill({
      json: [
        {
          id: runId,
          name: "Run A — 1/1",
          models: ["gpt-4o"],
          credential_id: null,
          temperature: 0.2,
          reasoning_effort: "high",
          runs_per_test: 3,
          status: "completed",
          scoring_method: "exact_match",
          created_at: "2026-12-01T00:00:00Z",
          completed_at: "2026-12-01T00:01:00Z",
          pass_count: 1,
          total_count: 1,
        },
      ],
    }),
  );
  await page.route(`**/api/evals/runs/${runId}`, (route) =>
    route.fulfill({
      json: {
        id: runId,
        suite_id: suiteA,
        name: "Run A — 1/1",
        system_prompt_snapshot: "Snapshot from Suite A",
        models: ["gpt-4o"],
        scoring_method: "exact_match",
        temperature: 0.2,
        reasoning_effort: "high",
        max_tokens: null,
        runs_per_test: 3,
        credential_id: null,
        status: "completed",
        created_at: "2026-12-01T00:00:00Z",
        completed_at: "2026-12-01T00:01:00Z",
        results: [],
      },
    }),
  );

  await page.goto(`/evals?suite=${suiteA}`);
  await page.locator("main").getByRole("button", { name: "History", exact: true }).click();
  await page.getByText("Run A — 1/1").click();
  await expect(page.getByPlaceholder("Enter your system prompt...")).toHaveValue("Snapshot from Suite A");
  await expect(page.getByPlaceholder("Enter your system prompt...")).toBeDisabled();

  await pickSuite(page, "Editor B");
  await expect(page.getByTestId("eval-suite-name")).toHaveValue("Editor B");
  await expect(page.getByPlaceholder("Enter your system prompt...")).toHaveValue("Prompt for B");
  await expect(page.getByPlaceholder("Enter your system prompt...")).toBeEnabled();
  await expect(page.getByText("Run A — 1/1")).toHaveCount(0);
  void suiteB;
});

test("switching suites while a run is running clears running state and ignores late poll results", async ({ page }) => {
  const suiteA = await createPromptSuite(page, "Running A");
  const suiteB = await createPromptSuite(page, "Idle B");
  const tcRes = await page.request.post(`/api/evals/suites/${suiteA}/test-cases`, {
    data: { input: "hi", expected_output: "hello", input_mode: "text", expected_mode: "text" },
  });
  expect(tcRes.ok()).toBeTruthy();

  const credId = "00000000-0000-4000-8000-000000000201";
  await page.route("**/api/credentials/llm", (route) =>
    route.fulfill({ json: [{ id: credId, name: "Mock OpenAI", type: "openai" }] }),
  );
  await page.route(`**/api/credentials/${credId}/models`, (route) =>
    route.fulfill({ json: [{ id: "gpt-4o", name: "GPT-4o" }] }),
  );

  let releasePoll!: () => void;
  const holdPoll = new Promise<void>((resolve) => {
    releasePoll = resolve;
  });
  const runningId = "00000000-0000-4000-8000-000000000202";
  await page.route(`**/api/evals/suites/${suiteA}/run`, (route) =>
    route.fulfill({
      json: {
        id: runningId,
        suite_id: suiteA,
        name: "Running A",
        system_prompt_snapshot: "",
        models: ["gpt-4o"],
        scoring_method: "exact_match",
        temperature: 0.7,
        reasoning_effort: "medium",
        max_tokens: null,
        runs_per_test: 1,
        credential_id: credId,
        status: "running",
        created_at: "2026-12-01T00:00:00Z",
        completed_at: null,
        results: [],
      },
    }),
  );
  await page.route(`**/api/evals/runs/${runningId}`, async (route) => {
    await holdPoll;
    await route.fulfill({
      json: {
        id: runningId,
        suite_id: suiteA,
        name: "Running A",
        system_prompt_snapshot: "Leaked A",
        models: ["gpt-4o"],
        scoring_method: "exact_match",
        temperature: 0.2,
        reasoning_effort: "high",
        max_tokens: null,
        runs_per_test: 1,
        credential_id: credId,
        status: "completed",
        created_at: "2026-12-01T00:00:00Z",
        completed_at: "2026-12-01T00:01:00Z",
        results: [],
      },
    });
  });

  await page.goto(`/evals?suite=${suiteA}`);
  await page.getByRole("button", { name: "Select models" }).click();
  await page.getByLabel("GPT-4o").check();
  await page.getByRole("button", { name: "Run Evals" }).click();
  await expect(page.getByRole("button", { name: "Add Row" })).toBeDisabled();

  await pickSuite(page, "Idle B");
  await expect(page.getByTestId("eval-suite-name")).toHaveValue("Idle B");
  await expect(page.getByRole("button", { name: "Add Row" })).toBeEnabled();

  releasePoll();
  await expect(page.getByPlaceholder("Enter your system prompt...")).toHaveValue("");
  void suiteB;
});

test("a slow /runs response on the new suite does not leak the previous suite's run settings", async ({ page }) => {
  const suiteA = await createPromptSuite(page, "Suite With Run");
  const suiteB = await createPromptSuite(page, "Suite No Runs");
  const credId = "00000000-0000-4000-8000-000000000301";
  await page.route("**/api/credentials/llm", (route) =>
    route.fulfill({ json: [{ id: credId, name: "Mock OpenAI", type: "openai" }] }),
  );
  await page.route(`**/api/credentials/${credId}/models`, (route) =>
    route.fulfill({ json: [{ id: "model-a", name: "Model A" }] }),
  );
  await page.route(`**/api/evals/suites/${suiteA}/runs`, (route) =>
    route.fulfill({
      json: [
        {
          id: "00000000-0000-4000-8000-000000000302",
          name: "Run 1",
          models: ["model-a"],
          credential_id: credId,
          temperature: 0.2,
          reasoning_effort: "high",
          runs_per_test: 4,
          status: "completed",
          scoring_method: "exact_match",
          created_at: "2026-12-01T00:00:00Z",
          completed_at: "2026-12-01T00:01:00Z",
          pass_count: 1,
          total_count: 1,
        },
      ],
    }),
  );
  await page.route(`**/api/evals/suites/${suiteB}/runs`, async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 600));
    await route.fulfill({ json: [] });
  });

  await page.goto(`/evals?suite=${suiteA}`);
  await expect(page.getByText("Temperature: 0.2")).toBeVisible();
  await expect(page.getByText("1 selected")).toBeVisible();
  await expect(page.locator('input[type="number"][max="20"]')).toHaveValue("4");

  const slowRunsResponse = page.waitForResponse((res) =>
    res.url().endsWith(`/api/evals/suites/${suiteB}/runs`),
  );
  await pickSuite(page, "Suite No Runs");
  await expect(page.getByTestId("eval-suite-name")).toHaveValue("Suite No Runs");
  await expect(page.getByText("Temperature: 0.7")).toBeVisible();
  await expect(page.locator('input[type="number"][max="20"]')).toHaveValue("1");
  await expect(page.getByRole("button", { name: "Select models" })).toBeVisible();

  await slowRunsResponse;
  await expect(page.getByText("Temperature: 0.7")).toBeVisible();
  await expect(page.locator('input[type="number"][max="20"]')).toHaveValue("1");
  await expect(page.getByRole("button", { name: "Select models" })).toBeVisible();
});

test("the floating button asks which suite to create, for prompt and agent suites", async ({ page }) => {
  const suiteA = await createPromptSuite(page, "First Suite");
  await page.goto(`/evals?suite=${suiteA}`);

  const newSuite = page.getByRole("button", { name: "New suite", exact: true });
  const question = page.getByText("What do you want to create?");
  await expect(newSuite).toHaveCount(1);
  await expect(question).toBeHidden();

  // Nothing is created before a choice is made.
  await newSuite.click();
  await expect(question).toBeVisible();
  await expect(page.getByTestId("eval-new-prompt-suite")).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(question).toBeHidden();
  await expect(newSuite).toBeFocused();

  await newSuite.click();
  await page.getByRole("heading", { name: "Test Cases" }).click();
  await expect(question).toBeHidden();

  // The agent setup has its own Next and Create buttons, so the floating one steps aside.
  await newSuite.click();
  await page.getByTestId("eval-new-agent-suite").click();
  await expect(page).toHaveURL(/new=agent/);
  await expect(newSuite).toHaveCount(0);
  await page.getByTestId("agent-suite-cancel").click();

  await newSuite.click();
  await page.getByTestId("eval-new-prompt-suite").click();
  await expect(question).toBeHidden();
  await expect(page.getByTestId("eval-suite-name")).toHaveValue("New Eval Suite");
});

test("editing prompt then clicking New Suite within 1s saves to the original suite", async ({ page }) => {
  const suiteA = await createPromptSuite(page, "Original Suite");
  await page.goto(`/evals?suite=${suiteA}`);

  const patchPromise = page.waitForResponse(
    (res) =>
      res.request().method() === "PATCH" &&
      new URL(res.url()).pathname === `/api/evals/suites/${suiteA}`,
  );
  const createPromise = page.waitForResponse(
    (res) =>
      res.request().method() === "POST" &&
      new URL(res.url()).pathname === "/api/evals/suites",
  );

  await page.getByPlaceholder("Enter your system prompt...").fill("Draft prompt for A");
  await page.getByTestId("eval-new-suite").click();
  await page.getByTestId("eval-new-prompt-suite").click();

  const patchRes = await patchPromise;
  expect(patchRes.ok()).toBeTruthy();
  expect(patchRes.request().postDataJSON()).toEqual({ system_prompt: "Draft prompt for A" });
  const created = (await (await createPromise).json()) as { id: string };
  expect(created.id).not.toBe(suiteA);
  await expect(page.getByPlaceholder("Enter your system prompt...")).toHaveValue("");

  await pickSuite(page, "Original Suite");
  await expect(page.getByPlaceholder("Enter your system prompt...")).toHaveValue("Draft prompt for A");
});

test("rename then quick switch updates the suite picker without reload", async ({ page }) => {
  const suiteA = await createPromptSuite(page, "Alpha Suite");
  await createPromptSuite(page, "Beta Suite");

  await page.goto(`/evals?suite=${suiteA}`);
  const renamePatch = page.waitForResponse(
    (res) =>
      res.request().method() === "PATCH" &&
      new URL(res.url()).pathname === `/api/evals/suites/${suiteA}`,
  );

  await page.getByTestId("eval-suite-name").fill("Alpha Renamed");
  await pickSuite(page, "Beta Suite");
  await expect(page.getByTestId("eval-suite-name")).toHaveValue("Beta Suite");

  expect((await renamePatch).ok()).toBeTruthy();
  const picker = page.getByTestId("eval-suite-select").getByRole("combobox");
  await picker.click();
  await picker.fill("Alpha Renamed");
  await expect(page.getByRole("option", { name: /^Alpha Renamed/ })).toBeVisible();
});

test("concurrent test case input/expected edits and prompt re-renders preserve typed text", async ({ page }) => {
  const suiteA = await createPromptSuite(page, "Cell Edit Suite");
  const tcRes = await page.request.post(`/api/evals/suites/${suiteA}/test-cases`, {
    data: { input: "", expected_output: "", input_mode: "text", expected_mode: "text" },
  });
  expect(tcRes.ok()).toBeTruthy();

  await page.goto(`/evals?suite=${suiteA}`);
  const promptInput = page.getByPlaceholder("Enter your system prompt...");
  const inputBox = page.getByPlaceholder("Input...").first();
  const expectedBox = page.getByPlaceholder("Expected...").first();

  const promptPatch = page.waitForResponse(
    (res) =>
      res.request().method() === "PATCH" &&
      new URL(res.url()).pathname === `/api/evals/suites/${suiteA}`,
  );
  const savedFields = new Set<string>();
  const bothSaved = new Promise<void>((resolve) => {
    page.on("response", (res) => {
      if (
        res.request().method() === "PATCH" &&
        new URL(res.url()).pathname.includes(`/api/evals/suites/${suiteA}/test-cases/`)
      ) {
        const body = res.request().postDataJSON() as Record<string, string>;
        if ("input" in body) savedFields.add("input");
        if ("expected_output" in body) savedFields.add("expected_output");
        if (savedFields.has("input") && savedFields.has("expected_output")) resolve();
      }
    });
  });

  await promptInput.fill("Prompt triggers re-render");
  await page.waitForTimeout(400);
  await inputBox.fill("Full typed input");
  await expectedBox.fill("Full typed expected");

  // Wait for prompt save to land while test case inputs are still pending/saving
  expect((await promptPatch).ok()).toBeTruthy();
  await expect(inputBox).toHaveValue("Full typed input");
  await expect(expectedBox).toHaveValue("Full typed expected");

  await bothSaved;
  await page.reload();
  await expect(page.getByPlaceholder("Input...").first()).toHaveValue("Full typed input");
  await expect(page.getByPlaceholder("Expected...").first()).toHaveValue("Full typed expected");
});

test("New Suite > Prompt suite carries over credential, models, scoring, judge, temperature, effort, and runs", async ({ page }) => {
  const suiteA = await createPromptSuite(page, "Source Suite");
  const credId = "00000000-0000-4000-8000-000000000401";
  const judgeCredId = "00000000-0000-4000-8000-000000000402";
  await page.route("**/api/credentials/llm", (route) =>
    route.fulfill({
      json: [
        { id: credId, name: "Primary LLM", type: "openai" },
        { id: judgeCredId, name: "Judge LLM", type: "openai" },
      ],
    }),
  );
  await page.route("**/api/credentials/decision", (route) => route.fulfill({ json: [] }));
  await page.route(`**/api/credentials/${credId}/models`, (route) =>
    route.fulfill({
      json: [
        { id: "gpt-4o", name: "GPT-4o" },
        { id: "gpt-4o-mini", name: "GPT-4o mini" },
      ],
    }),
  );

  await page.goto(`/evals?suite=${suiteA}`);
  await page.getByRole("button", { name: "Select models" }).click();
  await page.getByRole("checkbox", { name: "GPT-4o", exact: true }).check();
  await page.getByRole("button", { name: "1 selected" }).click();

  const effortSelect = page.locator("select", { has: page.locator('option[value="xhigh"]') });
  const scoringSelect = page.locator("select", { has: page.locator('option[value="llm_judge"]') });

  await page.locator('input[type="range"]').fill("0.3");
  await effortSelect.selectOption("high");
  await page.locator('input[type="number"][max="20"]').fill("4");

  await page.getByTestId("eval-new-suite").click();
  await page.getByTestId("eval-new-prompt-suite").click();
  await expect(page.getByTestId("eval-suite-name")).toHaveValue("New Eval Suite");
  await expect(page.getByText("1 selected")).toBeVisible();
  await expect(page.getByText("Temperature: 0.3")).toBeVisible();
  await expect(effortSelect).toHaveValue("high");
  await expect(page.locator('input[type="number"][max="20"]')).toHaveValue("4");

  // Also carry over LLM-as-Judge and judge credential/model
  await scoringSelect.selectOption("llm_judge");
  await page.getByTestId("eval-judge-credential").locator("select").selectOption(judgeCredId);
  await page.getByTestId("eval-judge-model").fill("gpt-4o-mini");

  await page.getByTestId("eval-new-suite").click();
  await page.getByTestId("eval-new-prompt-suite").click();
  await expect(scoringSelect).toHaveValue("llm_judge");
  await expect(page.getByTestId("eval-judge-credential").locator("select")).toHaveValue(judgeCredId);
  await expect(page.getByTestId("eval-judge-model")).toHaveValue("gpt-4o-mini");
  await expect(page.getByText("1 selected")).toBeVisible();
  await expect(page.locator('input[type="number"][max="20"]')).toHaveValue("4");
});

test("imports history once across empty and overlapping pages and a partial retry", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const suiteId = await createPromptSuite(page, "History import");
  const source = {
    workflow_id: "wf", workflow_name: "History workflow",
    node_id: "agent", node_type: "agent", node_label: "Support",
  };
  const items = Array.from({ length: 6 }, (_, i) => ({
    ...source, execution_id: `run-${i}`, trace_id: `trace-${i}`,
    started_at: "2026-12-01T00:00:00Z", model: "demo", used_tools: true,
    input: `Question ${i}`, expected_output: `Answer ${i}`,
  }));
  await page.route("**/api/evals/history-sources", (route) => route.fulfill({ json: [source] }));
  let release!: () => void;
  const pending = new Promise<void>((resolve) => { release = resolve; });
  let first = true;
  await page.route("**/api/evals/history-preview?*", async (route) => {
    const offset = Number(new URL(route.request().url()).searchParams.get("offset"));
    if (first) {
      first = false;
      await pending;
    }
    await route.fulfill({ json: {
      offset, limit: 20, skipped_count: offset ? 0 : 2, has_more: offset < 40,
      items: offset === 0 ? [] : offset === 20 ? items.slice(0, 5) : items.slice(4),
    } });
  });
  const attempts: string[] = [];
  await page.route(`**/api/evals/suites/${suiteId}/test-cases`, async (route) => {
    attempts.push(route.request().postDataJSON().input);
    if (attempts.length === 2) await route.fulfill({ status: 409, json: { detail: "Try again" } });
    else await route.continue();
  });

  try {
    await page.goto(`/evals?suite=${suiteId}`);
    const open = page.getByTestId("import-from-history-btn");
    const choose = async (): Promise<void> => {
      await page.getByPlaceholder("Select workflow", { exact: true }).click();
      await page.getByText("History workflow", { exact: true }).click();
    };
    await open.click();
    await choose();
    await expect(page.getByText("Loading recent executions...")).toBeVisible();
    const cancel = page.getByRole("button", { name: "Cancel", exact: true });
    await cancel.click();
    await open.click();
    await expect(page.getByText("Loading recent executions...")).toHaveCount(0);
    release();
    await choose();
    const more = page.getByRole("button", { name: "Load more" });
    await expect(page.getByText(/2 node attempts skipped/)).toBeVisible();
    await more.click();
    await page.getByText("Select all (5)").click();
    const confirm = page.getByTestId("import-history-confirm");
    await expect(cancel).toBeInViewport({ ratio: 1 });
    await expect(confirm).toBeInViewport({ ratio: 1 });
    await more.click();
    await page.getByText("Select all (6)").click();
    await expect(cancel).toBeInViewport({ ratio: 1 });
    await expect(confirm).toBeInViewport({ ratio: 1 });
    await confirm.click();
    await expect(page.getByText("Imported 1 of 6. Try again")).toBeVisible();
    await expect(confirm).toHaveText("Import (5)");
    await confirm.click();
    await expect(confirm).toBeHidden();
    expect(attempts).toEqual([
      items[0].input, items[1].input,
      ...items.slice(1).map((item) => item.input),
    ]);
    const suite = await (await page.request.get(`/api/evals/suites/${suiteId}`)).json();
    expect(suite.test_cases).toHaveLength(items.length);
    for (const item of items) {
      expect(suite.test_cases).toContainEqual(expect.objectContaining({
        input: item.input, expected_output: item.expected_output,
      }));
    }
  } finally {
    release();
    await deleteEvalSuite(page, suiteId);
  }
});
