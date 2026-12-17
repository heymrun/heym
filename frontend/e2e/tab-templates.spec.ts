import { expect, test } from "@playwright/test";

import {
  createWorkflowTemplate,
  deleteWorkflow,
  deleteWorkflowTemplate,
  prepareAuthenticatedPage,
} from "./support";

test.beforeEach(async ({ page }) => {
  await prepareAuthenticatedPage(page);
});

test("searches templates and creates a workflow from a template", async ({ page }) => {
  const templateName = `E2E Template ${Date.now()}`;
  const template = await createWorkflowTemplate(page, templateName);
  let createdWorkflowId: string | undefined;

  try {
    await page.goto("/?tab=templates");
    const templateCard = page.getByTestId(`template-card-${template.id}`);
    await expect(templateCard).toBeVisible();

    // Search narrows the grid to the matching template.
    const search = page.getByPlaceholder("Search templates…");
    await search.fill(templateName);
    await expect(templateCard).toBeVisible();

    // A non-matching query yields the empty state.
    await search.fill("definitely-not-a-real-template-name");
    await expect(page.getByText("No templates found")).toBeVisible();

    // Clearing the query brings the template back so it can be used.
    await search.fill("");
    await expect(templateCard).toBeVisible();
    await templateCard.getByRole("button", { name: "Use" }).click();
    await expect(page).toHaveURL(/\/workflows\/[0-9a-f-]+$/);
    createdWorkflowId = page.url().split("/").pop();
  } finally {
    if (createdWorkflowId) {
      await deleteWorkflow(page, createdWorkflowId);
    }
    await deleteWorkflowTemplate(page, template.id);
  }
});

test("switches between Workflows and Nodes template kinds", async ({ page }) => {
  const templateName = `E2E Kind Template ${Date.now()}`;
  const template = await createWorkflowTemplate(page, templateName);

  try {
    await page.goto("/?tab=templates");
    await expect(page.getByTestId(`template-card-${template.id}`)).toBeVisible();
    await expect(page.getByPlaceholder("Search templates…")).toBeVisible();

    // The "Workflows" label also exists in the dashboard nav, so anchor the
    // kind toggle via its unique "Nodes" sibling.
    const nodesButton = page.getByRole("button", { name: "Nodes", exact: true });
    const kindToggle = nodesButton.locator("..");

    // Switching to the Nodes kind swaps the search placeholder and hides
    // workflow-kind templates.
    await nodesButton.click();
    await expect(page.getByPlaceholder("Search nodes…")).toBeVisible();
    await expect(page.getByTestId(`template-card-${template.id}`)).toHaveCount(0);

    // Switching back restores the workflow template grid.
    await kindToggle.getByRole("button", { name: "Workflows", exact: true }).click();
    await expect(page.getByTestId(`template-card-${template.id}`)).toBeVisible();
  } finally {
    await deleteWorkflowTemplate(page, template.id);
  }
});

test("clears an existing template description from Edit Template", async ({ page }) => {
  const templateName = `E2E Clear Description ${Date.now()}`;
  const template = await createWorkflowTemplate(page, templateName);

  try {
    await page.goto("/?tab=templates");
    const templateCard = page.getByTestId(`template-card-${template.id}`);
    await expect(templateCard).toBeVisible();
    await expect(templateCard.getByText("Playwright template")).toBeVisible();

    await templateCard.hover();
    await templateCard.getByTitle("Edit template").click();
    await expect(page.getByRole("heading", { name: "Edit Template" })).toBeVisible();

    const descriptionInput = page.getByPlaceholder("What does this template do?");
    await expect(descriptionInput).toHaveValue("Playwright template");
    await descriptionInput.fill("");

    const patchPromise = page.waitForResponse(
      (response) =>
        response.request().method() === "PATCH" &&
        new URL(response.url()).pathname === `/api/templates/workflow/${template.id}`,
    );
    await page.getByRole("button", { name: "Save Changes" }).click();

    const patchResponse = await patchPromise;
    expect(patchResponse.ok()).toBeTruthy();
    const patchBody = patchResponse.request().postDataJSON() as Record<string, unknown>;
    expect(patchBody).toHaveProperty("description", null);

    await expect(page.getByRole("heading", { name: "Edit Template" })).toHaveCount(0);
    await expect(templateCard.getByText("Playwright template")).toHaveCount(0);

    await page.reload();
    await expect(templateCard).toBeVisible();
    await expect(templateCard.getByText("Playwright template")).toHaveCount(0);
  } finally {
    await deleteWorkflowTemplate(page, template.id);
  }
});

test("shows clear button while searching and restores the full list", async ({ page }) => {
  const suffix = Date.now();
  const matchingName = `E2E Search Match ${suffix}`;
  const otherName = `E2E Search Other ${suffix}`;
  const matchingTemplate = await createWorkflowTemplate(page, matchingName);
  const otherTemplate = await createWorkflowTemplate(page, otherName);

  try {
    await page.goto("/?tab=templates");
    const matchingCard = page.getByTestId(`template-card-${matchingTemplate.id}`);
    const otherCard = page.getByTestId(`template-card-${otherTemplate.id}`);
    await expect(matchingCard).toBeVisible();
    await expect(otherCard).toBeVisible();

    const search = page.getByPlaceholder("Search templates…");
    const clearButton = search.locator("..").getByRole("button");
    await expect(clearButton).toHaveCount(0);

    const searchResponsePromise = page.waitForResponse((response) => {
      if (response.request().method() !== "GET") return false;
      const url = new URL(response.url());
      return (
        url.pathname === "/api/templates" &&
        url.searchParams.get("type") === "workflow" &&
        url.searchParams.get("search") === matchingName
      );
    });
    await search.fill(matchingName);
    expect((await searchResponsePromise).ok()).toBeTruthy();

    await expect(clearButton).toBeVisible();
    await expect(matchingCard).toBeVisible();
    await expect(otherCard).toHaveCount(0);

    const clearResponsePromise = page.waitForResponse((response) => {
      if (response.request().method() !== "GET") return false;
      const url = new URL(response.url());
      return (
        url.pathname === "/api/templates" &&
        url.searchParams.get("type") === "workflow" &&
        !url.searchParams.get("search")
      );
    });
    await clearButton.click();
    expect((await clearResponsePromise).ok()).toBeTruthy();

    await expect(search).toHaveValue("");
    await expect(clearButton).toHaveCount(0);
    await expect(matchingCard).toBeVisible();
    await expect(otherCard).toBeVisible();
  } finally {
    await deleteWorkflowTemplate(page, matchingTemplate.id);
    await deleteWorkflowTemplate(page, otherTemplate.id);
  }
});

test("keeps search text when switching between Workflows and Nodes", async ({ page }) => {
  const suffix = Date.now();
  const workflowName = `E2E Switch Workflow ${suffix}`;
  const nodeName = `E2E Switch Node ${suffix}`;
  const workflowTemplate = await createWorkflowTemplate(page, workflowName);
  const nodeResponse = await page.request.post("/api/templates", {
    data: {
      kind: "node",
      node: {
        name: nodeName,
        description: "Playwright node template",
        tags: ["e2e"],
        node_type: "set",
        node_data: {},
        visibility: "everyone",
      },
    },
  });
  expect(nodeResponse.ok(), await nodeResponse.text()).toBeTruthy();
  const nodeTemplate = (await nodeResponse.json()) as { id: string };

  try {
    await page.goto("/?tab=templates");
    const workflowCard = page.getByTestId(`template-card-${workflowTemplate.id}`);
    await expect(workflowCard).toBeVisible();

    const search = page.getByPlaceholder("Search templates…");
    const workflowSearchPromise = page.waitForResponse((response) => {
      if (response.request().method() !== "GET") return false;
      const url = new URL(response.url());
      return (
        url.pathname === "/api/templates" &&
        url.searchParams.get("type") === "workflow" &&
        url.searchParams.get("search") === workflowName
      );
    });
    await search.fill(workflowName);
    expect((await workflowSearchPromise).ok()).toBeTruthy();

    await expect(search).toHaveValue(workflowName);
    await expect(search.locator("..").getByRole("button")).toBeVisible();

    // Anchor the kind toggle via its unique "Nodes" sibling.
    const nodesButton = page.getByRole("button", { name: "Nodes", exact: true });
    const kindToggle = nodesButton.locator("..");

    const nodeSearchPromise = page.waitForResponse((response) => {
      if (response.request().method() !== "GET") return false;
      const url = new URL(response.url());
      return (
        url.pathname === "/api/templates" &&
        url.searchParams.get("type") === "node" &&
        url.searchParams.get("search") === workflowName
      );
    });
    await nodesButton.click();
    expect((await nodeSearchPromise).ok()).toBeTruthy();

    const nodeSearch = page.getByPlaceholder("Search nodes…");
    await expect(nodeSearch).toHaveValue(workflowName);
    await expect(nodeSearch.locator("..").getByRole("button")).toBeVisible();
    await expect(page.getByTestId(`template-card-${nodeTemplate.id}`)).toHaveCount(0);
    await expect(page.getByText("No templates found")).toBeVisible();

    const returnWorkflowSearchPromise = page.waitForResponse((response) => {
      if (response.request().method() !== "GET") return false;
      const url = new URL(response.url());
      return (
        url.pathname === "/api/templates" &&
        url.searchParams.get("type") === "workflow" &&
        url.searchParams.get("search") === workflowName
      );
    });
    await kindToggle.getByRole("button", { name: "Workflows", exact: true }).click();
    expect((await returnWorkflowSearchPromise).ok()).toBeTruthy();

    await expect(search).toHaveValue(workflowName);
    await expect(search.locator("..").getByRole("button")).toBeVisible();
    await expect(workflowCard).toBeVisible();
  } finally {
    await deleteWorkflowTemplate(page, workflowTemplate.id);
    const deleteNodeResponse = await page.request.delete(`/api/templates/node/${nodeTemplate.id}`);
    expect([204, 404]).toContain(deleteNodeResponse.status());
  }
});

test("updates template card when editing while a search is active", async ({ page }) => {
  const originalName = `E2E Active Search Edit ${Date.now()}`;
  const updatedName = `${originalName} Renamed`;
  const template = await createWorkflowTemplate(page, originalName);

  try {
    await page.goto("/?tab=templates");
    const templateCard = page.getByTestId(`template-card-${template.id}`);
    await expect(templateCard).toBeVisible();

    const search = page.getByPlaceholder("Search templates…");
    const searchResponsePromise = page.waitForResponse((response) => {
      if (response.request().method() !== "GET") return false;
      const url = new URL(response.url());
      return (
        url.pathname === "/api/templates" &&
        url.searchParams.get("type") === "workflow" &&
        url.searchParams.get("search") === originalName
      );
    });
    await search.fill(originalName);
    expect((await searchResponsePromise).ok()).toBeTruthy();

    const clearButton = search.locator("..").getByRole("button");
    await expect(clearButton).toBeVisible();

    await templateCard.hover();
    await templateCard.getByTitle("Edit template").click();
    await expect(page.getByRole("heading", { name: "Edit Template" })).toBeVisible();

    await page.getByPlaceholder("Template name…").fill(updatedName);
    const patchPromise = page.waitForResponse(
      (response) =>
        response.request().method() === "PATCH" &&
        new URL(response.url()).pathname === `/api/templates/workflow/${template.id}`,
    );
    await page.getByRole("button", { name: "Save Changes" }).click();
    expect((await patchPromise).ok()).toBeTruthy();

    await expect(page.getByRole("heading", { name: "Edit Template" })).toHaveCount(0);
    await expect(templateCard.getByRole("heading", { name: updatedName })).toBeVisible();

    // Watch the card heading while clearing the search to verify the source ref
    // itself was patched and the old name never flashes back before reload.
    await page.evaluate((cardTestId) => {
      const card = document.querySelector(`[data-testid="${cardTestId}"]`);
      const seenHeadings: string[] = [];
      const recordHeading = (): void => {
        const heading = document
          .querySelector(`[data-testid="${cardTestId}"] h3`)
          ?.textContent?.trim();
        if (heading) seenHeadings.push(heading);
      };
      recordHeading();
      const observer = new MutationObserver(recordHeading);
      observer.observe(card ?? document.body, {
        childList: true,
        subtree: true,
        characterData: true,
      });
      (window as unknown as {
        __seenHeadings?: string[];
        __headingObserver?: MutationObserver;
      }).__seenHeadings = seenHeadings;
      (window as unknown as {
        __headingObserver?: MutationObserver;
      }).__headingObserver = observer;
    }, `template-card-${template.id}`);

    const reloadResponsePromise = page.waitForResponse((response) => {
      if (response.request().method() !== "GET") return false;
      const url = new URL(response.url());
      return (
        url.pathname === "/api/templates" &&
        url.searchParams.get("type") === "workflow" &&
        !url.searchParams.get("search")
      );
    });
    await clearButton.click();
    expect((await reloadResponsePromise).ok()).toBeTruthy();

    await expect(search).toHaveValue("");
    await expect(templateCard.getByRole("heading", { name: updatedName })).toBeVisible();
    const seenHeadings = await page.evaluate(() => {
      const win = window as unknown as {
        __seenHeadings?: string[];
        __headingObserver?: MutationObserver;
      };
      win.__headingObserver?.disconnect();
      return win.__seenHeadings ?? [];
    });
    expect(seenHeadings).toContain(updatedName);
    expect(seenHeadings).not.toContain(originalName);
  } finally {
    await deleteWorkflowTemplate(page, template.id);
  }
});
