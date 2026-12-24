import { expect, test } from "@playwright/test";

import { createWorkflow, deleteWorkflow, prepareAuthenticatedPage } from "./support";

test.beforeEach(async ({ page }) => {
  await prepareAuthenticatedPage(page);
});

test("shows Converter csvToJson fields", async ({ page }) => {
  const workflow = await createWorkflow(
    page,
    `Converter CSV Properties ${Date.now()}`,
    [
      {
        id: "converter-node",
        type: "converter",
        position: { x: 120, y: 160 },
        data: {
          label: "converter",
          conversion: "csvToJson",
          source: "$input.text",
          delimiter: ",",
          hasHeader: true,
        },
      },
    ],
  );

  try {
    await page.goto(`/workflows/${workflow.id}`);
    await expect(page.locator(".vue-flow__node")).toHaveCount(1);
    await page.getByRole("button", { name: "Properties", exact: true }).click();
    await page.locator('.vue-flow__node[data-id="converter-node"]').click();

    const panel = page.locator(".properties-panel");
    await expect(panel.getByTestId("converter-conversion-field")).toBeVisible();
    await expect(panel.getByTestId("converter-source-field")).toBeVisible();
    await expect(panel.getByTestId("converter-delimiter-field")).toBeVisible();
    await expect(panel.getByTestId("converter-has-header-field")).toBeVisible();
    await expect(panel.getByTestId("converter-trim-values-field")).toBeVisible();
    // jsonToCsv-only fields are hidden for the csvToJson direction.
    await expect(panel.getByTestId("converter-include-header-field")).toHaveCount(0);
    await expect(panel.getByTestId("converter-columns-field")).toHaveCount(0);
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});

test("shows Converter jsonToCsv fields", async ({ page }) => {
  const workflow = await createWorkflow(
    page,
    `Converter JSON Properties ${Date.now()}`,
    [
      {
        id: "converter-node",
        type: "converter",
        position: { x: 120, y: 160 },
        data: {
          label: "converter",
          conversion: "jsonToCsv",
          source: "$input",
          delimiter: ",",
          includeHeader: true,
          converterColumns: "name, age",
        },
      },
    ],
  );

  try {
    await page.goto(`/workflows/${workflow.id}`);
    await expect(page.locator(".vue-flow__node")).toHaveCount(1);
    await page.getByRole("button", { name: "Properties", exact: true }).click();
    await page.locator('.vue-flow__node[data-id="converter-node"]').click();

    const panel = page.locator(".properties-panel");
    await expect(panel.getByTestId("converter-conversion-field")).toBeVisible();
    await expect(panel.getByTestId("converter-source-field")).toBeVisible();
    await expect(panel.getByTestId("converter-include-header-field")).toBeVisible();
    await expect(panel.getByTestId("converter-columns-field")).toBeVisible();
    // csvToJson-only toggles are hidden for the jsonToCsv direction.
    await expect(panel.getByTestId("converter-has-header-field")).toHaveCount(0);
    await expect(panel.getByTestId("converter-trim-values-field")).toHaveCount(0);
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});

test("shows Converter XML fields without CSV-only settings", async ({ page }) => {
  const workflow = await createWorkflow(
    page,
    `Converter XML Properties ${Date.now()}`,
    [
      {
        id: "converter-node",
        type: "converter",
        position: { x: 120, y: 160 },
        data: {
          label: "converter",
          conversion: "xmlToJson",
          source: "$input.text",
        },
      },
    ],
  );

  try {
    await page.goto(`/workflows/${workflow.id}`);
    await expect(page.locator(".vue-flow__node")).toHaveCount(1);
    await page.getByRole("button", { name: "Properties", exact: true }).click();
    await page.locator('.vue-flow__node[data-id="converter-node"]').click();

    const panel = page.locator(".properties-panel");
    await expect(panel.getByTestId("converter-conversion-field")).toBeVisible();
    await expect(panel.getByTestId("converter-source-field")).toBeVisible();
    await expect(panel.getByTestId("converter-delimiter-field")).toHaveCount(0);
    await expect(panel.getByTestId("converter-has-header-field")).toHaveCount(0);
    await expect(panel.getByTestId("converter-trim-values-field")).toHaveCount(0);
    await expect(panel.getByTestId("converter-include-header-field")).toHaveCount(0);
    await expect(panel.getByTestId("converter-columns-field")).toHaveCount(0);
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});

test("shows Converter textToAudio fields and saves the chosen voice", async ({ page }) => {
  const workflow = await createWorkflow(
    page,
    `Converter Speech Properties ${Date.now()}`,
    [
      {
        id: "converter-node",
        type: "converter",
        position: { x: 120, y: 160 },
        data: {
          label: "converter",
          conversion: "csvToJson",
          source: "Hello $input.text",
        },
      },
    ],
  );

  try {
    await page.goto(`/workflows/${workflow.id}`);
    await expect(page.locator(".vue-flow__node")).toHaveCount(1);
    await page.getByRole("button", { name: "Properties", exact: true }).click();
    await page.locator('.vue-flow__node[data-id="converter-node"]').click();

    const panel = page.locator(".properties-panel");
    await panel
      .getByTestId("converter-conversion-field")
      .getByRole("combobox")
      .selectOption({ label: "Text → Audio (Text to Speech)" });

    await expect(panel.getByTestId("converter-source-field")).toBeVisible();
    await expect(panel.getByTestId("converter-tts-language-field")).toBeVisible();
    await expect(panel.getByTestId("converter-tts-format-field")).toBeVisible();
    // The CSV fields belong to the other conversions.
    await expect(panel.getByTestId("converter-delimiter-field")).toHaveCount(0);

    await panel
      .getByTestId("converter-tts-voice-field")
      .getByRole("combobox")
      .selectOption({ label: "Male 2" });
    await page.keyboard.press("ControlOrMeta+s");

    await expect
      .poll(async () => {
        const response = await page.request.get(`/api/workflows/${workflow.id}`);
        const saved = (await response.json()) as { nodes: { data: Record<string, unknown> }[] };
        const { conversion, ttsVoice } = saved.nodes[0]!.data;
        return { conversion, ttsVoice };
      })
      .toEqual({ conversion: "textToAudio", ttsVoice: "M2" });
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});
