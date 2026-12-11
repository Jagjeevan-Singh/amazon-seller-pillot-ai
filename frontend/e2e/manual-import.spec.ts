import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test("maps a dropped report, commits it and rolls it back from history", async ({ page }) => {
  test.skip(process.env.SELLERPILOT_TEST_MANUAL !== "1", "Requires a disposable Manual-mode workspace");
  await page.goto("/imports");
  const form = page.getByRole("region", { name: "New report import" });
  await form.getByLabel("Report type").selectOption("business");
  const transfer = await page.evaluateHandle(() => {
    const data = new DataTransfer();
    data.items.add(new File(["Business Day,Cash,Order Count\n2025-11-29,219.55,2\n"], "playwright-coffee.csv", { type: "text/csv" }));
    return data;
  });
  await form.locator(".import-drop").dispatchEvent("drop", { dataTransfer: transfer });
  await form.getByRole("button", { name: "Preview report" }).click();
  await expect(form.getByRole("region", { name: "Report source preview" })).toBeVisible();
  await expect(form.getByRole("button", { name: "Commit import" })).toBeDisabled();
  await form.getByLabel("Start / record date", { exact: true }).selectOption("0");
  await form.getByLabel("Ordered sales", { exact: true }).selectOption("1");
  await form.getByLabel("Order count", { exact: true }).selectOption("2");
  await form.getByRole("button", { name: "Validate mapping" }).click();
  await expect(form.getByRole("button", { name: "Commit import" })).toBeEnabled();
  await expect(form.getByText("29 Nov 2025")).toBeVisible();

  const scan = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(scan.violations.map(({ id, nodes }) => ({ id, targets: nodes.map((node) => node.target) }))).toEqual([]);

  await form.getByRole("button", { name: "Commit import" }).click();
  await expect(form.getByText(/Import #\d+ committed/)).toBeVisible();
  const history = page.getByRole("region", { name: "Import history" });
  await history.getByRole("button", { name: "playwright-coffee.csv", exact: true }).first().click();
  const download = page.waitForEvent("download");
  await history.getByRole("link", { name: "Download original" }).click();
  expect((await download).suggestedFilename()).toBe("playwright-coffee.csv");
  await history.getByRole("button", { name: "Roll back import" }).click();
  await history.getByRole("button", { name: "Confirm rollback" }).click();
  await expect(history.getByText(/Rolled back .*IST/i)).toBeVisible();
  await expect(history.getByRole("link", { name: "Download original" })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 860 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});
