import { expect, test } from "@playwright/test";

import { acceptNextDialog, deleteTeam, prepareAuthenticatedPage } from "./support";

test.beforeEach(async ({ page }) => {
  await prepareAuthenticatedPage(page);
});

async function createTeamViaUi(
  page: import("@playwright/test").Page,
  name: string,
): Promise<{ id: string }> {
  await page.goto("/?tab=teams");
  await expect(page.getByRole("main").getByRole("heading", { name: "Teams", exact: true })).toBeVisible();
  await page.getByRole("button", { name: /New Team|Create Team/ }).first().click();
  await page.getByLabel("Name").fill(name);

  const teamResponsePromise = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      new URL(response.url()).pathname === "/api/teams",
  );
  await page.getByRole("button", { name: "Create", exact: true }).click();
  return (await (await teamResponsePromise).json()) as { id: string };
}

test("creates a team and opens its detail dialog", async ({ page }) => {
  const teamName = `E2E Team ${Date.now()}`;
  const team = await createTeamViaUi(page, teamName);

  try {
    const teamCard = page.getByText(teamName, { exact: true });
    await expect(teamCard).toBeVisible();

    // Opening the card shows the detail dialog (which exposes member management).
    await teamCard.click();
    await expect(page.getByTitle("Delete team")).toBeVisible();
  } finally {
    await deleteTeam(page, team.id);
  }
});

test("creates and deletes a team", async ({ page }) => {
  const teamName = `E2E Team Del ${Date.now()}`;
  const team = await createTeamViaUi(page, teamName);

  try {
    const teamCard = page.getByText(teamName, { exact: true });
    await expect(teamCard).toBeVisible();
    await teamCard.click();

    const deletePromise = page.waitForResponse(
      (response) =>
        response.request().method() === "DELETE" &&
        new URL(response.url()).pathname === `/api/teams/${team.id}`,
    );
    await acceptNextDialog(
      page,
      () => page.getByTitle("Delete team").click(),
      "Delete this team? All team shares will be removed.",
    );
    await deletePromise;

    // The team card (an h3) is removed from the grid (the dialog title is an h2).
    await expect(page.getByRole("heading", { name: teamName, level: 3 })).toBeHidden();
  } finally {
    await deleteTeam(page, team.id);
  }
});

async function saveTeamEditAndCapturePatch(
  page: import("@playwright/test").Page,
  teamId: string,
): Promise<{
  payload: Record<string, unknown>;
  status: number;
  body: { name: string; description: string | null };
}> {
  const saveButton = page.getByRole("button", { name: "Save", exact: true });
  let capturedPayload: Record<string, unknown> | null = null;
  const patchPromise = page.waitForResponse((response) => {
    if (
      response.request().method() !== "PATCH" ||
      new URL(response.url()).pathname !== `/api/teams/${teamId}`
    ) {
      return false;
    }
    capturedPayload = response.request().postDataJSON() as Record<string, unknown>;
    return true;
  });
  await saveButton.click();
  const patchResponse = await patchPromise;
  await expect(saveButton).toBeHidden();
  return {
    payload: capturedPayload ?? {},
    status: patchResponse.status(),
    body: (await patchResponse.json()) as { name: string; description: string | null },
  };
}

test("clears description with null, disables Save on empty name, and persists after reload", async ({
  page,
}) => {
  const teamName = `E2E Team Desc ${Date.now()}`;
  const initialDescription = `Initial team description ${Date.now()}`;
  const createRes = await page.request.post("/api/teams", {
    data: { name: teamName, description: initialDescription },
  });
  expect(createRes.status()).toBe(201);
  const team = (await createRes.json()) as { id: string };

  try {
    await page.goto("/?tab=teams");
    const teamCard = page.getByRole("heading", { name: teamName, level: 3 });
    await expect(teamCard).toBeVisible();
    await expect(page.getByText(initialDescription)).toBeVisible();

    await teamCard.click();
    await expect(page.getByTitle("Edit")).toBeVisible();
    await page.getByTitle("Edit").click();

    const saveButton = page.getByRole("button", { name: "Save", exact: true });
    await page.locator("#edit-name").fill("");
    await expect(saveButton).toBeDisabled();
    await page.locator("#edit-name").fill("   ");
    await expect(saveButton).toBeDisabled();
    await page.locator("#edit-name").fill(teamName);
    await expect(saveButton).toBeEnabled();

    await page.locator("#edit-desc").fill("");
    const patch = await saveTeamEditAndCapturePatch(page, team.id);

    expect(patch.status).toBe(200);
    expect(patch.payload).toEqual({ name: teamName, description: null });
    expect(patch.body.description).toBeNull();
    await expect(page.getByText(initialDescription)).toBeHidden();

    await page.reload();
    await expect(page.getByRole("heading", { name: teamName, level: 3 })).toBeVisible();
    await expect(page.getByText(initialDescription)).toBeHidden();

    const detailPromise = page.waitForResponse(
      (response) =>
        response.request().method() === "GET" &&
        new URL(response.url()).pathname === `/api/teams/${team.id}`,
    );
    await page.getByRole("heading", { name: teamName, level: 3 }).click();
    const detailResponse = await detailPromise;
    expect(((await detailResponse.json()) as { description: string | null }).description).toBeNull();
    await expect(page.getByTitle("Edit")).toBeVisible();
    await expect(page.getByText(initialDescription)).toBeHidden();
  } finally {
    await deleteTeam(page, team.id);
  }
});

test("omits description on rename-only edit and preserves concurrent description updates", async ({
  page,
}) => {
  const teamName = `E2E Team Rename ${Date.now()}`;
  const renamedTeamName = `${teamName} Updated`;
  const concurrentDescription = `Concurrent description ${Date.now()}`;
  const createRes = await page.request.post("/api/teams", {
    data: { name: teamName },
  });
  expect(createRes.status()).toBe(201);
  const team = (await createRes.json()) as { id: string };

  try {
    await page.goto("/?tab=teams");
    const teamCard = page.getByRole("heading", { name: teamName, level: 3 });
    await expect(teamCard).toBeVisible();

    await teamCard.click();
    await expect(page.getByTitle("Edit")).toBeVisible();
    await page.getByTitle("Edit").click();

    // Another tab writes a description while this edit dialog is already open without one.
    const concurrentPatch = await page.request.patch(`/api/teams/${team.id}`, {
      data: { description: concurrentDescription },
    });
    expect(concurrentPatch.status()).toBe(200);

    await page.locator("#edit-name").fill(renamedTeamName);
    const patch = await saveTeamEditAndCapturePatch(page, team.id);

    expect(patch.status).toBe(200);
    expect(patch.payload).toEqual({ name: renamedTeamName });
    expect("description" in patch.payload).toBe(false);
    expect(patch.body).toMatchObject({
      name: renamedTeamName,
      description: concurrentDescription,
    });

    await page.reload();
    await expect(page.getByRole("heading", { name: renamedTeamName, level: 3 })).toBeVisible();
    await expect(page.getByText(concurrentDescription)).toBeVisible();
  } finally {
    await deleteTeam(page, team.id);
  }
});
