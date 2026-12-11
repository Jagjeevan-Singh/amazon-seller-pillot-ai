import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test("AMC Demo runs reports, saves SQL and simulates an approved audience", async ({ page }) => {
  test.skip(process.env.SELLERPILOT_TEST_AMC !== "1", "Requires a disposable Demo database.");
  await page.goto("/marketing-cloud");
  await expect(page.getByRole("heading", { level: 1, name: "Amazon Marketing Cloud" })).toBeVisible();
  await expect(page.getByText("Synthetic Demo", { exact: true })).toBeVisible();
  await expect(page.getByRole("cell", { name: "Reached", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Cross-ASIN journey" }).click();
  await expect(page.getByRole("cell", { name: "Demo Dark Roast 100 g" }).first()).toBeVisible();
  await page.getByRole("button", { name: "Open Demo SQL" }).click();
  await page.getByRole("button", { name: "Run Demo query" }).click();
  await expect(page.getByRole("heading", { name: "Query result · Completed" })).toBeVisible();
  await page.getByLabel("Template name").fill("Demo journey review");
  await page.getByRole("button", { name: "Save template" }).click();
  await expect(page.getByText("SQL template saved.")).toBeVisible();
  await page.getByRole("button", { name: "Saved SQL", exact: true }).click();
  await expect(page.getByText("Demo journey review", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Execution history" }).click();
  await page.getByRole("button", { name: "Open run" }).first().click();
  await expect(page.getByRole("heading", { name: "Query result · Completed" })).toBeVisible();

  await page.getByRole("button", { name: "Audience Builder", exact: true }).click();
  const name = "Demo launch " + Date.now();
  await page.getByLabel("Audience name").fill(name);
  await page.getByRole("combobox", { name: "Segment" }).selectOption("cross_product");
  await page.getByRole("combobox", { name: "Lookback" }).selectOption("7");
  await page.getByRole("button", { name: "Create audience preview" }).click();
  const suppressed = page.locator(".amc-row").filter({ hasText: name });
  await expect(suppressed.getByText(/estimate suppressed/i)).toBeVisible();
  await expect(suppressed.getByRole("button", { name: "Approve audience" })).toBeDisabled();

  const approvedName = "Demo eligible " + Date.now();
  await page.getByLabel("Audience name").fill(approvedName);
  await page.getByRole("combobox", { name: "Lookback" }).selectOption("28");
  await page.getByRole("button", { name: "Create audience preview" }).click();
  const eligible = page.locator(".amc-row").filter({ hasText: approvedName });
  await eligible.getByRole("button", { name: "Approve audience" }).click();
  await eligible.getByRole("button", { name: "Simulate activation" }).click();
  await expect(eligible.getByText("Simulated", { exact: true })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  expect((await new AxeBuilder({ page }).include(".amc-workspace").withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze()).violations).toEqual([]);
});

test("AMC connection metadata does not unlock a disconnected workspace", async ({ page }) => {
  const manual = process.env.SELLERPILOT_TEST_AMC_MANUAL_ORIGIN;
  test.skip(!manual, "Requires a disposable Manual API.");
  await page.route("**/local-api/api/v1/amc**", async route => {
    const path = new URL(route.request().url()).pathname.replace(/^\/local-api/, "");
    await route.fulfill({ response: await route.fetch({ url: manual + path }) });
  });
  await page.goto("/marketing-cloud");
  await expect(page.getByRole("heading", { name: "AMC access required" })).toBeVisible();
  await page.getByRole("button", { name: "Connection", exact: true }).click();
  await page.getByLabel("Connection label").fill("AMC setup tracker");
  await page.getByLabel("Instance reference").fill("local-reference");
  await page.getByRole("button", { name: "Save connection metadata" }).click();
  await expect(page.getByText("Local connection metadata saved.", { exact: true })).toBeVisible();
  await expect(page.getByText("Disconnected", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Query console", exact: true }).click();
  await expect(page.getByRole("button", { name: "Run Demo query" })).toBeDisabled();
  await page.getByRole("button", { name: "Audience Builder", exact: true }).click();
  await expect(page.getByText(/activation also requires a separately authorized destination/i)).toBeVisible();
});
