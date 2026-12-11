import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test("forecasts stock, tracks an observed ASIN, and approves a price without dispatch", async ({ page }) => {
  test.skip(process.env.SELLERPILOT_TEST_OPERATIONS !== "1", "Requires a disposable seeded Demo database.");
  test.setTimeout(120_000);
  await page.goto("/inventory");
  const inventory = page.getByRole("region", { name: "SKU inventory table" });
  await expect(inventory.getByRole("button", { name: "BB-CL100" })).toBeVisible();
  await inventory.getByRole("button", { name: "BB-CL100" }).click();
  await expect(page.getByRole("heading", { name: "Replenishment plan" })).toBeVisible();
  await expect(page.getByRole("img", { name: "Daily fulfillable stock and units sold" })).toBeVisible();
  await page.getByText("Supplier and inventory policy", { exact: true }).click();
  await page.getByLabel("Supplier lead time (days)").fill("12");
  await page.getByRole("button", { name: "Save inventory policy" }).click();
  await expect(page.getByText("Inventory policy saved.")).toBeVisible();

  await page.goto("/competitors");
  await page.getByLabel("Competitor ASIN", { exact: true }).fill("DEMOCP0001");
  await page.getByRole("button", { name: "Track ASIN" }).click();
  await expect(page.getByRole("heading", { name: "Price history · DEMOCP0001" })).toBeVisible();
  await expect(page.getByText("Demo Highland Instant Coffee").first()).toBeVisible();
  await expect(page.getByRole("img", { name: "DEMOCP0001 observed price history" })).toBeVisible();

  await page.goto("/pricing");
  await page.getByLabel("Proposed unit price").fill("950");
  await page.getByLabel("Optional comparison ASIN").selectOption("DEMOCP0001");
  await page.getByRole("button", { name: "Preview price scenario" }).click();
  await expect(page.getByText("Price scenario calculated.")).toBeVisible();
  await expect(page.getByText(/Comparison source Synthetic market observation/)).toBeVisible();
  const approve = page.getByRole("button", { name: "Approve price proposal" });
  await expect(approve).toBeDisabled();
  await page.getByLabel("I approve this local price proposal").check();
  await approve.click();
  await expect(page.getByText("Price proposal approved locally.")).toBeVisible();
  const history = page.getByRole("region", { name: "Approved price proposals" });
  await expect(history.getByRole("cell", { name: "Approved locally" })).toBeVisible();
  await page.getByRole("button", { name: /Notifications/ }).click();
  await expect(page.getByText("Inventory, price and contribution alerts from local observations.")).toBeVisible();
  await page.keyboard.press("Escape");

  await page.setViewportSize({ width: 375, height: 812 });
  for (const path of ["/inventory", "/pricing", "/competitors"]) {
    await page.goto(path);
    await expect(page.getByText("Demo mode", { exact: true }).first()).toBeVisible();
    expect(await page.locator("body").evaluate((body) => body.scrollWidth), path).toBeLessThanOrEqual(375);
    const audit = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
    expect(audit.violations.map(({ id, nodes }) => ({ id, targets: nodes.map((node) => node.target) })), path).toEqual([]);
  }
});
