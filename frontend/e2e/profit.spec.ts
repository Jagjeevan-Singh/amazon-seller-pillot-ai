import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test("compares product profit, simulates scenarios, exports results and saves a cost version", async ({ page }) => {
  test.skip(process.env.SELLERPILOT_TEST_PROFIT !== "1", "Requires a disposable seeded Demo workspace");
  await page.goto("/profit");
  await expect(page.getByRole("heading", { level: 1, name: "Profit Intelligence" })).toBeVisible();
  const comparison = page.getByRole("region", { name: "Product comparison" });
  await expect(comparison.getByRole("button", { name: "Classic Roast" })).toBeVisible();
  await comparison.getByRole("button", { name: "ASIN", exact: true }).click();
  await expect(comparison.getByRole("rowheader", { name: /^DEMOCOF001/ })).toBeVisible();
  for (const [label, extension] of [["CSV", "csv"], ["XLSX", "xlsx"]] as const) {
    const pendingDownload = page.waitForEvent("download");
    await page.getByRole("link", { name: "Export " + label }).click();
    expect((await pendingDownload).suggestedFilename()).toMatch(new RegExp("profit-asin-.*\\." + extension + "$"));
  }
  await comparison.getByRole("button", { name: "SKU", exact: true }).click();
  await comparison.getByRole("button", { name: "Classic Roast" }).click();
  const simulator = page.getByRole("region", { name: "Profitability simulator" });
  await simulator.getByLabel("Selling price / unit (INR)", { exact: true }).fill("850");
  await simulator.getByLabel("Conversion rate (%)", { exact: true }).fill("5");
  await simulator.getByLabel("Override manufacturing / unit (INR)", { exact: true }).fill("100");
  await simulator.getByLabel("Override referral fees (% of sales)", { exact: true }).fill("10");
  await simulator.getByLabel("Override closing fee / order (INR)", { exact: true }).fill("9");
  await simulator.getByRole("button", { name: "Run scenario" }).click();
  await expect(simulator.getByRole("heading", { name: "Scenario result" })).toBeVisible();
  await expect(simulator.getByText("Estimated incremental orders", { exact: true })).toBeVisible();
  await page.getByText("Configure product costs", { exact: true }).click();
  const input = page.getByLabel("Manufacturing / procurement amount (INR)", { exact: true });
  await input.fill("4999");

  const scan = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(scan.violations.map(({ id, nodes }) => ({ id, targets: nodes.map((node) => node.target) }))).toEqual([]);

  await page.getByRole("button", { name: "Save cost profile" }).click();
  await expect(page.getByText("Saved a new cost profile version.", { exact: true })).toBeVisible();
  await expect(page.getByText("Contribution margin is negative for the selected period.", { exact: true })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 850 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});
