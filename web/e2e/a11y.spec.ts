import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

// WCAG 2.2 A and AA, the rules axe can decide by machine. A clean result here is not a
// conformance claim: keyboard order, reading order and meaning still need a person.
const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

// Soft, so one run lists every page's findings instead of stopping at the first page.
const scan = async (page: Page, where: string) => {
  const { violations } = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  const found = violations.map((v) => `${v.id} x${v.nodes.length}: ${v.nodes[0].target.join(" ")} ${v.nodes[0].failureSummary?.split("\n")[1]?.trim() ?? ""}`);
  expect.soft(found, where).toEqual([]);
};

const LISTS = ["/", "/models", "/evaluation", "/quantisation", "/performance", "/adjudication", "/adjudication/fixture-set"];

for (const scheme of ["light", "dark"] as const) {
  test(`no machine-detectable WCAG 2.2 AA violation on any page (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    for (const path of LISTS) {
      await page.goto(path);
      await expect(page.locator("tbody tr").first()).toBeVisible();
      await scan(page, `${path} (${scheme})`);
    }
    // Detail pages and the compare page are reached by link: their ids are minted by the seed.
    for (const list of ["/", "/evaluation"]) {
      await page.goto(list);
      await page.locator("tbody tr a").first().click();
      await expect(page.locator("dl").first()).toBeVisible();
      await scan(page, `detail from ${list} (${scheme})`);
    }
    await page.goto("/quantisation");
    await page.getByRole("link", { name: "Compare" }).first().click();
    await expect(page.getByText("aligned samples")).toBeVisible();
    await scan(page, `compare (${scheme})`);
    // Opened states: the reason dialog, and a sample's review row.
    await page.goto("/adjudication/fixture-set");
    await page.getByLabel("Reviewer").fill("a11y");
    await page.getByRole("button", { name: "Flag" }).first().click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await scan(page, `reason dialog (${scheme})`);
    await page.keyboard.press("Escape");
    await page.goto("/evaluation");
    await page.locator("tbody tr a").first().click();
    await page.getByRole("button", { name: "Review" }).first().click();
    await scan(page, `sample review row (${scheme})`);
    await page.goto("/runs/does-not-exist");
    await expect(page.getByRole("alert")).toBeVisible();
    await scan(page, `error state (${scheme})`);
  });
}

test("keyboard: the first Tab stop skips to the content, and a page change moves focus and the title", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveTitle("Runs · mlops surface");
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to content" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator("main")).toBeFocused();
  await page.getByRole("link", { name: "Models" }).click();
  await expect(page).toHaveTitle("Models · mlops surface");
  await expect(page.locator("main")).toBeFocused();
  await page.goto("/nowhere");
  await expect(page.getByRole("heading", { name: "No such page" })).toBeVisible();
});
