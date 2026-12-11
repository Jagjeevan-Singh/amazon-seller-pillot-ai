import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test("Demo connection configuration stays local and reconciliation leaves an honest receipt", async ({ page }) => {
  test.skip(process.env.SELLERPILOT_TEST_INTEGRATIONS !== "1", "Requires a disposable pre-enrolled Demo workspace.");
  await page.goto("/integrations");
  await page.getByLabel("Username").fill("integration-test");
  await page.getByLabel("Password", { exact: true }).fill("Sample!" + "Local93Team");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByText("Live dispatch locked", { exact: true })).toBeVisible();
  const sp = page.getByRole("article").filter({ has: page.getByRole("heading", { name: "Selling Partner API" }) });
  await expect(sp.getByText("Disconnected", { exact: true })).toBeVisible();
  await sp.getByText("Connection configuration", { exact: true }).click();
  await sp.getByLabel("External account or instance reference").fill("fixture-seller");
  await sp.getByRole("button", { name: "Save configuration" }).click();
  await expect(sp.getByText("Configured", { exact: true })).toBeVisible();
  const probe = page.waitForResponse(reply => reply.url().endsWith("/sp/validate"));
  await sp.getByRole("button", { name: "Check readiness" }).click();
  expect((await (await probe).json()).performed_provider_request).toBe(false);
  await sp.getByText("Permission and capability registry").click();
  await expect(sp.getByText("Marketplace participation", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Reconcile local data" }).click();
  await expect(page.getByText("Demo checkpoint saved.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Track report coverage" }).click();
  await expect(page.getByText(/Report coverage · Simulated/)).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  expect((await new AxeBuilder({ page }).include(".int-centre").withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze()).violations).toEqual([]);
});
