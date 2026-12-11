import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test("sign-in gates the UI and API and supports a revocable session", async ({ page, context }) => {
  test.skip(process.env.SELLERPILOT_TEST_SECURITY !== "1", "Requires a disposable pre-enrolled security test account.");
  const response = await page.goto("/");
  await expect(page.getByRole("heading", { name: "Sign in to SellerPilot AI" })).toBeVisible();
  expect(response?.headers()["content-security-policy"]).toMatch(/script-src 'self' 'nonce-/);
  expect((await page.request.get("/local-api/api/v1/dashboard")).status()).toBe(401);
  await page.getByLabel("Username").fill("browser-test");
  await page.getByLabel("Password", { exact: true }).fill("Sample!" + "Workspace93");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("region", { name: "Summary metrics" })).toBeVisible();
  expect((await context.cookies()).find(item => item.name === "sellerpilot_session")?.httpOnly).toBe(true);
  await page.goto("/security");
  await expect(page.getByRole("heading", { name: "Operator and data protection" })).toBeVisible();
  await expect(page.getByText(/Argon2id password/)).toBeVisible();
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Sign in to SellerPilot AI" })).toBeVisible();
  expect((await page.request.get("/local-api/api/v1/dashboard")).status()).toBe(401);
  await page.setViewportSize({ width: 390, height: 840 });
  expect((await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze()).violations).toEqual([]);
});
