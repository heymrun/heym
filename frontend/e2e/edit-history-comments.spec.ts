import { expect, test, type Page } from "@playwright/test";

import {
  acceptNextDialog,
  createWorkflow,
  deleteWorkflow,
  expectOk,
  prepareAuthenticatedPage,
} from "./support";

async function saveNode(page: Page, workflowId: string, label: string): Promise<void> {
  const response = await page.request.put(`/api/workflows/${workflowId}`, {
    data: {
      nodes: [{ id: "input", type: "textInput", position: { x: 0, y: 0 }, data: { label } }],
      edges: [],
    },
  });
  await expectOk(response);
}

async function openEditHistory(page: Page, workflowId: string): Promise<void> {
  await page.goto(`/workflows/${workflowId}`);
  await page.getByRole("button", { name: "Edit History" }).first().click();
  await expect(page.getByTestId("edit-history-total")).toBeVisible();
}

test.beforeEach(async ({ page }) => {
  await prepareAuthenticatedPage(page);
  await page.setViewportSize({ width: 1600, height: 1000 });
});

test("names who saved each version and keeps an optional comment", async ({ page }) => {
  const me = (await (await page.request.get("/api/auth/me")).json()) as { name: string };
  const workflow = await createWorkflow(page, `Edit History ${Date.now()}`);
  try {
    await saveNode(page, workflow.id, "first");
    await saveNode(page, workflow.id, "second");
    await openEditHistory(page, workflow.id);

    await expect(page.getByTestId("edit-history-total")).toHaveText("2 edits");
    const current = page.getByTestId("edit-history-version-3");
    const previous = page.getByTestId("edit-history-version-2");
    await expect(current).toContainText("Current");
    await expect(current).toContainText(me.name);
    await expect(previous).toContainText(me.name);

    // Escape leaves the field and keeps the dialog open.
    await previous.getByRole("button", { name: "Add a comment" }).click();
    await expect(previous.getByLabel("Comment")).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(previous.getByLabel("Comment")).toHaveCount(0);
    await expect(page.getByTestId("edit-history-total")).toBeVisible();

    await previous.getByRole("button", { name: "Add a comment" }).click();
    await previous.getByLabel("Comment").fill("<b>Renamed</b> the input");
    await previous.getByRole("button", { name: "Save" }).click();
    await expect(previous.getByTestId("edit-history-comment-text")).toHaveText(
      "<b>Renamed</b> the input",
    );

    // Choosing the version shows its differences, and the comment survives a new opening.
    await previous.getByRole("button", { name: /Version 2/ }).click();
    await expect(page.getByText("Nodes (1)")).toBeVisible();
    await page.getByRole("button", { name: "Preview" }).click();
    await expect(page.getByText("Version 2 Preview")).toBeVisible();

    await openEditHistory(page, workflow.id);
    await expect(previous.getByTestId("edit-history-comment-text")).toContainText("Renamed");

    await previous.getByRole("button", { name: "Edit comment" }).click();
    await previous.getByLabel("Comment").fill("");
    await previous.getByRole("button", { name: "Save" }).click();
    await expect(previous.getByRole("button", { name: "Add a comment" })).toBeVisible();

    // A comment changes nothing on the canvas, so the next save still goes through.
    await saveNode(page, workflow.id, "third");
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});

test("a click on a comment chooses its version and shows the whole text above the changes", async ({
  page,
}) => {
  const workflow = await createWorkflow(page, `Edit History Long ${Date.now()}`);
  const comment = `${"Long reason ".repeat(20)}\nlast line`;
  try {
    await saveNode(page, workflow.id, "first");
    await saveNode(page, workflow.id, "second");
    await expectOk(
      await page.request.put(`/api/workflows/${workflow.id}/edits/2/comment`, {
        data: { comment },
      }),
    );
    await openEditHistory(page, workflow.id);

    const detail = page.getByTestId("edit-history-comment-detail");
    await expect(page.getByText("This is the current version")).toBeVisible();
    await expect(detail).toHaveCount(0);

    const preview = page.getByTestId("edit-history-version-2").getByTestId("edit-history-comment-text");
    await expect(preview).toHaveText(`${comment.slice(0, 200).trimEnd()}...`);
    await preview.click();
    await expect(page.getByText("Nodes (1)")).toBeVisible();
    await expect(detail).toContainText("last line");

    const commentBox = await detail.boundingBox();
    const changesBox = await page.getByRole("heading", { name: "Changes" }).boundingBox();
    expect(commentBox?.y ?? 0).toBeLessThan(changesBox?.y ?? 0);

    const toggle = detail.getByRole("button", { name: "Comment" });
    await toggle.click();
    await expect(toggle).toHaveAttribute("aria-expanded", "false");
    await expect(detail).not.toContainText("last line");
    await toggle.click();
    await expect(detail).toContainText("last line");

    // Editing starts from the whole text, and a click into the field keeps open changes open.
    await page.locator("[data-change-id='node-input']").getByRole("button").click();
    await expect(page.getByText("Changed Fields:")).toBeVisible();
    await page.getByRole("button", { name: "Edit comment" }).click();
    const field = page.getByLabel("Comment", { exact: true });
    await expect(field).toHaveValue(comment);
    await field.click();
    await expect(page.getByText("Changed Fields:")).toBeVisible();
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});

test("clearing the history keeps the number of edits", async ({ page }) => {
  const workflow = await createWorkflow(page, `Edit History Clear ${Date.now()}`);
  try {
    await saveNode(page, workflow.id, "first");
    await saveNode(page, workflow.id, "second");
    await openEditHistory(page, workflow.id);

    const cleared = page.waitForResponse(
      (response) => response.request().method() === "DELETE" && response.url().endsWith("/versions"),
    );
    await acceptNextDialog(
      page,
      () => page.getByRole("button", { name: "Clear history" }).click(),
      /clear all past versions and their comments/,
    );
    await expectOk(await cleared);

    await expect(page.getByTestId("edit-history-version-2")).toHaveCount(0);
    await expect(page.getByTestId("edit-history-version-3")).toBeVisible();
    await expect(page.getByTestId("edit-history-total")).toHaveText("2 edits");
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});

test("read-only collaborators see comments without controls to write one", async ({ page }) => {
  const workflow = await createWorkflow(page, `Edit History Read ${Date.now()}`);
  try {
    await saveNode(page, workflow.id, "first");
    await expectOk(
      await page.request.put(`/api/workflows/${workflow.id}/edits/2/comment`, {
        data: { comment: "Approved by finance" },
      }),
    );
    // The signed-in user owns the workflow; the response says what a Read share would.
    await page.route(`**/api/workflows/${workflow.id}`, async (route) => {
      if (route.request().method() !== "GET") return route.fallback();
      const response = await route.fetch();
      await route.fulfill({ response, json: { ...(await response.json()), permission: "read" } });
    });
    await openEditHistory(page, workflow.id);

    await expect(page.getByTestId("edit-history-comment-text")).toHaveText("Approved by finance");
    await expect(page.getByRole("button", { name: "Edit comment" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Add a comment" })).toHaveCount(0);
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});
