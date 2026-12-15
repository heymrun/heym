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
