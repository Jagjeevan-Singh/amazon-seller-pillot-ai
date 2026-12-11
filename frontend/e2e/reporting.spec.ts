import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test("builds, exports and schedules a report and saves durable alert preferences", async ({ page }) => {
  test.skip(process.env.SELLERPILOT_TEST_REPORTING !== "1", "Requires a disposable Demo workspace.");
  test.setTimeout(120_000);
  await page.goto("/report-builder");
  await expect(page.getByRole("heading", { name: "Build a report" })).toBeVisible();
  const title = "Weekly business sales and campaign ACoS last week with a line chart";
  await page.getByLabel("Describe your report").fill(title);
  await page.getByRole("button", { name: "Draft report specification" }).click();
  await expect(page.getByText("Validated report specification ready.")).toBeVisible();
  await expect(page.getByLabel("Report title")).toHaveValue(title);
  await page.getByRole("button", { name: "Move widget 2 up" }).click();
  await page.getByRole("button", { name: "Preview report" }).click();
  await expect(page.getByText("Report generated.")).toBeVisible();
  await expect(page.getByRole("img", { name: "Sales chart for Business performance" })).toBeVisible();
  for (const format of ["PDF", "CSV", "XLSX"]) {
    const [download] = await Promise.all([
      page.waitForEvent("download"), page.getByRole("button", { name: format, exact: true }).click(),
    ]);
    expect(download.suggestedFilename()).toBe("sellerpilot-report." + format.toLowerCase());
  }
  await page.getByText("Schedule in Asia/Kolkata", { exact: true }).click();
  await page.getByLabel("Enable this template’s schedule").check();
  await page.getByRole("combobox", { name: "Cadence", exact: true }).selectOption("monthly");
  await page.getByRole("textbox", { name: "Report title", exact: true }).fill("Verification template " + Date.now());
  await page.getByRole("button", { name: "Save report template" }).click();
  await expect(page.getByText("Report template saved.")).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Saved template", exact: true })).not.toHaveValue("");
  await page.goto("/reports");
  await page.getByRole("button", { name: "Run due reports and check alerts" }).click();
  await expect(page.getByText("Scheduled reports and alerts checked.")).toBeVisible();
  await page.getByText("Notification preferences and thresholds", { exact: true }).click();
  await page.getByLabel("Cooldown hours").fill("36");
  await expect(page.getByRole("checkbox", { name: /^Telegram/ })).toBeDisabled();
  await page.getByRole("button", { name: "Save notification preferences" }).click();
  await expect(page.getByText("Notification preferences saved.")).toBeVisible();
  await page.setViewportSize({ width: 375, height: 812 });
  for (const path of ["/reports", "/report-builder"]) {
    await page.goto(path);
    await expect(page.getByText("Demo mode", { exact: true }).first()).toBeVisible();
    expect(await page.locator("body").evaluate((body) => body.scrollWidth), path).toBeLessThanOrEqual(375);
    const scan = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
    expect(scan.violations.map(({ id, nodes }) => ({ id, targets: nodes.map((node) => node.target) })), path).toEqual([]);
  }
});
