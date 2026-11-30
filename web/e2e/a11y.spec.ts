import { expect, test } from "@playwright/test";

test("keyboard: the first Tab stop skips to the content, and a page change moves focus and the title", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveTitle("Runs · quollity surface");
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to content" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator("main")).toBeFocused();
  await page.getByRole("link", { name: "Models" }).click();
  await expect(page).toHaveTitle("Models · quollity surface");
  await expect(page.locator("main")).toBeFocused();
  await page.goto("/nowhere");
  await expect(page.getByRole("heading", { name: "No such page" })).toBeVisible();
});
