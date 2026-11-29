import { createSSRApp, h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import { formatMessageTime } from "@/lib/messageTime";

import ChatMessageTime from "./ChatMessageTime.vue";

interface TimeProps {
  createdAt: string;
  repliedFrom?: string | null;
  align?: "start" | "end";
}

async function render(props: TimeProps): Promise<string> {
  return renderToString(createSSRApp({ render: () => h(ChatMessageTime, props) }));
}

function decode(html: string): string {
  return html.replace(/&lt;/g, "<").replace(/&#39;/g, "'").replace(/&amp;/g, "&");
}

describe("ChatMessageTime", () => {
  const sentAt = new Date(Date.now() - 60_000);
  const sent = sentAt.toISOString();
  const replied = new Date(sentAt.getTime() + 48_000).toISOString();

  it("renders the browser-local time in a machine-readable time element", async () => {
    const html = decode(await render({ createdAt: sent }));

    expect(html).toContain(`<time datetime="${sent}"`);
    expect(html).toContain(`>${formatMessageTime(sent)}</time>`);
    expect(html).toContain('data-testid="chat-message-time"');
    expect(html).not.toContain("·");
  });

  it("adds how long a reply took, with the separator as text", async () => {
    const html = decode(await render({ createdAt: replied, repliedFrom: sent }));

    expect(html).toContain('title="Replied in 48s"> · 48s</span>');
  });

  it("aligns under the bubble it belongs to", async () => {
    expect(await render({ createdAt: sent, align: "end" })).toContain("text-right");
    expect(await render({ createdAt: sent })).toContain("text-left");
  });

  it("renders nothing without a valid time", async () => {
    expect(await render({ createdAt: "not a date" })).not.toContain("<time");
  });
});
