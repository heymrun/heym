import { expect, test } from "@playwright/test";

import { createWorkflow, deleteWorkflow, prepareAuthenticatedPage } from "./support";

test("AI Builder passes the selected knowledge base ID back with the plan answers", async ({ page }) => {
  await prepareAuthenticatedPage(page);
  const credentialId = "22222222-2222-4222-8222-222222222221";
  const storeId = "44444444-4444-4444-8444-444444444441";
  const question = "Which knowledge base should the workflow search?";
  const messages: string[] = [];
  await page.route("**/api/credentials/llm", (route) => route.fulfill({
    json: [{ id: credentialId, name: "Mock OpenAI", type: "openai" }],
  }));
  await page.route(`**/api/credentials/${credentialId}/models`, (route) => route.fulfill({
    json: [{ id: "gpt-4o", name: "GPT-4o", is_reasoning: false }],
  }));
  await page.route("**/api/vector-stores", (route) => route.fulfill({
    json: [{ id: storeId, name: "Company handbook", backend: "pgvector", permission: "read" }],
  }));
  await page.route(`**/api/vector-stores/${storeId}`, (route) => route.fulfill({
    json: { id: storeId, name: "Company handbook", permission: "read" },
  }));
  await page.route("**/api/ai/workflow-assistant", async (route) => {
    messages.push((route.request().postDataJSON() as { message: string }).message);
    const questions = [{
      id: "rag",
      text: question,
      type: "single",
      options: [
        { label: "Company handbook", knowledgeBase: { id: storeId } },
        { label: "Create Vector Store", createKnowledgeBase: true },
      ],
    }];
    const graph = {
      nodes: [{
        id: "search",
        type: "rag",
        position: { x: 200, y: 120 },
        data: { label: "searchKnowledge", operation: "search", vectorStoreId: storeId, queryText: "company policy" },
      }],
      edges: [],
    };
    const response = messages.length === 1
      ? [
          "Choose the source for this workflow.",
          "",
          "```heym-clarify",
          JSON.stringify({ questions }),
          "```",
          "",
          "After you choose, the workflow will",
          "",
          "- **Search** for policy passages.",
          "",
          "* Return the matching documents.",
          "",
          "+ Include the source in the answer.",
          "",
          "```text",
          "query",
          "",
          "",
          "",
          "limit",
          "```",
        ].join("\n")
      : ["I'll use the company handbook.", "```json", JSON.stringify(graph), "```"].join("\n");
    await route.fulfill({
      headers: { "content-type": "text/event-stream" },
      body: `data: ${JSON.stringify({ type: "content", text: response })}\n\ndata: {"type":"done"}\n\n`,
    });
  });
  const workflow = await createWorkflow(page, "Knowledge base clarification");

  try {
    await page.goto(`/workflows/${workflow.id}`);
    await page.getByTitle("AI Assistant").click();
    const input = page.getByPlaceholder("What do you want to automate...");
    await expect(input).toBeEnabled();
    await input.fill("Build a workflow that answers questions about company policies.");
    await input.press("Enter");
    const card = page.getByRole("group", { name: question });
    await expect(card.getByRole("button", { name: "Create Vector Store" })).toBeVisible();
    const reply = page.locator(".ai-message.assistant .message-content");
    await expect(reply.locator(":scope > br")).toHaveCount(2);
    const list = reply.getByRole("list");
    const items = list.getByRole("listitem");
    await expect(items).toHaveText([
      "Search for policy passages.",
      "Return the matching documents.",
      "Include the source in the answer.",
    ]);
    const gap = await items.evaluateAll(([first, second]) =>
      second.getBoundingClientRect().top - first.getBoundingClientRect().bottom,
    );
    expect(gap).toBeLessThanOrEqual(3);
    await expect(reply.locator("pre code")).toHaveJSProperty("textContent", "query\n\n\n\nlimit");

    await card.getByRole("button", { name: "Company handbook" }).click();
    await page.getByRole("button", { name: "Submit answers" }).click();
    await expect.poll(() => messages[1]).toContain(`Knowledge base "Company handbook" (id ${storeId})`);

    const node = page.locator('.vue-flow__node[data-id="search"]');
    await expect(node).toBeVisible();
    await page.getByTitle("Close", { exact: true }).click();
    await page.getByRole("button", { name: "Properties", exact: true }).click();
    await node.click();
    const panel = page.locator(".properties-panel");
    await expect(panel.locator(`select:has(option[value="${storeId}"])`)).toHaveValue(storeId);
    await expect(panel.locator('select:has(option[value="pgvector"])')).toHaveValue("pgvector");
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});
