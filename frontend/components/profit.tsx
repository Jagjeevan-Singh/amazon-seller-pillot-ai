"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ArrowDownToLine, Boxes, CircleAlert, Gauge, IndianRupee, TrendingUp } from "lucide-react";
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { localGet } from "@/lib/api";
import { money, shortDate } from "@/lib/format";
import { components, evidence, metric, type Metrics, type ProductProfit, type ProfitMetrics, type ProfitReport } from "@/lib/profit";
import { CostEditor } from "./profit-editor";
import { ProfitSimulator } from "./profit-simulator";
import { useShell } from "./shell";
import { Button } from "./ui/button";
import "./profit.css";

const columns = [
  ["net_sales", "Net sales", ""], ["contribution_before_ads", "Before ads", ""],
  ["contribution_after_ads", "After ads", ""], ["operating_profit", "Operating profit", ""],
  ["tacos_pct", "TACoS", "%"],
] as const;

const measures = [
  ["gross_revenue", "Gross revenue", ""], ["net_sales", "Net sales", ""],
  ["contribution_before_ads", "Contribution before ads", ""], ["contribution_after_ads", "Contribution after ads", ""],
  ["operating_profit", "Estimated operating profit", ""], ["profit_per_order", "Contribution / order", ""],
  ["ads_spend", "Advertising cost", ""], ["ad_attributed_sales", "Ad-attributed sales", ""],
  ["incremental_sales_estimate", "Estimated incremental sales", ""], ["acos_pct", "Tax-aligned ACoS", "%"],
  ["tacos_pct", "TACoS", "%"], ["break_even_acos_pct", "Break-even ACoS", "%"],
  ["target_acos_pct", "Target ACoS", "%"], ["maximum_ad_cost_per_order", "Maximum ad cost / attributed order", ""],
  ["profitable_cpc", "Estimated profitable CPC", ""], ["observed_cvr_pct", "Matched ad conversion rate", "%"],
  ["refund_amount", "Refund amount", ""], ["return_impact", "Refunds + return handling", ""],
  ["return_adjusted_margin_pct", "Return-adjusted margin", "%"],
] as const;

function formatted(metrics: ProfitMetrics | Metrics, key: string, suffix: string) {
  const value = metric(metrics, key);
  return value === null ? "—" : suffix ? value + suffix : money(value);
}

function Source({ value, prefix }: { value: string; prefix?: string }) {
  return <span className="data-chip">{prefix ? prefix + " · " : ""}{evidence[value] ?? value}</span>;
}

function ProductComparison({ report, grain, setGrain, selected, selectSku }: {
  report: ProfitReport; grain: "sku" | "asin"; setGrain: (value: "sku" | "asin") => void;
  selected: number | undefined; selectSku: (id: number) => void;
}) {
  const [sort, setSort] = useState<{ key: string; descending: boolean }>({ key: "contribution_after_ads", descending: true });
  const rows = (grain === "sku" ? report.products.map((product) => ({
    key: product.sku, name: product.name, subtitle: product.name === product.sku ? product.asin : product.sku,
    id: product.sku_id, metrics: product.metrics,
  })) : report.asins.map(({ asin, skus, metrics }) => ({
    key: asin, name: asin, subtitle: skus.join(", "), id: undefined, metrics,
  }))).sort((a, b) => {
    const before = metric(a.metrics, sort.key);
    const after = metric(b.metrics, sort.key);
    if (before === null) return after === null ? a.name.localeCompare(b.name) : 1;
    if (after === null) return -1;
    const balance = Number(before) - Number(after);
    return sort.descending ? -balance : balance;
  });
  return <section className="panel profit-table" aria-label="Product comparison">
    <div className="panel-heading"><div><h2>Compare products</h2><p>Contribution after ads is the default ranking.</p></div>
      <div className="segmented" role="group" aria-label="Product grouping">
        <button type="button" aria-pressed={grain === "sku"} onClick={() => setGrain("sku")}>SKU</button>
        <button type="button" aria-pressed={grain === "asin"} onClick={() => setGrain("asin")}>ASIN</button>
      </div></div>
    {rows.length === 0 ? <p className="panel-empty">No verified ASIN associations were available for these SKUs.</p> :
      <div className="table-scroll" tabIndex={0} role="region" aria-label="Profit comparison table">
        <table><thead><tr><th scope="col">{grain.toUpperCase()}</th>
          {columns.map(([key, label]) => <th scope="col" key={key} aria-sort={sort.key === key ? (sort.descending ? "descending" : "ascending") : undefined}>
            <button type="button" onClick={() => setSort({ key, descending: sort.key === key ? !sort.descending : true })}>{label}</button>
          </th>)}</tr></thead>
          <tbody>{rows.map((row) => <tr key={row.key} className={row.id && row.id === selected ? "profit-selected" : ""}>
            <th scope="row">{row.id ? <button className="profit-link" type="button" aria-pressed={row.id === selected} onClick={() => selectSku(row.id!)}>{row.name}</button> : row.name}
              {row.subtitle && <small>{row.subtitle}</small>}</th>
            {columns.map(([key, , suffix]) => <td className={key === "contribution_after_ads" && Number(metric(row.metrics, key)) < 0 ? "risk-text" : ""} key={key}>{formatted(row.metrics, key, suffix)}</td>)}
          </tr>)}</tbody>
        </table>
      </div>}
  </section>;
}

function ContributionChart({ report, grain }: { report: ProfitReport; grain: "sku" | "asin" }) {
  const entries = grain === "sku" ? report.products.map((row) => ({ label: row.sku, metrics: row.metrics })) :
    report.asins.map((row) => ({ label: row.asin, metrics: row.metrics }));
  const data = entries.flatMap(({ label, metrics }) => {
    const amount = metric(metrics, "contribution_after_ads");
    return amount === null ? [] : [{ label, amount: Number(amount) }];
  }).sort((a, b) => b.amount - a.amount).slice(0, 8);
  return <section className="panel profit-chart" aria-label="Contribution comparison chart">
    <div className="panel-heading"><div><h2>Contribution after ads</h2><p>{data.length ? "Up to eight " + grain.toUpperCase() + "s with complete figures · INR" : "Available when all variable costs and ad spend are known"}</p></div><TrendingUp size={18} className="muted" /></div>
    {!!data.length && <div className="profit-chart-area">
      <ResponsiveContainer width="100%" height="100%" minWidth={0}>
        <BarChart data={data} margin={{ top: 8, right: 10, bottom: 4, left: 4 }}>
          <CartesianGrid vertical={false} stroke="var(--line)" strokeDasharray="3 4" />
          <XAxis dataKey="label" axisLine={false} tickLine={false} tick={{ fill: "var(--muted)", fontSize: 11 }} />
          <YAxis width={58} tickFormatter={(value) => money(value, true)} axisLine={false} tickLine={false} tick={{ fill: "var(--muted)", fontSize: 11 }} />
          <Tooltip formatter={(value) => money(Number(value))} cursor={{ fill: "var(--surface)" }}
            contentStyle={{ borderRadius: 10, background: "var(--panel-raised)", border: "1px solid var(--line-strong)", color: "var(--text)" }} />
          <Bar name="Contribution" dataKey="amount" radius={4} maxBarSize={52} isAnimationActive={false}>
            {data.map((entry) => <Cell key={entry.label} fill={entry.amount < 0 ? "var(--risk)" : "var(--chart-secondary)"} />)}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>}
  </section>;
}

function ProductDetail({ product }: { product: ProductProfit }) {
  return <section className="panel" aria-label="SKU profitability">
    <div className="panel-heading"><div><h2>{product.name}</h2><p>{product.sku}{product.asin && " · " + product.asin}</p></div><span className="table-icon"><IndianRupee size={16} /></span></div>
    <div className="profit-detail">
      <div className="profit-sources">
        <Source value={product.observation.sales_source} prefix="Sales" /><Source value={product.observation.ads_source} prefix="Ads" />
        {product.effective_from && <span className="muted">Cost profile from {shortDate(product.effective_from)}</span>}
      </div>
      <dl className="profit-measures">{measures.map(([key, label, suffix]) => <div key={key}><dt>{label}</dt>
        <dd className={key === "contribution_after_ads" && Number(metric(product.metrics, key)) < 0 ? "risk-text" : ""}>{formatted(product.metrics, key, suffix)}</dd></div>)}</dl>
      <div className="profit-signal"><Gauge size={17} /><div><strong>{product.metrics.signal.eligible ? "Estimated optimization ceiling available" : "Optimization ceiling unavailable"}</strong>
        <p>{product.metrics.signal.reason}. Ad-attributed sales measure attribution. Incremental sales are estimated using your stated assumption.</p></div></div>
      {!!product.metrics.warnings.length && <ul className="profit-warnings" aria-label="Profit warnings">{product.metrics.warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul>}
      <details className="profit-cost-evidence"><summary>Cost amounts and source evidence</summary>
        <dl className="details-list">{product.metrics.costs.map((line) => <div key={line.component}>
          <dt>{components.find(([key]) => key === line.component)?.[1] ?? line.component}</dt><dd>{money(line.amount)} <Source value={line.source} /></dd>
        </div>)}</dl>
      </details>
    </div>
  </section>;
}

export function ProfitIntelligence() {
  const { data, error: connectionError, refresh } = useShell();
  const mode = data?.current.mode;
  const start = data?.current.start;
  const end = data?.current.end;
  const range = start && end ? start + "/" + end : "";
  const [grain, setGrain] = useState<"sku" | "asin">("sku");
  const [selected, setSelected] = useState<number>();
  const [verified, setVerified] = useState("");
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState<{ key: string; report?: ProfitReport; error?: string }>();
  const [notice, setNotice] = useState("");
  const reconciled = mode === "manual" && verified === range && Boolean(range);
  const query = start && end ? new URLSearchParams({ start, end, settlements_reconciled: String(reconciled) }).toString() : "";
  const key = query + ":" + revision;
  const reload = () => setRevision((value) => value + 1);

  useEffect(() => {
    if ((mode !== "demo" && mode !== "manual") || !query) return;
    const controller = new AbortController();
    localGet<ProfitReport>("api/v1/profit?" + query, controller.signal).then((report) => {
      if (!controller.signal.aborted) setResult({ key, report });
    }).catch((error: Error) => { if (!controller.signal.aborted) setResult({ key, error: error.message }); });
    return () => controller.abort();
  }, [key, mode, query]);

  if (connectionError) return <section className="panel state-panel" role="alert"><h2>Profit data unavailable</h2><p>{connectionError}</p>
    <Button onClick={refresh}>Retry connection</Button></section>;
  if (mode && mode !== "manual" && mode !== "demo") return <section className="panel state-panel">
    <h2>Local profit data unavailable</h2><p>Switch to Demo or Manual mode to use Profit Intelligence.</p></section>;
  if (result?.key !== key) return <div className="panel state-panel" role="status">Loading product economics…</div>;
  if (result.error || !result.report) return <section className="panel state-panel" role="alert"><h2>Profit data unavailable</h2>
    <p>{result.error}</p><Button onClick={reload}>Retry report</Button></section>;
  const report = result.report;
  const current = report.products.find((item) => item.sku_id === selected) ?? report.products[0];
  if (!current) return <section className="panel state-panel"><span className="state-icon"><Boxes size={21} /></span><h2>No SKU data available</h2>
    <p>Import a report with seller SKUs to add products. Profit requires SKU-level sales and a cost profile for the selected period.</p>
    {mode === "manual" && <Link href="/imports" className="button button-outline">Open Import Centre</Link>}</section>;

  return <div className="profit-stack">
    <section className="panel profit-toolbar" aria-label="Profit report options">
      <div><strong>{shortDate(report.start)} – {shortDate(report.end)} · INR</strong><p>{report.mode === "demo" ? "Synthetic products, costs and advertising allocations" : "Manual SKU imports and configured costs"} · {report.attribution_days}-day click attribution</p></div>
      <div className="page-tools">
        {(["csv", "xlsx"] as const).map((extension) => <a key={extension} className="button button-outline" download
          href={"/local-api/api/v1/profit/export?" + query + "&grain=" + grain + "&format=" + extension}>
          <ArrowDownToLine size={15} /> Export {extension.toUpperCase()}</a>)}
      </div>
      {mode === "manual" && <label className="profit-check"><input type="checkbox" checked={reconciled}
        onChange={(e) => setVerified(e.target.checked ? range : "")} /> I verified that settlement lines cover the selected sales period and SKU scope</label>}
    </section>
    {notice && <p role="status" className="profit-signal">{notice}</p>}
    <ContributionChart report={report} grain={grain} />
    <ProductComparison report={report} grain={grain} setGrain={setGrain} selected={current.sku_id}
      selectSku={(id) => { setNotice(""); setSelected(id); }} />
    <ProductDetail product={current} />
    <CostEditor key={current.sku_id + ":" + current.profile_id + ":" + start} product={current} effectiveDate={report.start}
      saved={() => { setNotice("Saved a new cost profile version."); reload(); }} />
    <ProfitSimulator key={current.sku_id + ":" + current.profile_id + ":" + query} product={current} query={query} />
    <p className="profit-foot muted"><CircleAlert size={15} /> Estimated limits are advisory. Profit Intelligence cannot send advertising changes.</p>
  </div>;
}
