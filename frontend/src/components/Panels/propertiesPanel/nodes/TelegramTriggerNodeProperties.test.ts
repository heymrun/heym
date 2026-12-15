import { createSSRApp, h, ref, type Component } from "vue";
import { describe, expect, it, vi } from "vitest";
import { renderToString } from "vue/server-renderer";

import type { NodeData, NodeType } from "@/types/workflow";

const mockSelectedNode = ref<{ id: string; type: NodeType; data: NodeData } | null>(null);

vi.mock("../usePropertiesPanelController", () => ({
  usePropertiesPanelContext: () => ({
    selectedNode: mockSelectedNode,
    telegramTriggerWebhookUrl: ref("https://example.com/api/telegram/webhook/n1"),
    copyTelegramWebhookUrl: vi.fn(),
    telegramTriggerCredentialOptions: ref([{ value: "cred-1", label: "Bot Credential" }]),
    updateNodeData: vi.fn(),
  }),
}));

import TelegramTriggerNodeProperties from "./TelegramTriggerNodeProperties.vue";

async function renderPanel(component: Component, type: NodeType, data: NodeData): Promise<string> {
  mockSelectedNode.value = { id: "n1", type, data };
  const app = createSSRApp({ render: () => h(component) });
  return renderToString(app);
}

describe("TelegramTriggerNodeProperties webhook secret copy", () => {
  it("warns that requests are rejected when no credential is selected", async () => {
    const html = await renderPanel(TelegramTriggerNodeProperties, "telegramTrigger", {
      label: "telegramEvent",
      credentialId: "",
    });

    expect(html).toContain("No Telegram credential set — incoming webhook requests will be rejected");
    expect(html).not.toContain("bot-specific verification is disabled");
    expect(html).toContain("setWebhook");
    expect(html).toContain("secret_token");
  });

  it("states that a Webhook Secret Token is required when a credential is selected", async () => {
    const html = await renderPanel(TelegramTriggerNodeProperties, "telegramTrigger", {
      label: "telegramEvent",
      credentialId: "cred-1",
    });

    expect(html).toContain(
      "Requires a Webhook Secret Token on this credential to accept incoming webhooks.",
    );
    expect(html).not.toContain("optionally verifies");
    expect(html).toContain("pass the same");
    expect(html).toContain("secret_token");
  });
});
