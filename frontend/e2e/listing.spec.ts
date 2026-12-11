import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test("imports copy, drafts from verified facts, approves locally and restores a version", async ({ page }) => {
  test.skip(process.env.SELLERPILOT_TEST_LISTINGS !== "1", "Requires a disposable seeded Demo workspace.");
  test.setTimeout(120_000);
  await page.goto("/listings");
  const selector = page.getByRole("combobox", { name: "Product", exact: true });
  await selector.selectOption({ label: "BB-CL100" }, { timeout: 20_000 });
  await expect(page.getByText("Verified product facts and local content limits", { exact: true })).toBeVisible();
  if (!(await page.getByLabel("Brand", { exact: true }).isVisible())) {
    await page.getByText("Verified product facts and local content limits", { exact: true }).click();
  }
  await page.getByLabel("Brand", { exact: true }).fill("Bold & Brew");
  await page.getByLabel("Product name", { exact: true }).fill("Instant Coffee");
  await page.getByLabel("Coffee composition").fill("Arabica coffee");
  await page.getByLabel("Ingredients", { exact: true }).fill("Soluble Arabica coffee");
  await page.getByLabel("Net weight", { exact: true }).fill("100 g");
  await page.getByLabel("Evidence reference").fill("Synthetic packaging proof " + Date.now());
  await page.getByLabel("Verified keyword phrases", { exact: false }).fill("kaapi");
  await page.getByRole("button", { name: "Save facts and limits" }).click();
  await expect(page.getByText("Verified inputs and local limits saved.")).toBeVisible();
  await page.getByText("Import existing copy or a Product Type Definition", { exact: true }).click();
  await page.getByLabel("Existing listing JSON", { exact: true }).fill(JSON.stringify({
    title: "Original instant coffee", bullets: ["Original bullet"], description: "Original product description",
  }));
  await page.getByRole("button", { name: "Import existing listing" }).click();
  await expect(page.getByText("Existing listing imported.")).toBeVisible();
  await expect(page.getByText("Original instant coffee", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Generate draft" }).click();
  await expect(page.getByRole("textbox", { name: "Product title", exact: true })).toHaveValue(/Bold & Brew Instant Coffee, 100 g/);
  await expect(page.getByRole("textbox", { name: "Backend search terms" })).toHaveValue("kaapi");
  await page.getByRole("button", { name: "A+, FAQ & creative" }).click();
  await expect(page.getByRole("textbox", { name: "Product FAQ", exact: true })).toHaveValue(/Soluble Arabica coffee/);
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByText("Draft saved.", { exact: true })).toBeVisible();
  const approve = page.getByRole("button", { name: "Approve local proposal" });
  await expect(approve).toBeDisabled();
  await page.getByLabel("I checked the proposed copy against the verified product records.").check();
  await approve.click();
  await expect(page.getByText("Approved local proposal · SP-API unconnected", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Version history" }).click();
  const row = page.getByRole("row").filter({ hasText: "Saved draft" });
  await row.getByRole("button", { name: "Restore v" }).click();
  await expect(page.getByText("Version restored as a new draft.")).toBeVisible();
  await page.setViewportSize({ width: 375, height: 812 });
  expect(await page.locator("body").evaluate((body) => body.scrollWidth)).toBeLessThanOrEqual(375);
  const audit = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(audit.violations).toEqual([]);
});
