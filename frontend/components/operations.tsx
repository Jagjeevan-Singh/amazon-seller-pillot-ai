"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Activity, ArrowUpRight, Boxes, PackageCheck, Radar, ShieldCheck, Tags } from "lucide-react";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Button } from "./ui/button";

const base = "/local-api/api/v1/operations/";
type Quote = { day: string; price: string | number; offer_type: "item" | "landed"; tax_basis: string;
  evidence: string; job_id: number; row_no: number };
type Competitor = { asin: string; label: string; price_history: Quote[];
  catalog: { day: string; title: string | null; brand: string | null; category: string | null; job_id: number; row_no: number }[] };
type History = { day: string; available?: number | null; reserved?: number | null; inbound?: number | null; units?: number | null;
  location?: string; job_id?: number | null; row_no?: number | null };
type Policy = { lead_days: number; review_days: number; confidence: number; critical_days: number;
  excess_days: number; critical_units: number; recovery_days: number };
type Stock = { id: number; sku: string; asin: string | null; title: string | null; policy: Policy;
  stock: History | null; inventory_risk: string; coverage_days: number | null; coverage_interval: (number | null)[] | null;
  velocity: number | null; velocity_interval: number[] | null; safety_stock: number | null; reorder_point: number | null;
  replenishment: number | null; fresh: boolean; demand_through: string | null; forecast_days: number; history: History[] };
type PricedSku = { sku_id: number; sku: string; name: string; current_price: Quote | null; reference_floor: string | null;
  sales_units: number | string | null; sales: string | null; margin_pct: string | null; target_margin: string | null; price_history: Quote[] };
type Input = { price: string; target_margin: string; price_basis: string; planned_units: string; planned_orders: string;
  ad_cost_per_unit: string; comparison_asin: string };
type Scenario = { minimum_price: string | null; net_sales: string | null; contribution: string | null;
  margin_pct: string | null; qualified: boolean; can_approve: boolean; token: string; reason: string; review_note: string;
  current: Quote | null; comparison: Quote | null; units: string | number | null; orders: string | number | null };
type Approval = { sku_id: number; token: string; day: string; price: string; minimum_price: string; price_basis: string; margin_pct: string };
type InventoryResponse = { mode: string; as_of: string; products: Stock[] };
type PricingResponse = { mode: string; as_of: string; products: PricedSku[]; competitors: Competitor[]; approvals: Approval[] };
type MarketResponse = { mode: string; as_of: string; competitors: Competitor[] };

const rupees = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 });
const quantity = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 });
const fmt = (value?: number | string | null) => value == null ? "Unavailable" : quantity.format(Number(value));
const money = (value?: string | number | null) => value == null ? "Unavailable" : rupees.format(Number(value));
const percent = (value?: string | number | null) => value == null ? "Unavailable" : fmt(value) + "%";
const dateLabel = (day?: string | null) => day ?? "Unavailable";
const riskLabels: Record<string, string> = { out_of_stock: "Out of stock", critical: "Critical", recovering: "Recovering",
  excess: "Excess stock", reorder: "Review reorder", stable: "Stable", unavailable: "Unavailable", limited_evidence: "Limited evidence" };
const riskClass = (risk: string) => ["out_of_stock", "critical"].includes(risk) ? "ops-risk" :
  ["recovering", "reorder", "excess"].includes(risk) ? "ops-watch" : "";

async function request<T>(path: string, signal?: AbortSignal, method = "GET", data?: unknown): Promise<T> {
  const response = await fetch(base + path, { signal, cache: "no-store", method,
    headers: { "Content-Type": "application/json", "X-SellerPilot-Operations": "1" },
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  if (!response.ok) {
    const message = (await response.json().catch(() => null))?.detail;
    throw new Error(typeof message === "string" ? message : message?.[0]?.msg ?? "The local operations API could not complete the request.");
  }
  return response.json();
}

function useWorkspace<T>(path: string) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    const ctrl = new AbortController();
    request<T>(path, ctrl.signal).then(setData).catch((failure: Error) => {
      if (failure.name !== "AbortError") setError(failure.message);
    });
    return () => ctrl.abort();
  }, [path, refresh]);
  const retry = () => { setError(""); setRefresh((previous) => previous + 1); };
  async function work(action: () => Promise<void>, message: string, reload = true) {
    setBusy(true); setError(""); setStatus("");
    try { await action(); setStatus(message); if (reload) retry(); }
    catch (failure) { setError((failure as Error).message); }
    finally { setBusy(false); }
  }
  return { data, error, status, busy, retry, work };
}

function Intro({ kind, mode, day }: { kind: "inventory" | "pricing" | "competitors"; mode?: string; day?: string }) {
  const ui = {
    inventory: { heading: "Stock and replenishment", text: "Review daily SKU demand, inventory cover and the next supplier order.", icon: Boxes },
    pricing: { heading: "Selling price and contribution", text: "Compare observed offers with a price floor calculated from your costs and target margin.", icon: Tags },
    competitors: { heading: "Competitor watchlist", text: "Monitor selected ASINs through authorized price and catalog observations.", icon: Radar },
  }[kind];
  const Icon = ui.icon;
  return <section className="panel state-panel ops-intro">
    <div className="ops-icon"><Icon size={23} aria-hidden="true" /></div>
    <div><h2>{ui.heading}</h2><p>{ui.text}</p></div>
    <div className="ops-intro-actions">{mode && <span className="data-chip">{mode === "demo" ? "Demo mode" : "Manual mode"}</span>}
      {day && <span className="data-chip">{day} IST</span>}
      <Link className="button button-outline" href="/imports">Import Centre <ArrowUpRight size={14} /></Link></div>
  </section>;
}

function Feedback({ error, status, busy, retry }: { error: string; status: string; busy: boolean; retry: () => void }) {
  return <>{error && <section className="panel state-panel"><p role="alert">{error}</p><Button variant="outline" onClick={retry}>Reload data</Button></section>}
    {(busy || status) && <p className="ops-feedback" role="status">{busy ? "Working…" : status}</p>}</>;
}

function Card({ label, value, detail }: { label: string; value: string; detail?: string }) {
  return <article className="panel ops-stat"><span>{label}</span><strong>{value}</strong>{detail && <small>{detail}</small>}</article>;
}

function Chart({ points, series, label, price = false }: { points: { day: string; [key: string]: string | number | null | undefined }[];
  series: { key: string; name: string; color: string }[]; label: string; price?: boolean }) {
  if (!points.some((point) => series.some(({ key }) => point[key] != null))) return <p>No observations for this chart.</p>;
  return <div className="ops-chart" role="img" aria-label={label}>
    <ResponsiveContainer width="100%" height="100%">
      <LineChart data={points} accessibilityLayer={false} margin={{ right: 10, left: 4, top: 10, bottom: 8 }}>
        <CartesianGrid stroke="var(--line)" vertical={false} />
        <XAxis dataKey="day" minTickGap={32} tick={{ fill: "var(--muted)", fontSize: 11 }} tickFormatter={(v) => v.slice(5)} />
        <YAxis width={price ? 66 : 40} tick={{ fill: "var(--muted)", fontSize: 11 }} tickFormatter={(v) => price ? "₹" + v : v} />
        <Tooltip contentStyle={{ background: "var(--panel-raised)", borderColor: "var(--line-strong)", color: "var(--text)" }} />
        {series.map((entry) => <Line key={entry.key} dataKey={entry.key} name={entry.name} stroke={entry.color} strokeWidth={2}
          dot={points.length < 6} isAnimationActive={false} connectNulls={false} />)}
      </LineChart>
    </ResponsiveContainer>
  </div>;
}

const policyFields: [keyof Policy, string, number, number][] = [
  ["lead_days", "Supplier lead time (days)", 1, 120], ["review_days", "Reorder review period (days)", 1, 60],
  ["confidence", "Forecast service level (%)", 80, 99], ["critical_days", "Critical cover (days)", 1, 60],
  ["excess_days", "Excess cover (days)", 10, 365], ["critical_units", "Critical fulfillable units", 0, 10000],
  ["recovery_days", "Stock recovery hold (days)", 0, 7],
];

function InventoryDetail({ item, busy, save }: { item: Stock; busy: boolean; save: (policy: Policy) => void }) {
  const [policy, setPolicy] = useState<Policy>(item.policy);
  const history = item.history.slice(-30);
  return <>
    <div className="ops-stats">
      <Card label="Fulfillable units" value={fmt(item.stock?.available)} detail={item.fresh ? dateLabel(item.stock?.day) : "Fresh snapshot required"} />
      <Card label="Reserved / inbound" value={fmt(item.stock?.reserved) + " / " + fmt(item.stock?.inbound)} detail="Reported separately" />
      <Card label="Days of inventory" value={fmt(item.coverage_days)} detail={item.coverage_interval
        ? fmt(item.coverage_interval[0]) + " to " + fmt(item.coverage_interval[1]) + " days · uncertainty interval" : "Requires a usable sales forecast"} />
      <Card label="Sales velocity" value={fmt(item.velocity)} detail={item.forecast_days + " eligible days · units/day"} />
    </div>
    <div className="ops-split">
      <section className="panel state-panel"><h2>Inventory and observed sales</h2><p>Fulfillable units and ordered SKU units (daily)</p>
        <Chart points={history.map((row) => ({ day: row.day, available: row.available, units: row.units }))}
          series={[{ key: "available", name: "Fulfillable units", color: "var(--chart-primary)" },
            { key: "units", name: "Ordered units", color: "var(--chart-secondary)" }]} label="Daily fulfillable stock and units sold" />
        <details className="ops-details"><summary>View source history</summary><div className="table-scroll" role="region" aria-label="Daily stock details" tabIndex={0}>
          <table><thead><tr><th>Date (IST)</th><th>Fulfillable</th><th>Reserved</th><th>Inbound</th><th>Ordered</th><th>Stock source</th></tr></thead><tbody>
            {[...history].reverse().map((row) => <tr key={row.day}><th scope="row">{row.day}</th><td>{fmt(row.available)}</td>
              <td>{fmt(row.reserved)}</td><td>{fmt(row.inbound)}</td><td>{fmt(row.units)}</td>
              <td>{row.job_id ? <Link href="/imports">Import {row.job_id}, row {row.row_no}</Link> : row.location ?? "Unavailable"}</td></tr>)}
          </tbody></table>
        </div></details>
      </section>
      <section className="panel state-panel"><h2>Replenishment plan</h2><p>{riskLabels[item.inventory_risk]} · sales through {dateLabel(item.demand_through)}</p>
        <dl className="ops-metrics">
          <div><dt>Safety stock</dt><dd>{fmt(item.safety_stock)}</dd></div>
          <div><dt>Reorder point</dt><dd>{fmt(item.reorder_point)}</dd></div>
          <div><dt>Suggested reorder</dt><dd>{fmt(item.replenishment)}</dd></div>
          <div><dt>Velocity interval</dt><dd>{item.velocity_interval ? item.velocity_interval.map(fmt).join(" to ") : "Unavailable"}</dd></div>
        </dl>
        <p>Replenishment credits reported inbound units. Verify supplier arrival dates before ordering.</p>
        {item.inventory_risk === "excess" && <p className="ops-watch">Review Inventory Clearance in AutoPilot with an explicit stock confirmation and a contribution floor.</p>}
        {["critical", "recovering", "out_of_stock", "excess"].includes(item.inventory_risk) &&
          <Link className="button button-outline" href="/autopilot">Review campaign protection <ShieldCheck size={14} /></Link>}
        <details className="ops-details"><summary>Supplier and inventory policy</summary>
          <fieldset className="ops-form" disabled={busy}>{policyFields.map(([key, label, min, max]) => <label key={key} className="profit-field">{label}
            <input type="number" min={min} max={max} value={policy[key]} onChange={(event) =>
              setPolicy({ ...policy, [key]: Number(event.target.value) })} /></label>)}</fieldset>
          <Button variant="outline" disabled={busy || JSON.stringify(policy) === JSON.stringify(item.policy)} onClick={() => save(policy)}>Save inventory policy</Button>
        </details>
      </section>
    </div>
  </>;
}

export function InventoryOperations() {
  const store = useWorkspace<InventoryResponse>("inventory");
  const [selected, setSelected] = useState<number>();
  const [search, setSearch] = useState("");
  const rows = store.data?.products ?? [];
  const visible = rows.filter((row) => [row.sku, row.asin, row.title].some((value) => value?.toLowerCase().includes(search.toLowerCase())));
  const item = rows.find((row) => row.id === selected) ?? visible[0];
  return <div className="ops-layout">
    <Intro kind="inventory" mode={store.data?.mode} day={store.data?.as_of} /><Feedback {...store} />
    {!store.data && !store.error && <p role="status">Loading stock and demand…</p>}
    {store.data && <>
      <section className="panel state-panel"><div className="ops-section-title">
        <div><h2>SKU inventory</h2><p>Stock protection uses the latest usable snapshots.</p></div>
        <label className="profit-field">Filter inventory<input value={search} onChange={(event) => setSearch(event.target.value)}
          placeholder="SKU, ASIN or product" /></label>
      </div>
      {visible.length ? <div className="table-scroll" role="region" aria-label="SKU inventory table" tabIndex={0}>
        <table><thead><tr><th scope="col">SKU</th><th scope="col">Available</th><th scope="col">Reserved</th><th scope="col">Inbound</th>
          <th scope="col">Coverage (days)</th><th scope="col">Signal</th></tr></thead><tbody>
          {visible.map((row) => <tr key={row.id} className={row.id === item?.id ? "ops-selected" : ""}>
            <th scope="row"><button type="button" className="ops-row-button" aria-pressed={row.id === item?.id} onClick={() => setSelected(row.id)}>{row.sku}</button></th>
            <td>{fmt(row.stock?.available)}</td><td>{fmt(row.stock?.reserved)}</td><td>{fmt(row.stock?.inbound)}</td>
            <td>{fmt(row.coverage_days)}</td><td><span className={riskClass(row.inventory_risk)}>{riskLabels[row.inventory_risk]}</span></td></tr>)}
        </tbody></table>
      </div> : <p>{rows.length ? "No matching products." : "Import inventory snapshots and at least 14 recent daily SKU sales rows to build a forecast."}</p>}
      </section>
      {item && <InventoryDetail key={item.id + JSON.stringify(item.policy)} item={item} busy={store.busy}
        save={(policy) => store.work(async () => { await request("inventory/" + item.id, undefined, "PUT", policy); }, "Inventory policy saved.")} />}
    </>}
  </div>;
}

function Prices({ quotes, name }: { quotes: Quote[]; name: string }) {
  const groups = [...new Set(quotes.map((point) => point.offer_type + ":" + point.tax_basis))];
  const [selected, setSelected] = useState("");
  const group = groups.includes(selected) ? selected : groups[0];
  const rows = quotes.filter((point) => point.offer_type + ":" + point.tax_basis === group);
  if (!quotes.length) return <p>Observed price history is unavailable.</p>;
  return <>
    <label className="profit-field ops-basis">Price history basis<select value={group} onChange={(event) => setSelected(event.target.value)}>
      {groups.map((key) => <option key={key} value={key}>{key.replace(":", " · ")}</option>)}
    </select></label>
    <Chart points={[...rows].reverse().map((row) => ({ day: row.day, price: Number(row.price) }))}
      series={[{ key: "price", name: "Observed price", color: "var(--chart-primary)" }]} label={name + " observed price history"} price />
    <details className="ops-details"><summary>View price observations</summary>
      <div className="table-scroll" role="region" aria-label={name + " price observations"} tabIndex={0}>
        <table><thead><tr><th scope="col">Date (IST)</th><th scope="col">Price</th><th scope="col">Source</th></tr></thead>
          <tbody>{rows.map((row) => <tr key={row.job_id + ":" + row.row_no}>
            <th scope="row">{row.day}</th><td>{money(row.price)}</td><td>{row.evidence} · <Link href="/imports">Import {row.job_id}, row {row.row_no}</Link></td>
          </tr>)}</tbody></table>
      </div>
    </details>
  </>;
}

function ScenarioEditor({ item, competitors, approvals, busy, work }: { item: PricedSku; competitors: Competitor[]; approvals: Approval[];
  busy: boolean; work: (action: () => Promise<void>, message: string, reload?: boolean) => Promise<void> }) {
  const [input, setInput] = useState<Input>({ price: item.current_price?.price?.toString() ?? "", target_margin: item.target_margin ?? "15",
    price_basis: item.current_price?.tax_basis === "exclusive" ? "exclusive" : "inclusive",
    planned_units: "", planned_orders: "", ad_cost_per_unit: "", comparison_asin: "" });
  const [confirmed, setConfirmed] = useState(false);
  const [result, setResult] = useState<Scenario>();
  const format = (key: keyof Input, value: string) => { setInput({ ...input, [key]: value }); setResult(undefined); setConfirmed(false); };
  const scenario = { ...input, planned_units: input.planned_units ? Number(input.planned_units) : null,
    planned_orders: input.planned_orders ? Number(input.planned_orders) : null, ad_cost_per_unit: input.ad_cost_per_unit || null,
    comparison_asin: input.comparison_asin || null };
  const staged = Boolean(result && approvals.some((item) => item.token === result.token));
  const fields: [keyof Input, string, string][] = [
    ["price", "Proposed unit price", ".01"], ["target_margin", "Minimum margin after ads (%)", ".01"],
    ["planned_units", "Planned units (optional)", "1"], ["planned_orders", "Planned orders (optional)", "1"],
    ["ad_cost_per_unit", "Tax-adjusted ad cost per unit (optional)", ".01"],
  ];
  return <section className="panel state-panel"><h2>Price scenario · {item.sku}</h2>
    <p>Uses a 28-day volume and cost basis. Enter planned units and orders together to replace observed volumes.</p>
    <fieldset className="ops-form" disabled={busy}>
      {fields.map(([key, label, step]) => <label className="profit-field" key={key}>{label}
        <input type="number" min="0" step={step} value={input[key]} onChange={(event) => format(key, event.target.value)} /></label>)}
      <label className="profit-field">Price tax basis<select value={input.price_basis} onChange={(event) => format("price_basis", event.target.value)}>
        <option value="inclusive">GST inclusive</option><option value="exclusive">GST exclusive</option>
      </select></label>
      <label className="profit-field">Optional comparison ASIN<select value={input.comparison_asin}
        onChange={(event) => format("comparison_asin", event.target.value)}>
        <option value="">No watched ASIN selected</option>{competitors.map((item) => <option key={item.asin} value={item.asin}>{item.asin} {item.label}</option>)}
      </select></label>
    </fieldset>
    <Button disabled={busy || !input.price} onClick={() => work(async () => {
      const response = await request<Scenario>("pricing/" + item.sku_id + "/preview", undefined, "POST", scenario);
      setResult(response); setConfirmed(false);
    }, "Price scenario calculated.", false)}>Preview price scenario</Button>
    {result && <div className="ops-scenario">
      <dl className="ops-metrics"><div><dt>Minimum profitable price</dt><dd>{money(result.minimum_price)}</dd></div>
        <div><dt>Scenario contribution after ads</dt><dd>{money(result.contribution)}</dd></div>
        <div><dt>Scenario margin</dt><dd>{percent(result.margin_pct)}</dd></div>
        <div><dt>Comparable quote</dt><dd>{result.comparison ? money(result.comparison.price) + " · " + result.comparison.day : "Unavailable"}</dd></div>
        <div><dt>Planning volume</dt><dd>{fmt(result.units)} units across {fmt(result.orders)} orders</dd></div>
      </dl>
      {result.comparison && <p>Comparison source {result.comparison.evidence} · import {result.comparison.job_id}, row {result.comparison.row_no}</p>}
      <p>{result.reason} {result.review_note}</p>
      {staged ? <p>Approved local proposal · Amazon unconnected</p> : <label className="ops-confirm"><input type="checkbox"
        disabled={!result.can_approve || busy} checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} />
        I approve this local price proposal</label>}
      {!staged && <Button variant="outline" disabled={!confirmed || !result.can_approve || busy} onClick={() => work(async () => {
        await request("pricing/" + item.sku_id + "/approve", undefined, "POST", { scenario, approved: true, token: result.token });
        setConfirmed(false);
      }, "Price proposal approved locally.")}>Approve price proposal</Button>}
    </div>}
  </section>;
}

export function PricingOperations() {
  const store = useWorkspace<PricingResponse>("pricing");
  const [selected, setSelected] = useState<number>();
  const rows = store.data?.products ?? [];
  const item = rows.find((row) => row.sku_id === selected) ?? rows[0];
  return <div className="ops-layout">
    <Intro kind="pricing" mode={store.data?.mode} day={store.data?.as_of} /><Feedback {...store} />
    {!store.data && !store.error && <p role="status">Loading price and contribution evidence…</p>}
    {store.data && <section className="panel state-panel"><h2>SKU pricing</h2><p>The reference floor uses the saved margin target, or break-even when a target is missing.</p>
      {rows.length ? <div className="table-scroll" role="region" aria-label="SKU pricing overview" tabIndex={0}>
        <table><thead><tr><th scope="col">SKU</th><th scope="col">Latest item price</th><th scope="col">Reference floor</th>
          <th scope="col">Observed margin</th><th scope="col">28-day units</th><th scope="col">28-day sales</th></tr></thead><tbody>
          {rows.map((row) => <tr key={row.sku_id} className={row.sku_id === item?.sku_id ? "ops-selected" : ""}>
            <th scope="row"><button type="button" className="ops-row-button" aria-pressed={row.sku_id === item?.sku_id}
              onClick={() => setSelected(row.sku_id)}>{row.sku}</button></th>
            <td>{money(row.current_price?.price)}{row.current_price && <small className="ops-cell-note">
              {row.current_price.day} · {row.current_price.tax_basis}</small>}</td>
            <td>{money(row.reference_floor)}</td><td>{percent(row.margin_pct)}</td><td>{fmt(row.sales_units)}</td><td>{money(row.sales)}</td></tr>)}
        </tbody></table>
      </div> : <p>Import an offer and SKU sales, then complete the product cost profile.</p>}
    </section>}
    {item && store.data && <>
      <div className="ops-split">
        <ScenarioEditor key={item.sku_id} item={item} competitors={store.data.competitors} approvals={store.data.approvals}
          busy={store.busy} work={store.work} />
        <section className="panel state-panel"><h2>Observed price trend</h2><p>Prices carry the imported date, source and price basis.</p>
          <Prices key={item.sku_id} quotes={item.price_history} name={item.sku} />
          <Link className="button button-outline" href="/profit">Review product costs <ArrowUpRight size={14} /></Link>
        </section>
      </div>
      <section className="panel state-panel"><h2>Approved local proposals</h2>
        {store.data.approvals.length ? <div className="table-scroll" role="region" aria-label="Approved price proposals" tabIndex={0}>
          <table><thead><tr><th scope="col">Date</th><th scope="col">SKU</th><th scope="col">Proposed price</th><th scope="col">Floor</th><th scope="col">Status</th></tr></thead>
            <tbody>{store.data.approvals.map((row) => <tr key={row.token}><th scope="row">{row.day}</th>
              <td>{rows.find((product) => product.sku_id === row.sku_id)?.sku ?? row.sku_id}</td>
              <td>{money(row.price)} · {row.price_basis}</td><td>{money(row.minimum_price)}</td><td>Approved locally</td></tr>)}</tbody>
          </table></div> : <p>Approved prices appear here. Amazon price updates are unconnected.</p>}
      </section>
    </>}
  </div>;
}

export function CompetitorOperations() {
  const store = useWorkspace<MarketResponse>("competitors");
  const [asin, setAsin] = useState("");
  const [label, setLabel] = useState("");
  const [selected, setSelected] = useState("");
  const rows = store.data?.competitors ?? [];
  const item = rows.find((row) => row.asin === selected) ?? rows[0];
  return <div className="ops-layout">
    <Intro kind="competitors" mode={store.data?.mode} day={store.data?.as_of} /><Feedback {...store} />
    {!store.data && !store.error && <p role="status">Loading competitor observations…</p>}
    {store.data && <section className="panel state-panel"><div className="ops-section-title">
      <div><h2>Tracked competitors</h2><p>Competitor sales and organic rankings are unavailable.</p></div>
      <div className="ops-icon"><Activity size={20} aria-hidden="true" /></div>
    </div><div className="ops-form">
      <label className="profit-field">Competitor ASIN<input value={asin} maxLength={10} placeholder={store.data.mode === "demo" ? "DEMOCP0001" : "10-character ASIN"}
        onChange={(event) => setAsin(event.target.value.trim().toUpperCase())} /></label>
      <label className="profit-field">Label (optional)<input value={label} maxLength={80} onChange={(event) => setLabel(event.target.value)} /></label>
    </div>
    {store.data.mode === "demo" && <p>Try DEMOCP0001 or DEMOCP0002 for synthetic price observations.</p>}
    <Button disabled={store.busy || !/^[A-Z0-9]{10}$/.test(asin)} onClick={() => store.work(async () => {
      await request("competitors", undefined, "PUT", { asin, label, enabled: true }); setSelected(asin); setAsin(""); setLabel("");
    }, "Competitor added to watchlist.")}><PackageCheck size={15} /> Track ASIN</Button>
    {rows.length > 0 && <div className="table-scroll ops-table" role="region" aria-label="Tracked competitors" tabIndex={0}>
      <table><thead><tr><th scope="col">ASIN</th><th scope="col">Product / label</th><th scope="col">Latest quote</th><th scope="col">Catalog observed</th></tr></thead>
        <tbody>{rows.map((row) => <tr key={row.asin} className={row.asin === item?.asin ? "ops-selected" : ""}>
          <th scope="row"><button type="button" className="ops-row-button" aria-pressed={row.asin === item?.asin}
            onClick={() => setSelected(row.asin)}>{row.asin}</button></th>
          <td>{row.label || row.catalog[0]?.title || "Unavailable"}</td><td>{money(row.price_history[0]?.price)}</td>
          <td>{dateLabel(row.catalog[0]?.day)}</td></tr>)}</tbody></table>
    </div>}
    </section>}
    {item && <div className="ops-split">
      <section className="panel state-panel"><h2>Price history · {item.asin}</h2>
        <Prices key={item.asin} quotes={item.price_history} name={item.asin} /></section>
      <section className="panel state-panel"><h2>Catalog observations</h2>
        {item.catalog.length ? <dl className="ops-metrics"><div><dt>Title</dt><dd>{item.catalog[0].title ?? "Unavailable"}</dd></div>
          <div><dt>Brand</dt><dd>{item.catalog[0].brand ?? "Unavailable"}</dd></div>
          <div><dt>Category</dt><dd>{item.catalog[0].category ?? "Unavailable"}</dd></div>
          <div><dt>Source</dt><dd><Link href="/imports">Import {item.catalog[0].job_id}, row {item.catalog[0].row_no}</Link></dd></div>
        </dl> : <p>Catalog attributes unavailable for this ASIN.</p>}
        {item.catalog.length > 1 && <details className="ops-details"><summary>Catalog history</summary><ul>
          {item.catalog.map((row) => <li key={row.job_id + ":" + row.row_no}>{row.day} · {row.title ?? "Unavailable"} · {row.brand ?? "Unavailable"} · {row.category ?? "Unavailable"}</li>)}</ul></details>}
        <Button variant="outline" disabled={store.busy} onClick={() => store.work(async () => {
          await request("competitors", undefined, "PUT", { asin: item.asin, label: item.label, enabled: false });
        }, "Competitor tracking stopped.")}>Stop tracking {item.asin}</Button>
      </section>
    </div>}
  </div>;
}
