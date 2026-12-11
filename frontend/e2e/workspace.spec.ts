import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { modules, moduleTitle } from "../lib/modules";

async function loadDashboard(page: Page) {
  await page.goto("/");
  await expect(page.getByRole("region", { name: "Summary metrics" })).toBeVisible();
}

async function assertAccessible(page: Page, route: string) {
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(violations.map(({ id, nodes }) => ({ id, targets: nodes.map((node) => node.target) })), route).toEqual([]);
}

test("loads all approved routes and checks WCAG A/AA rules", async ({ page }) => {
  test.setTimeout(240_000);
  for (const route of modules) {
    const response = await page.goto(route.path);
    expect(response?.status(), route.path).toBe(200);
    await expect(page.getByRole("heading", { level: 1, name: moduleTitle(route), exact: true })).toBeVisible();
    await expect(page.getByText("Demo mode").first()).toBeVisible({ timeout: 15_000 });
    if (route.prerequisite) {
      await expect(page.getByText(route.prerequisite, { exact: true })).toBeVisible();
    }
    if (route.path === "/integrations") await expect(page.getByText("Amazon Ads API", { exact: true })).toBeVisible();
    if (route.path === "/") await expect(page.getByRole("region", { name: "Summary metrics" })).toBeVisible();
    await assertAccessible(page, route.path);
  }
  await page.goto("/unknown-workspace-route");
  await expect(page.getByRole("heading", { name: "Page unavailable" })).toBeVisible();
});

test("filters global dates, switches charts, compares periods and sorts campaign rows", async ({ page }) => {
  await loadDashboard(page);
  await expect(page.getByText("Synthetic data", { exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "Product rankings" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Inventory health" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Efficiency metrics" })).toBeVisible();
  const chart = page.getByRole("region", { name: "Performance overview" });
  await chart.getByRole("button", { name: "Profit", exact: true }).click();
  await expect(chart.getByText("Contribution profit", { exact: true }).first()).toBeVisible();
  await expect(chart.getByText("Prior period", { exact: true }).first()).toBeVisible();
  await page.getByRole("button", { name: "Compare" }).click();
  await expect(chart.getByText("Prior period", { exact: true })).toHaveCount(0);
  await chart.getByText("Daily values").click();
  await expect(chart.getByRole("table")).toBeVisible();

  await page.getByRole("button", { name: "Last 30 days" }).click();
  const response = page.waitForResponse((result) => result.url().includes("dashboard?days=7") && result.ok());
  await page.getByRole("dialog").getByRole("button", { name: "Last 7 days" }).click();
  const data = await (await response).json();
  expect(data.current.series).toHaveLength(7);
  await page.getByRole("button", { name: "Last 7 days" }).click();
  const dialog = page.getByRole("dialog", { name: "Reporting dates" });
  await dialog.getByLabel("Start date").fill(data.current.series[1].day);
  await dialog.getByLabel("End date").fill(data.current.series[3].day);
  const custom = page.waitForResponse((result) => result.url().includes("dashboard?start=") && result.ok());
  await dialog.getByRole("button", { name: "Apply custom range" }).click();
  expect((await (await custom).json()).current.series).toHaveLength(3);

  await page.getByRole("link", { name: "View campaigns" }).click();
  await expect(page).toHaveURL(/\/campaigns$/);
  await expect(page.getByRole("heading", { level: 1, name: "Campaign Manager" })).toBeVisible();
  const campaignResults = page.getByRole("region", { name: "Campaign results table" });
  await campaignResults.getByRole("button", { name: "Spend", exact: true }).click();
  await expect(campaignResults.getByRole("columnheader", { name: "Spend" })).toHaveAttribute("aria-sort", "descending");
  await page.getByRole("textbox", { name: "Filter campaigns" }).fill("Brand Defence");
  await expect(campaignResults.getByRole("cell", { name: /Brand Defence/ })).toBeVisible();
  await expect(campaignResults.getByRole("cell", { name: /Discovery/ })).toHaveCount(0);
});

test("supports keyboard commands, sidebar, local preferences, alerts and safety status", async ({ page }) => {
  await loadDashboard(page);
  await page.keyboard.press("Control+k");
  const search = page.getByRole("textbox", { name: "Search workspace modules" });
  await expect(search).toBeFocused();
  await search.fill("integration");
  await search.press("Enter");
  await expect(page).toHaveURL(/\/integrations$/);
  await expect(page.getByText("Amazon Ads API", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Collapse sidebar" }).click();
  await expect(page.getByRole("button", { name: "Expand sidebar" })).toBeVisible();
  await page.getByRole("button", { name: "Business Operations", exact: true }).click();
  await expect(page.getByRole("link", { name: "Profit Analytics" })).toBeVisible();

  await page.getByRole("button", { name: "Select workspace and marketplace" }).click();
  await expect(page.getByRole("dialog", { name: "Workspace account" })).toBeVisible();
  await page.getByRole("dialog").getByRole("button", { name: /Bold & Brew/ }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.getByRole("button", { name: "Data and connection status" }).click();
  await expect(page.getByText("Last Amazon sync", { exact: true })).toBeVisible();
  await expect(page.getByText("Unavailable · provider unconnected")).toBeVisible();
  await page.keyboard.press("Escape");

  await page.getByRole("button", { name: /Notifications/ }).click();
  await page.getByRole("button", { name: "Mark all as read" }).click();
  await expect(page.getByText("All alerts read.")).toBeVisible();
  await page.keyboard.press("Escape");

  await page.getByRole("button", { name: "Automation emergency stop" }).click();
  await expect(page.getByText("Automation execution is disabled")).toBeVisible();
  await page.getByRole("button", { name: "Review execution controls" }).click();
  await expect(page).toHaveURL(/\/security$/);

  await page.getByRole("link", { name: "BB · Account settings", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Account Settings" })).toBeVisible();
  await page.getByRole("button", { name: "Switch to light theme" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
});

test("renders without page overflow and supports accessible mobile navigation", async ({ page }) => {
  await loadDashboard(page);
  const table = page.getByRole("region", { name: "Campaign results table" });
  for (const width of [320, 390, 768, 1024, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth), String(width)).toBeLessThanOrEqual(width);
    if (width < 400) expect(await table.evaluate((node) => node.scrollWidth > node.clientWidth)).toBe(true);
  }
  await page.setViewportSize({ width: 390, height: 860 });
  const toggle = page.getByRole("button", { name: "Open navigation" });
  await toggle.click();
  await expect(page.getByRole("button", { name: "Close sidebar" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(toggle).toBeFocused();
  await toggle.click();
  await page.getByRole("link", { name: "Campaign Manager" }).click();
  await expect(page).toHaveURL(/\/campaigns$/);
  await expect(page.getByRole("navigation", { name: "Workspace navigation" })).not.toBeVisible();
  await page.getByRole("button", { name: "Switch to light theme" }).click();
  await assertAccessible(page, "light mobile campaign manager");
  await loadDashboard(page);
  await assertAccessible(page, "light mobile dashboard");
});

test("shows loading, handles failure, retries and shows an empty state without Demo leakage", async ({ page }) => {
  const endpoint = "**/local-api/api/v1/dashboard?*";
  let releaseResponse!: () => void;
  const pendingResponse = new Promise<void>((resolve) => { releaseResponse = resolve; });
  await page.route(endpoint, async (route) => {
    await pendingResponse;
    await route.fulfill({ status: 503, json: { detail: "unavailable" } });
  });
  try {
    await page.goto("/", { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("region", { name: "Loading workspace data" })).toBeVisible();
  } finally {
    releaseResponse();
  }
  await expect(page.getByText("Could not load workspace data")).toBeVisible();
  await page.unroute(endpoint);
  await page.getByRole("button", { name: "Retry connection" }).click();
  await expect(page.getByRole("region", { name: "Summary metrics" })).toBeVisible();
  await page.route(endpoint, async (route) => {
    const response = await route.fetch();
    const value = await response.json();
    await route.fulfill({ json: { ...value, business: null, previous: null, previous_business: null, latest_fact_day: null,
      inventory: [], current: { ...value.current, mode: "manual", series: [], campaigns: [] } } });
  });
  await page.reload();
  await expect(page.getByText("No data in this reporting window")).toBeVisible();
  await expect(page.getByText("Manual mode")).toBeVisible();
  await expect(page.getByText("Synthetic data", { exact: true })).toHaveCount(0);
});
