import { expect, request, test, type Page } from "@playwright/test";

import { heymClientHeaders } from "../src/constants/httpIdentity";
import { E2E_ADMIN } from "./auth-fixtures";
import {
  acceptNextDialog,
  createWorkflow,
  deleteWorkflow,
  E2E_USER,
  expectOk,
  prepareAuthenticatedPage,
  welcomeTourDoneKey,
} from "./support";

async function signInAsAdmin(page: Page): Promise<void> {
  await expectOk(await page.request.post("/api/auth/login", { data: E2E_ADMIN }));
  await page.addInitScript((key) => localStorage.setItem(key, "1"), await welcomeTourDoneKey(page.request));
}

/** Other people's workflows sit under Heym Users, collapsed until these folders are opened. */
async function openAnotherUsersWorkflow(page: Page, workflowId: string): Promise<void> {
  await page.getByTestId("workflow-folder-header-heym-users").click();
  await page.getByTestId(`workflow-folder-header-heym-user:${E2E_USER.email.toLowerCase()}`).click();
  await page.getByTestId(`workflow-card-${workflowId}`).click();
}

test("instance admin opens, pauses, resumes, and deletes another user's workflow", async ({ page, baseURL }) => {
  await prepareAuthenticatedPage(page);
  await page.setViewportSize({ width: 1600, height: 1000 });
  const workflow = await createWorkflow(page, `Employee workflow ${Date.now()}`, [
    { id: "cron", type: "cron", position: { x: 0, y: 0 }, data: { label: "cron", cronExpression: "0 0 1 1 *", active: true } },
    { id: "wait", type: "wait", position: { x: 200, y: 0 }, data: { label: "wait", duration: 8000, active: true } },
    { id: "disabled-cron", type: "cron", position: { x: 0, y: 200 }, data: { label: "disabledCron", cronExpression: "0 1 1 1 *", active: false } },
  ], [{ id: "edge", source: "cron", target: "wait" }]);

  // The normal owner does not gain admin controls or admin-only endpoints.
  await page.goto("/");
  await page.getByTestId(`workflow-card-${workflow.id}`).click();
  await expect(page.getByTestId("workflow-admin-controls")).toHaveCount(0);
  expect((await page.request.post(`/api/workflows/${workflow.id}/pause-triggers`)).status()).toBe(403);
  expect((await page.request.post(`/api/workflows/${workflow.id}/resume-triggers`)).status()).toBe(403);

  const owner = await request.newContext({ baseURL, storageState: await page.context().storageState() });
  const stranger = await request.newContext({ baseURL });
  const strangerEmail = `stranger-${Date.now()}@heym.example.com`;
  await expectOk(await stranger.post("/api/auth/register", {
    data: { email: strangerEmail, password: "Playwright123", name: "Unrelated user" },
  }));
  expect((await stranger.get(`/api/workflows/${workflow.id}`)).status()).toBe(404);
  expect((await stranger.delete(`/api/workflows/${workflow.id}`)).status()).toBe(404);
  await stranger.dispose();

  await signInAsAdmin(page);

  try {
    const detail = await page.request.get(`/api/workflows/${workflow.id}`);
    await expectOk(detail);
    expect((await detail.json()).permission).toBe("write");
    await page.goto("/");
    await openAnotherUsersWorkflow(page, workflow.id);
    const controls = page.getByTestId("workflow-admin-controls");
    await expect(controls).toContainText(E2E_USER.email);
    await expect(controls.getByRole("button", { name: "Stop runs" })).toHaveCount(0);

    const schedules = await page.request.get("/api/schedules", {
      params: { start: "2026-12-31T00:00:00Z", end: "2027-01-02T00:00:00Z", include_shared: true },
    });
    await expectOk(schedules);
    expect((await schedules.json()).events.some((event: { workflow_id: string }) => event.workflow_id === workflow.id)).toBe(true);

    // Start a long run as the owner; deleting from another session must wait for it.
    const execution = owner.post(`/api/workflows/${workflow.id}/execute`, {
      data: { inputs: {} },
      headers: heymClientHeaders,
    });
    await expect.poll(async () => {
      const response = await page.request.get("/api/workflows/executions/active");
      return (await response.json()).some((run: { workflow_id: string }) => run.workflow_id === workflow.id);
    }).toBe(true);
    expect((await page.request.delete(`/api/workflows/${workflow.id}`)).status()).toBe(409);

    await acceptNextDialog(page, () => page.getByTestId("workflow-admin-pause").click(), /Pause automatic triggers/);
    await expect(page.getByTestId("workflow-admin-resume")).toBeVisible();
    await expect(page.getByTestId("workflow-admin-pause")).toHaveCount(0);
    await page.reload();
    await openAnotherUsersWorkflow(page, workflow.id);
    await expect(page.getByTestId("workflow-admin-resume")).toBeVisible();
    const paused = await page.request.get("/api/schedules", {
      params: { start: "2026-12-31T00:00:00Z", end: "2027-01-02T00:00:00Z", include_shared: true },
    });
    expect((await paused.json()).events.some((event: { workflow_id: string }) => event.workflow_id === workflow.id)).toBe(false);

    await acceptNextDialog(page, () => page.getByTestId("workflow-admin-resume").click(), /Resume automatic triggers/);
    await expect(page.getByTestId("workflow-admin-pause")).toBeVisible();
    const resumed = await page.request.get(`/api/workflows/${workflow.id}`);
    const resumedNodes = (await resumed.json()).nodes as { id: string; data: { active: boolean } }[];
    expect(resumedNodes.find((node) => node.id === "cron")?.data.active).toBe(true);
    expect(resumedNodes.find((node) => node.id === "disabled-cron")?.data.active).toBe(false);
    const resumedSchedules = await page.request.get("/api/schedules", {
      params: { start: "2026-12-31T00:00:00Z", end: "2027-01-02T00:00:00Z", include_shared: true },
    });
    expect((await resumedSchedules.json()).events.filter((event: { workflow_id: string }) => event.workflow_id === workflow.id)).toHaveLength(1);
    await acceptNextDialog(page, () => page.getByTestId("workflow-admin-pause").click(), /Pause automatic triggers/);
    await expect(page.getByTestId("workflow-admin-resume")).toBeVisible();
    const runResponse = await execution;
    await expectOk(runResponse);
    await expect.poll(async () => {
      const response = await owner.get(`/api/workflows/${workflow.id}/history`);
      return (await response.json()).items[0]?.status;
    }, { timeout: 15_000 }).toBe("success");
    // The worker's registry cleanup is asynchronous.
    await expect.poll(async () => (await page.request.delete(`/api/workflows/${workflow.id}`)).status(), { timeout: 15_000 }).toBe(204);
    expect((await owner.get(`/api/workflows/${workflow.id}`)).status()).toBe(404);
  } finally {
    await owner.delete(`/api/workflows/${workflow.id}`);
    await owner.dispose();
  }
});

test("admin trigger controls appear only when the workflow contains a Cron node", async ({ page }) => {
  await prepareAuthenticatedPage(page);
  await page.setViewportSize({ width: 1600, height: 1000 });
  await signInAsAdmin(page);

  const scenarios = [
    { label: "Manual workflow", type: "textInput", active: true },
    { label: "Listening workflow", type: "heymTrigger", active: true },
    { label: "Paused event workflow", type: "heymTrigger", active: false },
  ];
  const workflows = [];
  const cronWorkflow = await createWorkflow(page, `Paused Cron ${Date.now()}`, [
    { id: "input", type: "textInput", position: { x: 0, y: 0 }, data: { label: "Manual entry" } },
    { id: "cron", type: "cron", position: { x: 0, y: 200 }, data: { label: "Paused schedule", cronExpression: "0 0 1 1 *", active: false } },
  ]);

  try {
    for (const scenario of scenarios) {
      const workflow = await createWorkflow(page, `${scenario.label} ${Date.now()}`, [
        { id: "entry", type: scenario.type, position: { x: 0, y: 0 }, data: { label: scenario.label, active: scenario.active } },
      ]);
      workflows.push({ ...workflow, label: scenario.label });
    }

    await page.goto("/");
    await page.getByTestId(`workflow-card-${cronWorkflow.id}`).click();
    await expect(page.getByTestId("workflow-admin-resume")).toBeVisible();

    // The previous selection's Cron must not expose controls while the next detail loads.
    let releaseDetail = (): void => {};
    const detailGate = new Promise<void>((resolve) => { releaseDetail = resolve; });
    await page.route(`**/api/workflows/${workflows[0].id}`, async (route) => {
      await detailGate;
      await route.continue();
    }, { times: 1 });
    try {
      await page.getByTestId(`workflow-card-${workflows[0].id}`).click();
      await expect(page.getByTestId("workflow-preview-title")).toHaveText(workflows[0].name);
      await expect(page.getByTestId("workflow-admin-pause")).toHaveCount(0);
      await expect(page.getByTestId("workflow-admin-resume")).toHaveCount(0);
    } finally {
      releaseDetail();
    }

    for (const workflow of workflows) {
      await page.getByTestId(`workflow-card-${workflow.id}`).click();
      await expect(page.getByTestId("workflow-preview-step-1")).toContainText(workflow.label);
      await expect(page.getByTestId("workflow-admin-controls")).toBeVisible();
      await expect(page.getByTestId("workflow-admin-pause")).toHaveCount(0);
      await expect(page.getByTestId("workflow-admin-resume")).toHaveCount(0);
    }
  } finally {
    for (const workflow of [cronWorkflow, ...workflows]) {
      await page.request.delete(`/api/workflows/${workflow.id}`);
    }
  }
});

test("Only mine leaves the admin's own workflows in the list and in the search", async ({ page }) => {
  await prepareAuthenticatedPage(page);
  const stamp = Date.now();
  const nodes = [{ id: "n1", type: "textInput", position: { x: 0, y: 0 }, data: { label: "start" } }];
  const theirs = await createWorkflow(page, `Owner filter theirs ${stamp}`, nodes);
  const filed = await createWorkflow(page, `Owner filter filed ${stamp}`, nodes);
  // Only a shared workflow can be filed into the admin's own folder.
  await expectOk(await page.request.post(`/api/workflows/${filed.id}/shares`, { data: { email: E2E_ADMIN.email } }));

  await signInAsAdmin(page);
  const mine = await createWorkflow(page, `Owner filter mine ${stamp}`, nodes);
  const folderIds: string[] = [];
  for (const name of ["Their work", "Empty"]) {
    const response = await page.request.post("/api/folders", { data: { name: `${name} ${stamp}` } });
    await expectOk(response);
    folderIds.push((await response.json()).id);
  }
  const [theirWorkFolder, emptyFolder] = folderIds;

  try {
    // Folder contents do not say who owns a workflow, so a filed one is the case to watch.
    await expectOk(await page.request.put(`/api/folders/${theirWorkFolder}/workflows/${filed.id}`));

    await page.goto("/");
    const chip = page.getByTestId("workflow-owner-filter");
    const everyone = page.getByTestId("workflow-folder-header-heym-users");
    await expect(everyone).toBeVisible();
    await expect(chip).toHaveAttribute("aria-pressed", "false");

    await chip.click();
    await expect(chip).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByTestId(`workflow-card-${mine.id}`)).toBeVisible();
    await expect(everyone).toBeHidden();
    await expect(page.getByTestId(`workflow-folder-header-${theirWorkFolder}`)).toBeHidden();
    await expect(page.getByTestId(`workflow-folder-header-${emptyFolder}`)).toBeVisible();

    await chip.click();
    await page.keyboard.press("ControlOrMeta+f");
    await page.keyboard.type("Owner filter");
    await expect(page.getByTestId(`workflow-card-${theirs.id}`)).toBeVisible();
    await expect(page.getByTestId(`workflow-card-${filed.id}`)).toBeVisible();

    // The click keeps the focus in the search field, so the query can go on.
    await chip.click();
    await expect(page.getByTestId(`workflow-card-${theirs.id}`)).toBeHidden();
    await expect(page.getByTestId(`workflow-card-${filed.id}`)).toBeHidden();
    await page.keyboard.type(` theirs ${stamp}`);
    await expect(page.getByText("No workflows found")).toBeVisible();

    await page.getByRole("button", { name: "Show everyone's workflows" }).click();
    await expect(page.getByTestId(`workflow-card-${theirs.id}`)).toBeVisible();
  } finally {
    for (const folderId of folderIds) await page.request.delete(`/api/folders/${folderId}`);
    for (const workflow of [mine, theirs, filed]) await deleteWorkflow(page, workflow.id);
  }
});
