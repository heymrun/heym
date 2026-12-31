import { expect, test, type Locator, type Page } from "@playwright/test";

import { prepareAuthenticatedPage } from "./support";

const picture = (page: Page, name: string): Locator =>
  page.locator(`.doc-content img[src="/features/nav/${name}-light.webp"]`);

async function expectLoaded(image: Locator): Promise<void> {
  await image.scrollIntoViewIfNeeded();
  await expect
    .poll(() => image.evaluate((element: HTMLImageElement) => element.naturalWidth))
    .toBeGreaterThan(0);
}

for (const [slug, title, name] of [
  ["board-tab", "Kanban Board", "board"],
  ["alerts-tab", "Alerts", "alerts"],
  ["dashboard-tab", "Dashboard", "dashboard"],
]) {
  test(`opens the ${title} documentation and shows its picture`, async ({ page }) => {
    await prepareAuthenticatedPage(page);
    await page.goto("/docs");

    const navigation = page.getByRole("navigation", { name: "Documentation navigation" });
    await navigation.getByRole("link", { name: title, exact: true }).click();
    await expect(page).toHaveURL(`/docs/tabs/${slug}`);

    await expect(picture(page, name)).toBeVisible();
    await expect(picture(page, name)).toHaveAttribute("alt", /\S/);
    await expectLoaded(picture(page, name));
  });
}

test("includes the Board, Alerts and Dashboard pictures in the features reference", async ({ page }) => {
  await prepareAuthenticatedPage(page);
  await page.goto("/docs/reference/features");

  for (const name of ["board", "alerts", "dashboard"]) {
    await expectLoaded(picture(page, name));
  }
});
