import { mkdirSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { expect, test } from "@playwright/test";

import { ANSWERS, CHAT_ID, EDITOR_ID, NOW } from "./nav-previews.data";
import { prepareAuthenticatedPage } from "./support";

/**
 * Makes the pictures of the cards under the dashboard menu, the page guide and the documentation:
 * `bun run nav-previews`, or `bun run nav-previews -g "board"` for one page. It needs no backend.
 * Run it again when a page changes its look, and check the pictures before committing them.
 */
const OUT = fileURLToPath(new URL("../public/features/nav/", import.meta.url));
const VIEW = { width: 1024, height: 640 };
/** The pages that need more room, in the same shape. */
const WIDE = { width: 1280, height: 800 };
const WIDE_TABS = ["dashboard", "evals", "vectorstores", "editor"];
/** What floats over every page. */
const FLOATING = ".quick-workflow-drawer, .quick-drawer-trigger, .showcase-panel, .fixed { display: none !important }";
const PICTURE = { width: 768, height: 480 };
const PAGES: Record<string, string> = {
  workflows: "/", evals: "/evals", chat: `/chats/${CHAT_ID}`, docs: "/docs", editor: `/workflows/${EDITOR_ID}`,
};
/** The pages without the dashboard menu: what has to be there, and the picture starts under the header. */
const READY: Record<string, string> = {
  docs: ".docs-sidebar",
  editor: ".vue-flow__node >> nth=5",
};
const TABS = [
  "workflows", "board", "schedules", "traces", "alerts", "mcp", "chat", "analytics", "datatable",
  "dashboard", "vectorstores", "globalvariables", "templates", "drive", "credentials", "evals",
  "teams", "logs", "docs", "editor",
];

for (const tab of TABS) {
  for (const theme of ["light", "dark"]) {
    test(`${tab} ${theme}`, async ({ page }) => {
      const view = WIDE_TABS.includes(tab) ? WIDE : VIEW;
      const unanswered = new Set<string>();
      await page.clock.install({ time: NOW });
      await prepareAuthenticatedPage(page);
      await page.addInitScript((chosen) => localStorage.setItem("theme", chosen), theme);
      await page.route(/^http:\/\/[^/]+\/api\//, (route) => {
        const { pathname } = new URL(route.request().url());
        if (!(pathname in ANSWERS)) unanswered.add(`${route.request().method()} ${pathname}`);
        return route.fulfill({ json: ANSWERS[pathname] ?? [] });
      });
      await page.setViewportSize({ width: view.width, height: view.height + 260 });
      await page.goto(PAGES[tab] ?? `/?tab=${tab}`);
      await page.addStyleTag({ content: FLOATING });
      const above = page.locator(tab in READY ? "header" : ".tab-container").first();
      await expect(above).toBeVisible();
      if (tab in READY) await expect(page.locator(READY[tab])).toBeVisible();
      await page.waitForLoadState("networkidle");
      if (tab === "editor") {
        // Without the run panel, the workflow is large enough to read in a small picture.
        await page.locator(".panel-toggle-right").click();
        await page.waitForTimeout(500);
        await page.locator(".vue-flow__controls-fitview").click();
        await page.mouse.move(0, 0);
      }
      await page.waitForTimeout(1000);

      const bar = (await above.boundingBox())!;
      const png = await page.screenshot({
        clip: { x: 0, y: bar.y + bar.height, ...view },
        animations: "disabled",
      });
      const webp = await page.evaluate(async ({ source, width, height }) => {
        const blob = await (await fetch(source)).blob();
        const image = await createImageBitmap(blob, {
          resizeWidth: width, resizeHeight: height, resizeQuality: "high",
        });
        const canvas = Object.assign(document.createElement("canvas"), { width, height });
        canvas.getContext("2d")!.drawImage(image, 0, 0);
        return canvas.toDataURL("image/webp", 0.8);
      }, { source: `data:image/png;base64,${png.toString("base64")}`, ...PICTURE });
      mkdirSync(OUT, { recursive: true });
      writeFileSync(`${OUT}${tab}-${theme}.webp`, Buffer.from(webp.split(",")[1], "base64"));
      if (unanswered.size) console.log(`${tab}: no data for ${[...unanswered].join(", ")}`);
    });
  }
}
