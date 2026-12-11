import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test.describe("local advertising planning", () => {
  test.skip(process.env.SELLERPILOT_TEST_PLANNING !== "1", "Requires an isolated seeded Demo database.");
  test.setTimeout(90_000);

  test("saves spending settings and shows a budget allocation", async ({ page }) => {
    await page.goto("/budget-optimizer");
    await expect(page.getByRole("heading", { name: "Campaign budget planning" })).toBeVisible();
    await page.getByText("Budget settings", { exact: true }).click();
    await expect(page.getByLabel("Daily account limit (paise)")).not.toHaveValue("");
    await page.getByRole("button", { name: "Save budget settings" }).click();
    await expect(page.getByText("Settings saved.", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Generate allocation" }).click();
    await expect(page.getByRole("heading", { name: "Before and after" }).first()).toBeVisible();
    await expect(page.getByText("Effective daily planning cap").first()).toBeVisible();
    const report = await new AxeBuilder({ page }).include("main").withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
    expect(report.violations).toEqual([]);
  });

  test("reviews attributed search terms on mobile and links through the Recommendation Centre", async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await page.goto("/negative-keywords");
    await expect(page.getByRole("heading", { name: "Search-term review" })).toBeVisible();
    await expect(page.getByText(/12 search-term and ad-group combinations|\d+ search-term and ad-group combinations/)).toBeVisible();
    await page.getByText("Search protection and harvesting settings", { exact: true }).click();
    await page.getByLabel("Protected keywords").fill("bold brew");
    await page.getByRole("button", { name: "Save negation settings" }).click();
    await expect(page.getByText("Settings saved.", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Generate search-term review" }).click();
    await expect(page.getByRole("heading", { name: "Search-term findings" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Approvals and activity" })).toBeVisible();
    expect(await page.locator("body").evaluate((body) => body.scrollWidth)).toBeLessThanOrEqual(375);
    await page.goto("/recommendations");
    await expect(page.getByRole("heading", { name: "Optimization recommendations" })).toBeVisible();
  });
});
