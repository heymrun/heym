import { createSSRApp, h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import AgentSuiteHeader from "./AgentSuiteHeader.vue";

describe("AgentSuiteHeader suite name input", () => {
  it("stops the suite name at 255 characters like the Board, Chat and Dashboard name fields", async () => {
    const app = createSSRApp({
      render: () => h(AgentSuiteHeader, { name: "My suite", workflowId: "" }),
    });
    const html = await renderToString(app);

    expect(html).toContain('data-testid="agent-suite-name"');
    expect(html).toMatch(/<input[^>]*maxlength="255"[^>]*data-testid="agent-suite-name"/);
  });
});
