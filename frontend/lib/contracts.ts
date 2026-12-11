export type Metrics = {
  spend: string | null;
  ad_sales: string | null;
  impressions: number | null;
  clicks: number | null;
  orders: number | null;
  acos_pct: string | null;
  roas: string | null;
  ctr_pct: string | null;
  cpc: string | null;
  cvr_pct: string | null;
};

export type Campaign = { id: string; name: string; kind: string; metrics: Metrics };

export type Overview = {
  mode: "demo" | "manual" | "sandbox" | "production";
  marketplace: string;
  currency: string;
  timezone: string;
  attribution_days: number;
  start: string;
  end: string;
  metrics: Metrics;
  series: { day: string; metrics: Metrics }[];
  campaigns: Campaign[];
};

export type Integrations = {
  mode: Overview["mode"];
  capabilities: { name: string; status: string; detail: string }[];
};

export type BusinessTotals = {
  total_sales: string | null;
  contribution_profit: string | null;
  orders: number | null;
  tacos_pct: string | null;
};

export type Product = { sku: string; name: string; pack: string; revenue: string; orders: number };
export type InventoryItem = { sku: string; name: string; units: number | null; days_cover: number | null; status: "critical" | "watch" | "healthy" | "unknown" };
export type Business = BusinessTotals & { series: (BusinessTotals & { day: string })[]; products: Product[] };

export type Dashboard = {
  current: Overview;
  previous: Overview | null;
  business: Business | null;
  previous_business: Business | null;
  inventory: InventoryItem[];
  inventory_date?: string | null;
  latest_fact_day: string | null;
  last_sync_at: string | null;
};
