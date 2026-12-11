import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test("discovers observed terms, saves a favorite and inspects an ASIN with no evidence", async ({ page }) => {
  test.skip(process.env.SELLERPILOT_TEST_KEYWORDS !== "1", "Requires an isolated seeded Demo database.");
  test.setTimeout(120_000);
  await page.goto("/keywords");
  await expect(page.getByRole("heading", { name: "Keyword opportunity research" })).toBeVisible();
  await page.getByRole("button", { name: "Run keyword research" }).click();
  await expect(page.getByRole("heading", { name: "Keyword evidence table" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Keyword opportunity clusters" })).toBeVisible();
  await page.getByRole("checkbox", { name: "Select keyword instant coffee", exact: true }).check();
  await page.getByRole("button", { name: "Apply bulk action" }).click();
  await expect(page.getByText("Keyword collection updated.")).toBeVisible();
  await page.getByLabel("Keyword filter").selectOption("favorite");
  await expect(page.getByRole("rowheader", { name: /instant coffee/ })).toBeVisible();
  const report = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(report.violations).toEqual([]);

  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/reverse-asin");
  await page.getByLabel("Competitor ASIN").fill("B000000001");
  await page.getByRole("button", { name: "Inspect ASIN" }).click();
  await expect(page.getByRole("heading", { name: "Evidence for B000000001" })).toBeVisible();
  await expect(page.getByText("No supplied association for this ASIN and period.")).toBeVisible();
  expect(await page.locator("body").evaluate((body) => body.scrollWidth)).toBeLessThanOrEqual(375);
});
