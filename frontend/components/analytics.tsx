"use client";

import Link from "next/link";
import { useId, useMemo, useState } from "react";
import { ArrowDown, ArrowUp, ArrowUpDown, ArrowUpRight, Boxes, Coffee, Search, Target, TriangleAlert } from "lucide-react";
import { useReducedMotion } from "motion/react";
import {
  Area, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { flexRender, getCoreRowModel, getSortedRowModel, useReactTable, type ColumnDef } from "@tanstack/react-table";
import type { Campaign, Dashboard, InventoryItem, Metrics, Product } from "@/lib/contracts";
import { count, money, ratioText, shortDate } from "@/lib/format";

export function Change({ current, previous, invert = false }: { current: string | number; previous: string | number | null | undefined; invert?: boolean }) {
  if (previous == null || Number(previous) === 0) return <span className="change neutral">No prior period</span>;
  const delta = (Number(current) - Number(previous)) / Math.abs(Number(previous)) * 100;
  const good = invert ? delta < 0 : delta > 0;
  if (Math.abs(delta) < 0.05) return <span className="change neutral">Flat</span>;
  return <span className={"change " + (good ? "positive" : "negative")}>
    {delta > 0 ? <ArrowUp size={12} /> : <ArrowDown size={12} />}{Math.abs(delta).toFixed(1)}%
  </span>;
}

const chartViews = {
  revenue: { label: "Revenue", series: "Total sales", secondary: "Ad sales" },
  advertising: { label: "Advertising", series: "Ad sales", secondary: "Ad spend" },
  profit: { label: "Profit", series: "Contribution profit", secondary: "" },
} as const;

type ChartView = keyof typeof chartViews;

export function PerformanceChart({ data, compare, initial = "revenue", switchable = true }: {
  data: Dashboard; compare: boolean; initial?: ChartView; switchable?: boolean;
}) {
  const [view, setView] = useState<ChartView>(initial);
  const reduce = useReducedMotion();
  const fillId = useId();
  const { current, previous, business, previous_business: earlier } = data;
  const selected = chartViews[view];
  const total = view === "profit" ? business?.contribution_profit : view === "revenue" ? business?.total_sales : current.metrics.ad_sales;
  const previousTotal = view === "profit" ? earlier?.contribution_profit : view === "revenue" ? earlier?.total_sales : previous?.metrics.ad_sales;
  const businessByDay = new Map(business?.series.map((item) => [item.day, item]));
  const olderByDay = new Map(earlier?.series.map((item) => [item.day, item]));
  const asNumber = (value: string | null | undefined) => value == null ? null : Number(value);
  const previousByDay = new Map(previous?.series.map((item) => [item.day, item]));
  const currentByDay = new Map(current.series.map((item) => [item.day, item.metrics]));
  const dates = Array.from(new Set([...currentByDay.keys(), ...(view === "advertising" ? [] : businessByDay.keys())])).sort();
  const shift = (Date.parse(current.end) - Date.parse(current.start)) / 86_400_000 + 1;
  const display = dates.map((day) => {
    const metrics = currentByDay.get(day);
    const sample = businessByDay.get(day);
    const priorDate = new Date(day + "T00:00:00Z");
    priorDate.setUTCDate(priorDate.getUTCDate() - shift);
    const priorDay = priorDate.toISOString().slice(0, 10);
    const priorAd = previousByDay.get(priorDay)?.metrics;
    const priorBusiness = olderByDay.get(priorDay);
    return { day,
      primary: asNumber(view === "revenue" ? sample?.total_sales : view === "profit" ? sample?.contribution_profit : metrics?.ad_sales),
      secondary: asNumber(view === "revenue" ? metrics?.ad_sales : view === "advertising" ? metrics?.spend : undefined),
      previous: compare ? asNumber(view === "revenue" ? priorBusiness?.total_sales : view === "profit" ? priorBusiness?.contribution_profit : priorAd?.ad_sales) : null,
    };
  });
  const hasDailyValues = display.some((point) => point.primary !== null || point.secondary !== null);

  return <section className="panel performance" aria-label={switchable ? "Performance overview" : selected.label + " performance"}>
    <div className="panel-heading">
      <div><h2>{switchable ? "Performance overview" : selected.label + " performance"}</h2>
        <p>{shortDate(current.start)} – {shortDate(current.end)} · INR</p></div>
      {switchable && <div className="segmented" role="group" aria-label="Performance chart">
        {(Object.entries(chartViews) as [ChartView, typeof chartViews[ChartView]][]).map(([key, option]) =>
          <button type="button" key={key} aria-pressed={view === key} onClick={() => setView(key)}>{option.label}</button>)}
      </div>}
    </div>
    {total == null && !hasDailyValues ? <p className="panel-empty">This measure is unavailable in the reports for the selected window.</p> : <>
      <div className="chart-summary"><strong>{money(total ?? null)}</strong>{compare && total != null && <Change current={total} previous={previousTotal} />}
        <span>{selected.series}</span></div>
      {hasDailyValues ? <>
      <div className="chart-area">
        <ResponsiveContainer width="100%" height="100%" minWidth={0}>
          <ComposedChart data={display} margin={{ top: 12, right: 10, left: 4, bottom: 2 }}>
            <defs><linearGradient id={fillId} x1="0" x2="0" y1="0" y2="1"><stop offset="0%" stopColor="var(--chart-primary)" stopOpacity={0.29} /><stop offset="100%" stopColor="var(--chart-primary)" stopOpacity={0.025} /></linearGradient></defs>
            <CartesianGrid vertical={false} stroke="var(--line)" strokeDasharray="3 4" />
            <XAxis dataKey="day" tickFormatter={shortDate} axisLine={false} tickLine={false} tickMargin={10} minTickGap={32} tick={{ fill: "var(--muted)", fontSize: 11 }} />
            <YAxis tickFormatter={(value) => money(value, true)} axisLine={false} tickLine={false} width={49} tick={{ fill: "var(--muted)", fontSize: 11 }} />
            <Tooltip cursor={{ stroke: "var(--line-strong)" }} labelFormatter={(label) => typeof label === "string" ? shortDate(label) : label}
              contentStyle={{ borderRadius: 10, background: "var(--panel-raised)", border: "1px solid var(--line-strong)", color: "var(--text)" }}
              formatter={(value, name) => [money(Number(value)), name]} />
            {compare && previousTotal != null && <Line name="Prior period" dataKey="previous" type="monotone" stroke="var(--chart-prior)" strokeWidth={1.5} strokeDasharray="5 5" dot={false} isAnimationActive={false} />}
            <Area name={selected.series} dataKey="primary" type="monotone" stroke="var(--chart-primary)" fill={`url(#${fillId})`} strokeWidth={2.5}
              isAnimationActive={!reduce && display.length > 2} animationDuration={360} activeDot={{ r: 4 }} />
            {selected.secondary && <Line name={selected.secondary} dataKey="secondary" type="monotone" stroke="var(--chart-secondary)" strokeWidth={1.7} dot={false} isAnimationActive={false} />}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
      <div className="chart-footer">
        <div className="legend">
          <span><i />{selected.series}</span>{selected.secondary && <span><i className="secondary" />{selected.secondary}</span>}
          {compare && previousTotal != null && <span><i className="prior" />Prior period</span>}
        </div>
        <details className="chart-details"><summary>Daily values</summary>
          <div className="chart-data-popup">
            <table><caption className="sr-only">Daily chart values for the selected reporting period</caption>
              <thead><tr><th scope="col">Date</th><th scope="col">{selected.series}</th>{selected.secondary && <th scope="col">{selected.secondary}</th>}
                {compare && previousTotal != null && <th scope="col">Prior period</th>}</tr></thead>
              <tbody>{display.map(({ day, primary, secondary, previous: older }) => <tr key={day}>
                <th scope="row">{shortDate(day)}</th><td>{primary === null ? "—" : money(primary)}</td>
                {selected.secondary && <td>{secondary === null ? "—" : money(secondary)}</td>}
                {compare && previousTotal != null && <td>{older === null ? "—" : money(older)}</td>}
              </tr>)}</tbody>
            </table>
          </div>
        </details>
      </div>
      </> : <p className="panel-empty">This report contains a period total. Daily chart values were unavailable.</p>}
    </>}
  </section>;
}

export function CampaignTable({ campaigns, searchable = false }: { campaigns: Campaign[]; searchable?: boolean }) {
  const [query, setQuery] = useState("");
  const columns = useMemo<ColumnDef<Campaign>[]>(() => [
    { accessorKey: "name", header: "Campaign", cell: ({ row }) => (
      <div className="table-name"><span className="table-icon"><Target size={15} /></span>
        <span><strong>{row.original.name}</strong><small>{row.original.kind}</small></span></div>
    ) },
    { id: "spend", accessorFn: ({ metrics }) => metrics.spend === null ? undefined : Number(metrics.spend), header: "Spend", cell: ({ row }) => money(row.original.metrics.spend) },
    { id: "sales", accessorFn: ({ metrics }) => metrics.ad_sales === null ? undefined : Number(metrics.ad_sales), header: "Ad sales", cell: ({ row }) => money(row.original.metrics.ad_sales) },
    { id: "orders", accessorFn: ({ metrics }) => metrics.orders ?? undefined, header: "Orders", cell: ({ row }) => count(row.original.metrics.orders) },
    { id: "acos", accessorFn: ({ metrics }) => metrics.acos_pct === null ? undefined : Number(metrics.acos_pct),
      header: "ACoS", cell: ({ row }) => <span className="data-chip">{ratioText(row.original.metrics.acos_pct, "%")}</span> },
  ], []);
  const data = useMemo(() => campaigns.filter(({ name, kind }) => (name + " " + kind).toLowerCase().includes(query.trim().toLowerCase())), [campaigns, query]);
  const table = useReactTable({ columns, data, getCoreRowModel: getCoreRowModel(), getSortedRowModel: getSortedRowModel(), getRowId: (row) => row.id });

  return <section className="panel campaign-panel" aria-label="Campaign performance">
    <div className="panel-heading"><div><h2>Campaign performance</h2><p>{campaigns.length} campaigns in this window</p></div>
      {searchable ? <label className="table-search"><Search size={15} /><input aria-label="Filter campaigns" placeholder="Filter campaigns" value={query} onChange={(event) => setQuery(event.target.value)} /></label>
        : <Link className="button button-outline compact" href="/campaigns">View campaigns <ArrowUpRight size={14} /></Link>}</div>
    {table.getRowModel().rows.length > 0 ? <div className="table-scroll" tabIndex={0} role="region" aria-label="Campaign results table">
      <table><caption className="sr-only">Advertising campaign performance</caption><thead>{table.getHeaderGroups().map((group) => <tr key={group.id}>
        {group.headers.map((header) => {
          const order = header.column.getIsSorted();
          return <th scope="col" key={header.id} aria-sort={order === "asc" ? "ascending" : order === "desc" ? "descending" : undefined}>
            <button type="button" onClick={header.column.getToggleSortingHandler()}>
              {flexRender(header.column.columnDef.header, header.getContext())}{order === "asc" ? <ArrowUp size={12} /> : order === "desc" ? <ArrowDown size={12} /> : <ArrowUpDown size={12} />}
            </button>
          </th>;
        })}</tr>)}</thead>
        <tbody>{table.getRowModel().rows.map((row) => <tr key={row.id}>
          {row.getVisibleCells().map((cell) => <td key={cell.id}>{flexRender(cell.column.columnDef.cell, cell.getContext())}</td>)}
        </tr>)}</tbody></table>
    </div> : <p className="panel-empty">{query ? "No campaigns match your filter." : "No campaigns are available in this reporting window."}</p>}
  </section>;
}

export function ProductRanking({ products, totalSales }: { products: Product[]; totalSales: string }) {
  return <section className="panel product-panel" aria-label="Product rankings">
    <div className="panel-heading"><div><h2>Top products</h2><p>Ranked by Demo revenue</p></div><Coffee size={18} className="muted" /></div>
    <ol className="product-list">{products.map((product, index) => {
      const share = Number(totalSales) > 0 ? Number(product.revenue) / Number(totalSales) * 100 : 0;
      return <li key={product.sku}><span className={"product-icon product-" + index}><Coffee size={16} /></span>
        <div><strong>{product.name}</strong><small>{product.pack}</small><div className="product-bar" aria-hidden="true"><i style={{ width: share + "%" }} /></div></div>
        <div className="product-value"><strong>{money(product.revenue, true)}</strong><small>{count(product.orders)} orders</small></div>
      </li>;
    })}</ol>
  </section>;
}

export function Funnel({ metrics }: { metrics: Metrics }) {
  const stages = [
    { label: "Impressions", value: metrics.impressions, width: 100, labelRate: "Ad views" },
    { label: "Clicks", value: metrics.clicks, width: Number(metrics.ctr_pct), labelRate: ratioText(metrics.ctr_pct, "% of impressions") },
    { label: "Attributed orders", value: metrics.orders, width: Number(metrics.cvr_pct), labelRate: ratioText(metrics.cvr_pct, "% of clicks") },
  ];
  return <section className="panel funnel" aria-label="Advertising conversion funnel">
    <div className="panel-heading"><div><h2>Conversion funnel</h2><p>Sponsored advertising</p></div><Target size={18} className="muted" /></div>
    <ol>{stages.map((stage) => <li key={stage.label}><div><span>{stage.label}</span><strong>{count(stage.value)}</strong></div>
      <div className="funnel-track"><span aria-hidden="true"><i style={{ width: Math.min(stage.width, 100) + "%" }} /></span><small>{stage.labelRate}</small></div></li>)}</ol>
  </section>;
}

export function InventoryPanel({ inventory, snapshot, full = false, demo = true }: {
  inventory: InventoryItem[]; snapshot: string | null; full?: boolean; demo?: boolean;
}) {
  const flagged = inventory.filter((item) => item.status === "critical" || item.status === "watch");
  const list = full || !demo ? inventory : flagged;
  return <section className="panel inventory-panel" aria-label="Inventory health">
    <div className="panel-heading"><div><h2>Inventory health</h2><p>{demo ? "Demo stock snapshot" : "Imported stock snapshot"}{snapshot ? " · " + shortDate(snapshot) : ""}</p></div>
      {full ? <Boxes size={19} className="muted" /> : <Link className="button button-outline compact" href="/inventory">View inventory <ArrowUpRight size={14} /></Link>}
    </div>
    {inventory.length === 0 ? <p className="panel-empty">Inventory balances are unavailable.</p> : <>
      <div className="inventory-summary">{demo ? <><strong>{inventory.length - flagged.length} of {inventory.length} healthy</strong><span>{flagged.length} to review</span></> :
        <strong>Days of cover unavailable in imported snapshots</strong>}</div>
      <ul className="inventory-list">{list.map((item) => <li key={item.sku}>
        <span className={"inventory-icon " + item.status}>{item.status === "healthy" || item.status === "unknown" ? <Boxes size={16} /> : <TriangleAlert size={16} />}</span>
        <span><strong>{item.name}</strong><small>{item.sku} · {count(item.units)} units</small></span>
        <span className={"stock-status " + (item.status === "unknown" ? "muted" : item.status)}>{item.days_cover === null ? "Cover unavailable" : item.days_cover + " days cover"}</span>
      </li>)}</ul>
      {list.length === 0 && <p className="panel-empty">All stocked products are within healthy cover.</p>}
    </>}
  </section>;
}
