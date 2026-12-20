import { expect, test } from "@playwright/test";

import {
  createWorkflow,
  deleteWorkflow,
  prepareAuthenticatedPage,
  selectSearchableOption,
} from "./support";

test.beforeEach(async ({ page }) => {
  await prepareAuthenticatedPage(page);
});

test("clears incompatible githubSort when switching List Issues to List Pull Requests", async ({ page }) => {
  const workflow = await createWorkflow(
    page,
    `GitHub Sort Operation Switch ${Date.now()}`,
    [
      {
        id: "github-node",
        type: "github",
        position: { x: 120, y: 160 },
        data: {
          label: "github",
          credentialId: "",
          githubOperation: "listIssues",
          githubOwner: "acme",
          githubRepo: "demo",
          githubState: "open",
          githubSort: "comments",
          githubDirection: "asc",
        },
      },
    ],
  );

  try {
    await page.goto(`/workflows/${workflow.id}`);
    const node = page.locator('.vue-flow__node[data-id="github-node"]');
    await expect(node).toBeVisible();
    await page.getByRole("button", { name: "Properties", exact: true }).click();
    await node.click();

    const panel = page.locator(".properties-panel");
    const sortSelect = panel.getByTestId("github-sort").locator("select");
    await expect(sortSelect).toHaveValue("comments");

    await selectSearchableOption(page, panel.getByTestId("github-operation"), "List Pull Requests");

    await expect(sortSelect).toHaveValue("");
    await expect(sortSelect.locator("option:checked")).toHaveText("Default");

    const saved = page.waitForResponse(
      (response) =>
        response.request().method() === "PUT" &&
        new URL(response.url()).pathname === `/api/workflows/${workflow.id}`,
    );
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await saved;

    const stored = await page.request.get(`/api/workflows/${workflow.id}`);
    expect(stored.ok()).toBeTruthy();
    const body = (await stored.json()) as {
      nodes: { id: string; data: Record<string, unknown> }[];
    };
    const githubNode = body.nodes.find((n) => n.id === "github-node");
    expect(githubNode?.data.githubOperation).toBe("listPullRequests");
    expect(githubNode?.data.githubSort).toBe("");
    expect(githubNode?.data.githubDirection).toBe("asc");
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});

test("resets literal githubState to Don't change on Edit Issue and restores both on single undo", async ({
  page,
}) => {
  const workflow = await createWorkflow(
    page,
    `GitHub State List To Edit ${Date.now()}`,
    [
      {
        id: "github-node",
        type: "github",
        position: { x: 120, y: 160 },
        data: {
          label: "github",
          credentialId: "",
          githubOperation: "listIssues",
          githubOwner: "acme",
          githubRepo: "demo",
          githubState: "all",
        },
      },
    ],
  );

  try {
    await page.goto(`/workflows/${workflow.id}`);
    const node = page.locator('.vue-flow__node[data-id="github-node"]');
    await expect(node).toBeVisible();
    await page.getByRole("button", { name: "Properties", exact: true }).click();
    await node.click();

    const panel = page.locator(".properties-panel");
    const operationField = panel.getByTestId("github-operation");
    const operationInput = operationField.getByRole("combobox");
    const stateSelect = panel.getByTestId("github-state").locator("select");
    await expect(stateSelect).toHaveValue("all");

    await selectSearchableOption(page, operationField, "Edit Issue");

    await expect(stateSelect).toHaveValue("");
    await expect(stateSelect.locator("option", { hasText: "Select..." })).toHaveCount(0);
    await expect(stateSelect.locator("option:checked")).toHaveText("Don't change");
    await expect
      .poll(() => stateSelect.evaluate((el: HTMLSelectElement) => el.selectedOptions[0]?.textContent?.trim()))
      .toBe("Don't change");

    await operationInput.blur();
    await page.keyboard.press("ControlOrMeta+z");

    await expect(operationInput).toHaveValue("List Issues");
    await expect(stateSelect).toHaveValue("all");
    await expect(stateSelect.locator("option:checked")).toHaveText("All");

    await stateSelect.selectOption("closed");
    await expect(stateSelect).toHaveValue("closed");
    await selectSearchableOption(page, operationField, "Edit Issue");

    await expect(stateSelect).toHaveValue("");
    await expect(stateSelect.locator("option:checked")).toHaveText("Don't change");

    const saved = page.waitForResponse(
      (response) =>
        response.request().method() === "PUT" &&
        new URL(response.url()).pathname === `/api/workflows/${workflow.id}`,
    );
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await saved;

    const stored = await page.request.get(`/api/workflows/${workflow.id}`);
    expect(stored.ok()).toBeTruthy();
    const body = (await stored.json()) as {
      nodes: { id: string; data: Record<string, unknown> }[];
    };
    const githubNode = body.nodes.find((n) => n.id === "github-node");
    expect(githubNode?.data.githubOperation).toBe("updateIssue");
    expect(githubNode?.data.githubState).toBe("");
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});

test("preserves State across non-State operations and always clears literal all on Edit Issue", async ({
  page,
}) => {
  const workflow = await createWorkflow(
    page,
    `GitHub State Preservation ${Date.now()}`,
    [
      {
        id: "github-node",
        type: "github",
        position: { x: 120, y: 160 },
        data: {
          label: "github",
          credentialId: "",
          githubOperation: "updateIssue",
          githubOwner: "acme",
          githubRepo: "demo",
          githubIssueNumber: "42",
          githubState: "closed",
        },
      },
    ],
  );

  try {
    await page.goto(`/workflows/${workflow.id}`);
    const node = page.locator('.vue-flow__node[data-id="github-node"]');
    await expect(node).toBeVisible();
    await page.getByRole("button", { name: "Properties", exact: true }).click();
    await node.click();

    const panel = page.locator(".properties-panel");
    const operationField = panel.getByTestId("github-operation");
    const stateSelect = panel.getByTestId("github-state").locator("select");

    // Edit Issue (Closed) -> Create Comment -> Edit Issue keeps Closed.
    await expect(stateSelect).toHaveValue("closed");
    await selectSearchableOption(page, operationField, "Create Comment");
    await expect(stateSelect).toHaveCount(0);
    await selectSearchableOption(page, operationField, "Edit Issue");
    await expect(stateSelect).toHaveValue("closed");
    await expect(stateSelect.locator("option:checked")).toHaveText("Closed");

    // List Issues (All) -> Get Repository -> List Issues keeps All.
    await selectSearchableOption(page, operationField, "List Issues");
    await stateSelect.selectOption("all");
    await expect(stateSelect).toHaveValue("all");
    await selectSearchableOption(page, operationField, "Get Repository");
    await expect(stateSelect).toHaveCount(0);
    await selectSearchableOption(page, operationField, "List Issues");
    await expect(stateSelect).toHaveValue("all");
    await expect(stateSelect.locator("option:checked")).toHaveText("All");

    // Literal "all" is still cleared when entering Edit Issue via Get Repository.
    await selectSearchableOption(page, operationField, "Get Repository");
    await selectSearchableOption(page, operationField, "Edit Issue");
    await expect(stateSelect).toHaveValue("");
    await expect(stateSelect.locator("option:checked")).toHaveText("Don't change");
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});
