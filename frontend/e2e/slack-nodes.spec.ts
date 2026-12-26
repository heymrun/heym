import { expect, test } from "@playwright/test";
import type { Locator, Page } from "@playwright/test";

import {
  createWorkflow,
  deleteCredential,
  deleteWorkflow,
  expectOk,
  prepareAuthenticatedPage,
} from "./support";

const CHANNELS = [
  { id: "C0SUPPORT1", name: "support", is_private: false, is_member: true },
  { id: "C0SALES123", name: "sales", is_private: true, is_member: false },
];

async function createSlackBot(page: Page, name: string): Promise<string> {
  const response = await page.request.post("/api/credentials", {
    data: {
      name: `${name} ${Date.now()}`,
      type: "slack_bot",
      config: { bot_token: "xoxb-test", signing_secret: "test-secret" },
    },
  });
  await expectOk(response);
  return ((await response.json()) as { id: string }).id;
}

async function openNode(page: Page, workflowId: string, nodeId: string): Promise<Locator> {
  await page.goto(`/workflows/${workflowId}`);
  await expect(page.locator(".vue-flow__node")).toHaveCount(1);
  await page.getByRole("button", { name: "Properties", exact: true }).click();
  await page.locator(`.vue-flow__node[data-id="${nodeId}"]`).click();
  return page.locator(".properties-panel");
}

async function savedData(page: Page, workflowId: string): Promise<Record<string, unknown>> {
  const response = await page.request.get(`/api/workflows/${workflowId}`);
  await expectOk(response);
  const workflow = (await response.json()) as { nodes: { data: Record<string, unknown> }[] };
  return workflow.nodes[0].data;
}

test.beforeEach(async ({ page }) => {
  await prepareAuthenticatedPage(page);
  await page.route("**/api/slack/bot/*/channels", (route) => route.fulfill({ json: { channels: CHANNELS } }));
});

test("Slack Trigger limits mentions to chosen channels", async ({ page }) => {
  const credentialId = await createSlackBot(page, "Mentions Bot");
  const workflow = await createWorkflow(page, `Slack Mentions ${Date.now()}`, [
    {
      id: "slack-trigger",
      type: "slackTrigger",
      position: { x: 120, y: 160 },
      data: { label: "slackEvent", credentialId, slackEventScope: "all" },
    },
  ]);

  try {
    const panel = await openNode(page, workflow.id, "slack-trigger");
    const field = panel.getByTestId("slack-mention-channels");
    await expect(panel.getByText("Start on", { exact: true })).toBeVisible();
    await expect(field).toHaveCount(0);

    await panel.locator("select").filter({ hasText: "Mentions of the bot" }).selectOption("mentions");
    await expect(field).toContainText("empty means every channel");

    const list = field.getByLabel("Channels (optional)");
    await list.fill("#sales");
    await field.getByRole("combobox").click();
    await expect(page.getByRole("option", { name: "#sales" })).toHaveCount(0);
    await page.getByRole("option", { name: "#support" }).click();
    await expect(list).toHaveValue("#sales, C0SUPPORT1");
    await expect(field).toContainText("Only mentions in #sales, #support start a run.");

    await list.fill("C0SUPPORT1, #typo");
    await expect(field).toContainText("Not found in this workspace: #typo");

    await list.fill("C0SUPPORT1");
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect
      .poll(async () => (await savedData(page, workflow.id)).slackMentionChannels)
      .toBe("C0SUPPORT1");
  } finally {
    await deleteWorkflow(page, workflow.id);
    await deleteCredential(page, credentialId);
  }
});

test("Slack message can be sent with another name and logo", async ({ page }) => {
  const credentialId = await createSlackBot(page, "Send As Bot");
  const workflow = await createWorkflow(page, `Slack Send As ${Date.now()}`, [
    {
      id: "slack",
      type: "slack",
      position: { x: 120, y: 160 },
      data: {
        label: "slack",
        credentialId,
        slackOperation: "sendMessage",
        slackChannel: "#support",
        message: "Hello",
      },
    },
  ]);

  try {
    const panel = await openNode(page, workflow.id, "slack");
    const sendAs = panel.getByRole("checkbox", { name: "Send as" });
    await expect(sendAs).not.toBeChecked();
    await expect(panel.getByText("Name (optional)")).toHaveCount(0);

    await sendAs.check();
    await expect(panel.getByText("chat:write.customize")).toBeVisible();
    await panel.getByPlaceholder("Support Desk").fill("Release Notes");
    await panel.getByPlaceholder("https://example.com/logo.png or :robot_face:").fill(":rocket:");
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect
      .poll(async () => {
        const { slackSendAs, slackSenderName, slackSenderIcon } = await savedData(page, workflow.id);
        return { slackSendAs, slackSenderName, slackSenderIcon };
      })
      .toEqual({ slackSendAs: true, slackSenderName: "Release Notes", slackSenderIcon: ":rocket:" });

    await sendAs.uncheck();
    await expect(panel.getByText("Name (optional)")).toHaveCount(0);
    await expect(panel.getByText("Logo (optional)")).toHaveCount(0);
  } finally {
    await deleteWorkflow(page, workflow.id);
    await deleteCredential(page, credentialId);
  }
});
