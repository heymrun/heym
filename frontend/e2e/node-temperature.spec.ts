import { expect, test } from "@playwright/test";

import {
  createWorkflow,
  deleteWorkflow,
  prepareAuthenticatedPage,
} from "./support";

test.beforeEach(async ({ page }) => {
  await prepareAuthenticatedPage(page);
});

test("Temperature inputs allow typing 0.2 key by key on LLM and Agent nodes and preserve zero", async ({
  page,
}) => {
  const workflow = await createWorkflow(
    page,
    `Temperature Key By Key Test ${Date.now()}`,
    [
      {
        id: "llm-node",
        type: "llm",
        position: { x: 100, y: 150 },
        data: {
          label: "LLM Node",
          model: "gpt-4o",
        },
      },
      {
        id: "agent-node",
        type: "agent",
        position: { x: 300, y: 150 },
        data: {
          label: "Agent Node",
          model: "gpt-4o",
        },
      },
    ],
  );

  try {
    await page.goto(`/workflows/${workflow.id}`);
    await expect(page.locator(".vue-flow__node")).toHaveCount(2);
    await page.getByRole("button", { name: "Properties", exact: true }).click();

    // 1. LLM Node: select 0.7 and type 0.2 key by key
    await page.locator('.vue-flow__node[data-id="llm-node"]').click();
    const llmTemp = page.locator("#llm-temperature");
    await expect(llmTemp).toBeVisible();
    await expect(llmTemp).toHaveValue("0.7");

    await llmTemp.click();
    await llmTemp.fill("");
    await llmTemp.pressSequentially("0.2");
    await expect(llmTemp).toHaveValue("0.2");

    // 2. Agent Node: select 0.7 and type 0.2 key by key
    await page.locator('.vue-flow__node[data-id="agent-node"]').click();
    const agentTemp = page.locator("#agent-temperature");
    await expect(agentTemp).toBeVisible();
    await expect(agentTemp).toHaveValue("0.7");

    await agentTemp.click();
    await agentTemp.fill("");
    await agentTemp.pressSequentially("0.2");
    await expect(agentTemp).toHaveValue("0.2");

    // 3. Verify zero temperature is preserved
    await agentTemp.click();
    await agentTemp.fill("");
    await agentTemp.pressSequentially("0");
    await expect(agentTemp).toHaveValue("0");

    // Save workflow
    const saved = page.waitForResponse(
      (response) =>
        response.request().method() === "PUT" &&
        new URL(response.url()).pathname === `/api/workflows/${workflow.id}`,
    );
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await saved;

    // Verify stored data via API
    const stored = await page.request.get(`/api/workflows/${workflow.id}`);
    expect(stored.ok()).toBeTruthy();
    const body = (await stored.json()) as {
      nodes: { id: string; data: Record<string, unknown> }[];
    };

    const llm = body.nodes.find((n) => n.id === "llm-node");
    expect(llm?.data.temperature).toBe(0.2);

    const agent = body.nodes.find((n) => n.id === "agent-node");
    expect(agent?.data.temperature).toBe(0);
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});

test("Temperature inputs reject values above 2, show inline error, restore last valid value on blur, and leave saved value unchanged", async ({
  page,
}) => {
  const workflow = await createWorkflow(
    page,
    `Temperature Bounds Test ${Date.now()}`,
    [
      {
        id: "llm-node",
        type: "llm",
        position: { x: 100, y: 150 },
        data: {
          label: "LLM Node",
          model: "gpt-4o",
          temperature: 0.7,
        },
      },
      {
        id: "agent-node",
        type: "agent",
        position: { x: 300, y: 150 },
        data: {
          label: "Agent Node",
          model: "gpt-4o",
          temperature: 0.4,
        },
      },
    ],
  );

  try {
    await page.goto(`/workflows/${workflow.id}`);
    await expect(page.locator(".vue-flow__node")).toHaveCount(2);
    await page.getByRole("button", { name: "Properties", exact: true }).click();
    const panel = page.locator(".properties-panel");
    const errorText = panel.locator("text=Temperature must be a number from 0 to 2");

    // 1. LLM Node: type 3 -> inline error -> blur restores 0.7
    await page.locator('.vue-flow__node[data-id="llm-node"]').click();
    const llmTemp = page.locator("#llm-temperature");
    await expect(llmTemp).toBeVisible();
    await expect(llmTemp).toHaveValue("0.7");

    await llmTemp.click();
    await llmTemp.fill("");
    await llmTemp.pressSequentially("3");
    await expect(errorText).toBeVisible();

    await llmTemp.blur();
    await expect(llmTemp).toHaveValue("0.7");
    await expect(errorText).toHaveCount(0);

    // 2. Agent Node: type 25 -> inline error -> blur restores 0.4 (must not leave 2 saved)
    await page.locator('.vue-flow__node[data-id="agent-node"]').click();
    const agentTemp = page.locator("#agent-temperature");
    await expect(agentTemp).toBeVisible();
    await expect(agentTemp).toHaveValue("0.4");

    await agentTemp.click();
    await agentTemp.fill("");
    await agentTemp.pressSequentially("25");
    await expect(errorText).toBeVisible();

    await agentTemp.blur();
    await expect(agentTemp).toHaveValue("0.4");
    await expect(errorText).toHaveCount(0);

    // Save workflow and verify stored temperatures did not change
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

    const llm = body.nodes.find((n) => n.id === "llm-node");
    expect(llm?.data.temperature).toBe(0.7);

    const agent = body.nodes.find((n) => n.id === "agent-node");
    expect(agent?.data.temperature).toBe(0.4);
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});
