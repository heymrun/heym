import { expect, test, type Locator, type Page } from "@playwright/test";

import { expectInsideViewport, prepareAuthenticatedPage } from "./support";

const tab = (page: Page, id: string): Locator => page.locator(`[data-tab-id="${id}"]`);
const picture = (page: Page): Locator =>
  page.locator('img[src^="/features/nav/"]:not(.showcase-panel img)');

test.beforeEach(async ({ page }) => {
  await prepareAuthenticatedPage(page);
  await page.goto("/");
  await expect(tab(page, "workflows")).toBeVisible();
});

test("resting on a tab shows its page and one sentence under the menu", async ({ page }) => {
  await tab(page, "board").hover();
  await expect(picture(page)).toHaveAttribute("src", "/features/nav/board-dark.webp");
  await expect(page.getByRole("tooltip")).toHaveText(
    "Move cards across columns, and each column runs its workflows on them.",
  );
  await expect
    .poll(() => picture(page).evaluate((image: HTMLImageElement) => image.naturalWidth))
    .toBe(768);
  const menu = (await page.locator(".tab-container").boundingBox())!;
  const card = await expectInsideViewport(picture(page), page.viewportSize()!.width);
  expect(card.y).toBeGreaterThanOrEqual(menu.y + menu.height);

  await tab(page, "traces").hover();
  await expect(picture(page)).toHaveCount(1);
  await expect(picture(page)).toHaveAttribute("src", "/features/nav/traces-dark.webp");
  await page.keyboard.press("Escape");
  await expect(picture(page)).toHaveCount(0);
});

test("a click opens the page without the card, and the open tab has none", async ({ page }) => {
  await tab(page, "chat").hover();
  await expect(picture(page)).toBeVisible();
  await tab(page, "chat").click();
  await expect(page).toHaveURL(/\/chats/);
  await expect(picture(page)).toHaveCount(0);

  await tab(page, "analytics").hover();
  await expect(picture(page)).toHaveAttribute("src", "/features/nav/analytics-dark.webp");
  await tab(page, "chat").hover();
  await expect(picture(page)).toHaveCount(0);
});
