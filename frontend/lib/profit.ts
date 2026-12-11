export const components = [
  ["manufacturing", "Manufacturing / procurement"], ["packaging", "Packaging"], ["shipping", "Shipping"],
  ["referral", "Referral fees"], ["closing", "Closing fees"], ["fulfillment", "FBA / fulfillment fees"],
  ["storage", "Storage fees"], ["discounts", "Discounts / promotions"], ["refunds", "Refund principal"],
  ["returns_handling", "Return handling"], ["other_variable", "Other variable expenses"], ["overhead", "Allocated overhead"],
] as const;

export type ComponentKey = typeof components[number][0];
export type Tax = { gst_rate_pct?: string | null; recoverable_pct?: string };
export type Cost = { method: "per_unit" | "per_order" | "per_day" | "percent_sales" | "settlement" | "imported_unit"; amount?: string; component_name?: string; tax?: Tax };
export type Profile = {
  revenue_basis?: "gross" | "after_discounts" | "net" | null;
  sales_tax_basis?: "exclusive" | "inclusive" | null;
  settlement_adjustment_tax_basis?: "exclusive" | "inclusive" | null;
  attributed_sales_tax_basis?: "exclusive" | "inclusive" | null;
  sales_gst_rate_pct?: string | null;
  ad_cost_tax?: Tax;
  incrementality_pct?: string | null;
  target_margin_pct?: string | null;
  confirm_no_ads?: boolean;
  sku_attribution_confirmed?: boolean;
  costs: Partial<Record<ComponentKey, Cost>>;
};
export type Metrics = Record<string, string | null>;
export type ProfitMetrics = {
  [field: string]: string | null | string[] | { component: ComponentKey; amount: string | null; source: string }[] |
    { eligible: boolean; reason: string; maximum_cpc_paise: number | null };
  costs: { component: ComponentKey; amount: string | null; source: string }[];
  warnings: string[];
  signal: { eligible: boolean; reason: string; maximum_cpc_paise: number | null };
};
export type Observation = {
  revenue: string | null; orders: string | null; units: string | null;
  ad_spend: string | null; ad_attributed_orders: string | null; ad_clicks: string | null;
  sales_source: string; ads_source: string;
};
export type ProductProfit = {
  sku_id: number; sku: string; asin: string | null; name: string; profile: Profile; profile_id: number | null;
  effective_from: string | null; profile_changed: boolean; observation: Observation; metrics: ProfitMetrics;
};
export type ProfitReport = {
  mode: "demo" | "manual"; attribution_days: number; start: string; end: string; currency: string;
  products: ProductProfit[]; asins: { asin: string; skus: string[]; metrics: Metrics }[];
};
export type ScenarioResult = { metrics: ProfitMetrics; estimated_incremental_orders: string; estimated_total_orders: string };

export function metric(metrics: ProfitMetrics | Metrics, key: string) {
  const value = metrics[key];
  return typeof value === "string" ? value : null;
}

export const evidence: Record<string, string> = {
  demo_fixture: "Demo fixture", scenario: "Scenario assumption", entered_estimate: "Entered estimate",
  imported_cost: "Imported cost sheet", settlement_actual: "Settlement actual",
  included_in_revenue: "Included in reported sales", unavailable: "Unavailable", partial: "Incomplete coverage",
  imported_sku_sales: "Imported SKU sales", imported_advertised_products: "Imported advertised-product report",
  imported_traffic_only: "Imported traffic · attribution mismatch", owner_confirmed_no_ads: "Owner-confirmed zero spend",
};

export async function postProfit<T>(path: string, body: unknown) {
  const response = await fetch("/local-api/api/v1/profit" + path, {
    method: "POST", headers: { "Content-Type": "application/json", "X-SellerPilot-Profit": "1" }, body: JSON.stringify(body),
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = payload?.detail;
    const message = typeof detail === "string" ? detail : detail?.[0]?.msg;
    throw new Error(message || "The local profit request failed.");
  }
  return payload as T;
}
