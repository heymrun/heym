import { expect, test, type Page } from "@playwright/test";

import { prepareAuthenticatedPage } from "./support";

async function openClarification(page: Page, questions: unknown[]): Promise<() => string> {
  await prepareAuthenticatedPage(page);
  const conversationId = "11111111-1111-4111-8111-111111111121";
  const credentialId = "22222222-2222-4222-8222-222222222221";
  const now = new Date().toISOString();
  const conversation = {
    id: conversationId,
    title: "Clarification choices",
    is_pinned: false,
    is_running: false,
    has_unread: false,
    last_credential_id: credentialId,
    last_model: "gpt-4o",
    created_at: now,
    updated_at: now,
  };
  const messages = [{
    id: "33333333-3333-4333-8333-333333333331",
    role: "assistant",
    content: ["Please clarify the workflow.", "```heym-clarify", JSON.stringify({ questions }), "```"].join("\n"),
    created_at: now,
  }];
  let submitted = "";

  await page.route("**/api/credentials/llm", async (route) => {
    await route.fulfill({ json: [{
      id: credentialId, name: "Mock OpenAI", type: "openai", created_at: now,
    }] });
  });
  await page.route(`**/api/credentials/${credentialId}/models`, async (route) => {
    await route.fulfill({ json: [{ id: "gpt-4o", name: "GPT-4o", is_reasoning: false }] });
  });
  await page.route(/\/api\/chats(?:\/|$)/, async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/chats") {
      await route.fulfill({ json: { conversations: [conversation] } });
    } else if (path === `/api/chats/${conversationId}`) {
      await route.fulfill({ json: { ...conversation, messages, queued_messages: [] } });
    } else if (path.endsWith("/messages")) {
      const body = route.request().postDataJSON() as { content: string };
      submitted = body.content;
      const userMessage = {
        id: "44444444-4444-4444-8444-444444444441",
        role: "user",
        content: submitted,
        created_at: now,
      };
      messages.push(userMessage);
      await route.fulfill({
        status: 202,
        json: { conversation_id: conversationId, status: "started", user_message: userMessage },
      });
    } else if (path.endsWith("/stream")) {
      await route.fulfill({
        headers: { "content-type": "text/event-stream" },
        body: 'data: {"type":"done"}\n\n',
      });
    } else if (path.endsWith("/read")) {
      await route.fulfill({ status: 204 });
    } else if (path.endsWith("/context-summary")) {
      await route.fulfill({ json: { used: 0, limit: 128000, breakdown: {} } });
    } else {
      await route.fulfill({ json: { prompts: [] } });
    }
  });

  await page.goto(`/chats/${conversationId}`);
  await expect(page.getByTestId("chat-model-selector").getByRole("combobox")).toHaveValue("GPT-4o");
  return () => submitted;
}

test("every chat question accepts Other even without allowOther or with it disabled", async ({ page }) => {
  const questions = [
    {
      id: "smtp",
      text: "Which SMTP credential should send the notification email?",
      type: "single",
      options: ["enterprise", "support"],
    },
    {
      id: "outputs",
      text: "Which outputs are needed?",
      type: "multi",
      options: ["Email", "Slack"],
      allowOther: false,
    },
    { id: "note", text: "What should the message say?", type: "text", allowOther: true },
    {
      id: "subject",
      text: "Which email subject should I use?",
      type: "single",
      options: ["Notification"],
      allowOther: false,
      optional: true,
    },
  ];
  const submitted = await openClarification(page, questions);
  const card = page.locator(".clarify-card");
  const submit = card.getByRole("button", { name: "Submit answers" });
  await expect(card.getByRole("textbox")).toHaveCount(1);
  await expect(card.getByRole("button", { name: "Other", exact: true })).toHaveCount(3);
  await expect(submit).toBeDisabled();

  const smtpQuestion = card.getByRole("group", { name: questions[0].text });
  const smtpOther = smtpQuestion.getByRole("button", { name: "Other", exact: true });
  const smtp = card.getByRole("textbox", { name: questions[0].text });
  await expect(smtp).toHaveCount(0);
  const enterprise = card.getByRole("button", { name: "enterprise", exact: true });
  await enterprise.click();
  await expect(enterprise).toHaveClass(/active/);
  await smtpOther.click();
  await expect(smtp).toBeFocused();
  await expect(smtpOther).toHaveAttribute("aria-expanded", "true");
  await expect(smtp).toHaveAttribute("placeholder", "Other…");
  await smtp.fill("Use a different sender");
  await expect(enterprise).not.toHaveClass(/active/);
  // Picking a chip closes Other; opening it again starts with an empty answer.
  await enterprise.click();
  await expect(smtp).toHaveCount(0);
  await expect(smtpOther).toHaveAttribute("aria-expanded", "false");
  await smtpOther.click();
  await expect(smtp).toHaveValue("");
  await smtp.fill("Use the billing SMTP credential");

  const email = card.getByRole("button", { name: "Email", exact: true });
  await email.click();
  await card.getByRole("group", { name: questions[1].text })
    .getByRole("button", { name: "Other", exact: true }).click();
  await card.getByRole("textbox", { name: questions[1].text }).fill("SMS");
  await expect(email).toHaveClass(/active/);
  const note = card.getByRole("textbox", { name: questions[2].text });
  await expect(note).toHaveAttribute("placeholder", "Your answer");
  await note.fill("   ");
  await expect(submit).toBeDisabled();
  await note.fill("Notify when finished");
  const optionalOther = card.getByRole("group", { name: questions[3].text })
    .getByRole("button", { name: "Other", exact: true });
  await optionalOther.click();
  const subject = card.getByRole("textbox", { name: questions[3].text });
  await expect(subject).toHaveAttribute("placeholder", "Other… (optional)");
  await subject.fill("Custom subject");
  await optionalOther.click();
  await expect(subject).toHaveCount(0);
  await expect(submit).toBeEnabled();
  await submit.click();

  await expect.poll(submitted).toBe([
    "[Plan answers]",
    `- ${questions[0].text} → Other: "Use the billing SMTP credential"`,
    `- ${questions[1].text} → Email, Other: "SMS"`,
    `- ${questions[2].text} → Other: "Notify when finished"`,
    `- ${questions[3].text} → (skipped)`,
  ].join("\n"));
  for (const question of questions.slice(0, 3)) {
    await expect(card.getByRole("textbox", { name: question.text })).toBeDisabled();
  }
  await expect(optionalOther).toBeDisabled();
});

test("Chat opens the existing vector store form and resumes with the created store", async ({ page }) => {
  const credentialId = "55555555-5555-4555-8555-555555555555";
  const existingId = "66666666-6666-4666-8666-666666666666";
  const storeId = "77777777-7777-4777-8777-777777777777";
  const createRequests: unknown[] = [];
  await page.route("**/api/credentials/by-type/*", async (route) => {
    const pgvector = new URL(route.request().url()).pathname.endsWith("/pgvector");
    await route.fulfill({ json: pgvector ? [{ id: credentialId, name: "Company Postgres", type: "pgvector" }] : [] });
  });
  await page.route("**/api/vector-stores", async (route) => {
    createRequests.push(route.request().postDataJSON());
    await route.fulfill({ status: 201, json: { id: storeId, name: "Support manuals" } });
  });
  await page.route(`**/api/vector-stores/${existingId}`, (route) => route.fulfill({
    json: { id: existingId, name: "Company handbook" },
  }));

  const question = "Which knowledge base should the workflow search?";
  const submitted = await openClarification(page, [{
    id: "rag",
    text: question,
    type: "single",
    options: [
      { label: "Company handbook", knowledgeBase: { id: existingId } },
      { label: "Create Vector Store", createKnowledgeBase: true },
    ],
  }]);
  const card = page.getByRole("group", { name: question });
  const create = card.getByRole("button", { name: "Create Vector Store" });
  const submit = page.getByRole("button", { name: "Submit answers" });
  await card.getByRole("button", { name: "Company handbook" }).click();
  await expect(submit).toBeEnabled();
  await create.click();
  const dialog = page.getByRole("dialog", { name: "New Vector Store" });
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(create).toBeFocused();
  await expect(card.getByRole("button", { name: "Company handbook" })).toHaveClass(/active/);
  expect(createRequests).toEqual([]);

  await create.click();
  await dialog.getByRole("textbox", { name: /^Name/ }).fill("Support manuals");
  await dialog.getByRole("textbox", { name: "Description" }).fill("Internal support documents");
  await dialog.getByRole("combobox", { name: /^Database/ }).selectOption("pgvector");
  await dialog.getByRole("combobox", { name: /^Credential/ }).selectOption(credentialId);
  await dialog.getByRole("textbox", { name: "Collection Name (optional)" }).fill("support_manuals");
  await dialog.getByRole("button", { name: "Create", exact: true }).click();

  await expect(card.getByRole("button", { name: "Support manuals" })).toHaveClass(/active/);
  expect(createRequests).toEqual([{
    name: "Support manuals",
    description: "Internal support documents",
    credential_id: credentialId,
    collection_name: "support_manuals",
  }]);
  await submit.click();
  await expect.poll(submitted).toContain(`Created knowledge base "Support manuals" (id ${storeId})`);
});

test("a knowledge base whose access was revoked cannot be submitted", async ({ page }) => {
  const unavailableId = "88888888-8888-4888-8888-888888888888";
  await page.route(`**/api/vector-stores/${unavailableId}`, (route) => route.fulfill({
    status: 404, json: { detail: "Vector store not found" },
  }));
  const submitted = await openClarification(page, [{
    id: "rag",
    text: "Which knowledge base should the workflow search?",
    type: "single",
    options: [{ label: "Previously shared handbook", knowledgeBase: { id: unavailableId } }],
  }]);

  await page.getByRole("button", { name: "Previously shared handbook" }).click();
  await expect(page.getByRole("alert")).toContainText("This knowledge base is unavailable.");
  await expect(page.getByRole("button", { name: "Submit answers" })).toBeDisabled();
  expect(submitted()).toBe("");
});

test("a new browser agent shows how to get the cookies and keeps them out of the chat", async ({ page }) => {
  const question = "Set up the browser agent?";
  const submitted = await openClarification(page, [{
    id: "agent",
    text: question,
    type: "single",
    options: [
      { label: "Set it up", create: { type: "browser_session", name: `Shop Bot ${Date.now()}` } },
      { label: "Cancel" },
    ],
  }]);
  const card = page.getByRole("group", { name: question });
  const guide = card.getByRole("region", { name: "How to get your cookies" });

  // On screen before anything is clicked, and gone when the user does not want an agent.
  await expect(guide.getByRole("listitem")).toHaveCount(4);
  await expect(guide.getByRole("link", { name: "cookie-editor.com" })).toHaveAttribute("href", "https://cookie-editor.com/");
  await card.getByRole("button", { name: "Cancel", exact: true }).click();
  await expect(guide).toHaveCount(0);
  await card.getByRole("button", { name: "Set it up" }).click();
  await expect(page.getByRole("button", { name: "Submit answers" })).toBeDisabled();

  await card.getByRole("button", { name: "Set up the browser agent…" }).click();
  const dialog = page.getByRole("dialog");
  const create = dialog.getByRole("button", { name: "Create", exact: true });
  await dialog.getByLabel("Website address").fill("https://shop.example.com");
  await dialog.getByLabel("Session cookies").fill("sid=abc");
  await expect(dialog.getByRole("status")).toContainText("This is not valid JSON");
  await expect(create).toBeDisabled();
  await dialog.getByLabel("Session cookies").fill(JSON.stringify([
    { name: "sid", value: "e2e-session-value", domain: ".example.com", path: "/", secure: true },
    { name: "empty", value: "", domain: ".example.com" },
  ]));
  await expect(dialog.getByRole("status")).toContainText("1 cookie ready. 1 without a name or a value is left out.");
  const saved = page.waitForResponse((response) =>
    response.url().endsWith("/api/credentials") && response.request().method() === "POST");
  await create.click();
  const credential = await (await saved).json() as { id: string; name: string; masked_value: string };
  expect(credential.masked_value).toBe("shop.example.com (1 cookie)");
  expect(JSON.stringify(credential)).not.toContain("e2e-session-value");

  await expect(guide).toHaveCount(0);
  await page.getByRole("button", { name: "Submit answers" }).click();
  await expect.poll(submitted).toContain(`Created credential "${credential.name}" (browser_session)`);
  expect(submitted()).not.toContain("e2e-session-value");
});
