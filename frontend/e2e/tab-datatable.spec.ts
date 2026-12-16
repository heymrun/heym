import { mkdtemp, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";

import { expect, test } from "@playwright/test";

import {
  createDataTable,
  deleteDataTable,
  expectInsideViewport,
  prepareAuthenticatedPage,
} from "./support";

test.beforeEach(async ({ page }) => {
  await prepareAuthenticatedPage(page);
});

test("creates a data table from the UI and opens its detail view", async ({ page }) => {
  const tableName = `E2E Table ${Date.now()}`;
  let tableId: string | undefined;

  try {
    await page.goto("/?tab=datatable");
    await page.getByRole("button", { name: "New DataTable", exact: true }).click();

    // Fill the create dialog and submit.
    await expect(page.getByRole("heading", { name: "New DataTable", exact: true })).toBeVisible();
    await page.getByPlaceholder("My Table").fill(tableName);
    await page.getByRole("button", { name: "Create", exact: true }).click();

    // Creating navigates straight into the new table's detail view.
    await expect(page).toHaveURL(/tab=datatable(\/|%2F)[0-9a-f-]+/);
    tableId = decodeURIComponent(page.url()).split("datatable/").pop();
    await expect(page.getByRole("heading", { name: tableName, exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "Add Row" })).toBeVisible();

    // The new table is also listed back on the list view.
    await page.goto("/?tab=datatable");
    await expect(page.getByText(tableName, { exact: true })).toBeVisible();
  } finally {
    if (tableId) {
      await deleteDataTable(page, tableId);
    }
  }
});

test("adds and deletes a row in a seeded table", async ({ page }) => {
  const table = await createDataTable(page, `E2E Rows ${Date.now()}`, [
    { name: "title", type: "string", order: 0 },
    { name: "qty", type: "number", order: 1 },
  ]);

  try {
    await page.goto(`/?tab=datatable/${table.id}`);
    await expect(page.getByRole("heading", { name: table.name, exact: true })).toBeVisible();

    // Both seeded columns are rendered in the column bar.
    const columnsBar = page.locator("text=Columns:").locator("..");
    await expect(columnsBar.getByText("title", { exact: true })).toBeVisible();
    await expect(columnsBar.getByText("qty", { exact: true })).toBeVisible();
    await expect(page.getByText('No rows yet. Click "Add Row" to get started.')).toBeVisible();

    // Add a row via the inline editor.
    await page.getByRole("button", { name: "Add Row" }).click();
    await page.getByPlaceholder("title").fill("hello-row");
    await page.getByPlaceholder("qty (number)").fill("7");
    await page.getByRole("button", { name: "Save", exact: true }).click();

    const dataRow = page.locator("tbody tr", { hasText: "hello-row" });
    await expect(dataRow).toBeVisible();
    await expect(dataRow.getByText("7", { exact: true })).toBeVisible();

    // Delete the row (last action button in the row) -> back to empty state.
    await dataRow.getByRole("button").last().click();
    await expect(page.getByText("hello-row")).toBeHidden();
    await expect(page.getByText('No rows yet. Click "Add Row" to get started.')).toBeVisible();
  } finally {
    await deleteDataTable(page, table.id);
  }
});

test("reports conflicting CSV headers and leaves the table empty", async ({ page }) => {
  const table = await createDataTable(page, `E2E CSV ${Date.now()}`, [
    { name: "city", type: "string", order: 0 },
  ]);

  try {
    await page.goto(`/?tab=datatable/${table.id}`);
    await page.getByRole("button", { name: "Import", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "Import CSV" });
    await dialog.locator('input[type="file"]').setInputFiles({
      name: "cities.csv",
      mimeType: "text/csv",
      buffer: Buffer.from("city,city\nParis,Rome\n"),
    });
    await expect(dialog.getByText("Paris", { exact: true })).toBeVisible();
    await dialog.getByRole("button", { name: "Import", exact: true }).click();
    await expect(dialog.getByText("CSV headers 1 and 2 both map to column 'city'.")).toBeVisible();

    const rows = await page.request.get(`/api/data-tables/${table.id}/rows`);
    expect(rows.ok()).toBe(true);
    expect(await rows.json()).toEqual([]);
  } finally {
    await deleteDataTable(page, table.id);
  }
});

test("reloads a corrected CSV when the same file path is picked again", async ({ page }) => {
  const tempDir = await mkdtemp(path.join(os.tmpdir(), "heym-csv-reselect-"));
  const csvPath = path.join(tempDir, "cities.csv");
  const table = await createDataTable(page, `E2E CSV Reselect ${Date.now()}`, [
    { name: "city", type: "string", order: 0 },
    { name: "score", type: "number", order: 1 },
  ]);
  // Playwright's setInputFiles always dispatches change, even for the same path;
  // CDP's DOM.setFileInputFiles matches the native picker behavior.
  const cdp = await page.context().newCDPSession(page);

  async function pickFile(filePath: string): Promise<void> {
    const { root } = await cdp.send("DOM.getDocument");
    const { nodeId } = await cdp.send("DOM.querySelector", {
      nodeId: root.nodeId,
      selector: '[role="dialog"] input[type="file"]',
    });
    expect(nodeId).toBeGreaterThan(0);
    await cdp.send("DOM.setFileInputFiles", {
      files: [filePath],
      nodeId,
    });
  }

  try {
    await writeFile(csvPath, "city,score\nParis,abc\n", "utf8");

    await page.goto(`/?tab=datatable/${table.id}`);
    await page.getByRole("button", { name: "Import", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "Import CSV" });

    await pickFile(csvPath);
    await expect(dialog.getByRole("cell", { name: "abc", exact: true })).toBeVisible();
    await dialog.getByRole("button", { name: "Import", exact: true }).click();
    await expect(dialog.getByText("Row 1: Invalid number value for 'score'")).toBeVisible();

    await writeFile(csvPath, "city,score\nParis,42\n", "utf8");
    await pickFile(csvPath);

    await expect(dialog.getByRole("cell", { name: "42", exact: true })).toBeVisible();
    await expect(dialog.getByRole("cell", { name: "abc", exact: true })).toBeHidden();
    await expect(dialog.getByText("Row 1: Invalid number value for 'score'")).toBeHidden();

    await dialog.getByRole("button", { name: "Import", exact: true }).click();
    await expect(dialog).toBeHidden();

    const dataRow = page.locator("tbody tr", { hasText: "Paris" });
    await expect(dataRow).toBeVisible();
    await expect(dataRow.getByText("42", { exact: true })).toBeVisible();
  } finally {
    await cdp.detach();
    await rm(tempDir, { recursive: true, force: true });
    await deleteDataTable(page, table.id);
  }
});

test("fits the table list and the detail footer on a phone screen", async ({ page }) => {
  const viewportWidth = 390;
  // A name wider than the screen: the card must truncate it instead of growing past the edge.
  const table = await createDataTable(page, `E2E Phone ${Date.now()} ${"wide-name-".repeat(12)}`, [
    { name: "title", type: "string", order: 0 },
  ]);

  try {
    await page.setViewportSize({ width: viewportWidth, height: 844 });
    await page.goto("/?tab=datatable");

    const listControls = [
      page.locator("#data-table-search"),
      page.getByRole("button", { name: "New DataTable", exact: true }),
      page.getByRole("button", { name: "Generate with AI" }),
      page.getByRole("heading", { name: table.name, exact: true }),
    ];
    for (const control of listControls) {
      await expectInsideViewport(control, viewportWidth);
    }

    await page.goto(`/?tab=datatable/${table.id}`);
    await expectInsideViewport(page.getByRole("button", { name: "Add Row" }), viewportWidth);
    // The page counter stays on one line instead of stacking "1", "/", "1".
    const pageCounter = page.getByText("1 / 1", { exact: true });
    expect((await expectInsideViewport(pageCounter, viewportWidth)).height).toBeLessThan(24);
  } finally {
    await deleteDataTable(page, table.id);
  }
});
