"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { flexRender, getCoreRowModel, getSortedRowModel, useReactTable, type ColumnDef, type SortingState, type VisibilityState } from "@tanstack/react-table";
import { ArrowUpDown, Plus, ShieldCheck } from "lucide-react";
import type { Dashboard, Metrics } from "@/lib/contracts";
import { localGet } from "@/lib/api";
import { readHandoffs, type Handoff } from "./keyword-intelligence";
import { count, istToday, money, ratioText } from "@/lib/format";
import { Button } from "./ui/button";

const root = "api/v1/campaign-workspace";
const options = ["discovery", "broad", "phrase", "exact", "competitor", "category", "defense", "launch", "retargeting"] as const;
const strategy = ["Automatic discovery", "Broad research", "Phrase research", "Exact performance", "Competitor products", "Category targeting", "Brand defense", "Product launch", "Retargeting"];
const displayChannel: Record<string, string> = { SP: "Sponsored Products", SB: "Sponsored Brands", SD: "Sponsored Display" };

type Target = { id: number; kind: string; match: string; name: string; external_id: string | null; status: string | null; bid_paise: number | null; metrics: Metrics };
type Group = { id: number | string; name: string; status: string | null; targets: Target[]; products: { id: number; sku: string | null; asin: string | null; metrics: Metrics }[] };
type Campaign = { id: number; name: string; ad_type: string; simulated?: boolean; status: string | null; daily_paise: number | null;
  groups: Group[]; sku_contribution: string | null; metrics: Metrics; prior: Metrics };
type Catalog = { id: number; sku: string; asin: string | null; stock?: number | null; max_cpc_paise?: number | null; target_margin_pct?: string };
type ChangeRow = Record<string, string | number>;
type Proposal = { id?: number; kind: "launch" | "edit"; rows: ChangeRow[]; blockers: string[]; warnings: string[];
  status?: string; amazon_confirmation?: string | null; basis: string; daily_paise?: number };
type Workspace = { mode: string; capabilities: Record<string, { label: string; read: boolean; drafts: boolean; bulk: boolean; detail: string }>;
  campaigns: Campaign[]; catalog: Catalog[]; history: Proposal[] };
type View = { query: string; channel: string; state: string; visibility: VisibilityState; sorting: SortingState };
const viewKey = "sellerpilot-campaign-views-v1";

const rupees = (number?: number | null) => number == null ? "—" : money(number / 100);
const title = (value: string) => value.slice(0, 1).toUpperCase() + value.slice(1);
const split = (value: string) => value.split("\n").map((part) => part.trim()).filter(Boolean);

async function post(path: string, payload?: unknown) {
  const multi = payload instanceof FormData;
  const response = await fetch("/local-api/" + root + "/" + path, {
    method: "POST", headers: { "X-SellerPilot-Campaigns": "1", ...(multi ? {} : { "Content-Type": "application/json" }) },
    body: multi ? payload : payload === undefined ? undefined : JSON.stringify(payload),
  });
  if (!response.ok) {
    const error = (await response.json().catch(() => null))?.detail;
    throw new Error(typeof error === "string" ? error : error?.[0]?.msg ?? "Campaign workspace request failed.");
  }
  return response;
}

function useWorkspace(dashboard?: Dashboard) {
  const start = dashboard?.current.start;
  const end = dashboard?.current.end;
  const [data, setData] = useState<Workspace>();
  const [error, setError] = useState("");
  const [version, setVersion] = useState(0);
  const refresh = useCallback(() => setVersion((n) => n + 1), []);
  useEffect(() => {
    const controller = new AbortController();
    const query = start && end ? "?" + new URLSearchParams({ start, end }) : "";
    localGet<Workspace>(root + query, controller.signal).then((value) => { setData(value); setError(""); })
      .catch((failure: Error) => { if (!controller.signal.aborted) setError(failure.message); });
    return () => controller.abort();
  }, [start, end, version]);
  return { data, error, refresh };
}

function Capabilities({ data }: { data: Workspace }) {
  return <details className="panel profit-editor">
    <summary>Channel capabilities</summary>
    <dl className="details-list">
      {Object.values(data.capabilities).map((channel) => <div key={channel.label}><dt>{channel.label}</dt>
        <dd>{channel.read ? channel.detail : "Official connection unavailable."}</dd></div>)}
    </dl>
  </details>;
}

function Rows({ proposal }: { proposal: Proposal }) {
  const columns = Array.from(new Set(proposal.rows.flatMap(Object.keys)));
  return <>
    <p>{proposal.basis}</p>
    {proposal.daily_paise != null && <p>Daily campaign allocation <strong>{rupees(proposal.daily_paise)}</strong></p>}
    {proposal.blockers.length > 0 && <><strong>Approval prerequisites</strong><ul>{proposal.blockers.map((reason) => <li key={reason}>{reason}</li>)}</ul></>}
    {proposal.warnings.length > 0 && <ul>{proposal.warnings.map((item) => <li key={item}>{item}</li>)}</ul>}
    <div className="table-scroll" tabIndex={0} role="region" aria-label="Bulk operation preview">
      <table><caption className="sr-only">Bulk operation row preview</caption>
        <thead><tr>{columns.map((key) => <th scope="col" key={key}>{title(key)}</th>)}</tr></thead>
        <tbody>{proposal.rows.map((row, index) => <tr key={index}>{columns.map((key) => <td key={key}>
          {["bid", "ad group default bid", "daily budget"].includes(key) && typeof row[key] === "number" ? rupees(row[key]) : row[key] ?? "—"}
        </td>)}</tr>)}</tbody>
      </table>
    </div>
  </>;
}

function ProposalActions({ item, mode, refresh }: { item: Proposal; mode: string; refresh: () => void }) {
  const [template, setTemplate] = useState<File>();
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [ack, setAck] = useState(false);
  const [valid, setValid] = useState(false);
  const status = item.status ?? "pending";
  async function perform(action: string) {
    setMessage(""); setError(""); setBusy(true);
    try {
      if (action === "validate" || action === "export") {
        if (!template) return;
        const body = new FormData();
        body.set("template", template);
        const response = await post("file/" + item.id + "?validate=" + (action === "validate"), body);
        if (action === "validate") {
          setValid(true); setMessage("The selected template supports every row in this preview.");
        } else {
          const href = URL.createObjectURL(await response.blob());
          const link = document.createElement("a");
          link.href = href; link.download = "sellerpilot-sponsored-products.xlsx"; link.click();
          setTimeout(() => URL.revokeObjectURL(href), 1000);
          setMessage("Workbook exported. Amazon confirmation is pending.");
          refresh();
        }
      } else {
        await post("proposals/" + item.id + "/" + action);
        refresh();
      }
    } catch (failure) { setError((failure as Error).message); }
    finally { setBusy(false); }
  }
  async function checkEvidence() {
    setBusy(true); setError("");
    try {
      const evidence = await localGet<{ observed: unknown[]; total_rows: number }>(
        root + "/proposals/" + item.id + "/observations", new AbortController().signal);
      setMessage(evidence.observed.length + " of " + evidence.total_rows + " rows matched a later imported snapshot. Amazon confirmation remains unavailable.");
    } catch (failure) { setError((failure as Error).message); }
    finally { setBusy(false); }
  }
  if (status === "simulated" || status === "exported" || status === "withdrawn") return <>
    <p>{status === "exported" ? "Exported · Amazon confirmation unavailable" : status === "simulated" ? "Applied to Demo simulation" : "Withdrawn locally"}</p>
    {status === "exported" && <Button variant="outline" disabled={busy} onClick={() => void checkEvidence()}>Check imported state evidence</Button>}
    {message && <p role="status">{message}</p>}{error && <p role="alert">{error}</p>}
  </>;
  return <div className="profit-form">
    {status === "pending" && !item.blockers.length && <>
      <label className="profit-check"><input type="checkbox" checked={ack} onChange={(event) => setAck(event.target.checked)} />
        I reviewed the exact operations and their daily spending implications</label>
      <Button disabled={!ack || busy} onClick={() => void perform("approve")}><ShieldCheck size={15} /> Approve proposal</Button>
    </>}
    {status === "approved" && mode === "demo" && <Button disabled={busy} onClick={() => void perform("simulate")}>Apply in Demo</Button>}
    {mode === "manual" && !item.blockers.length && <>
      <label className="profit-field">Account-specific Sponsored Products XLSX template<input type="file" accept=".xlsx" onChange={(event) => {
        setTemplate(event.target.files?.[0]); setValid(false);
      }} /></label>
      <div className="dialog-actions">
        <Button variant="outline" disabled={!template || busy} onClick={() => void perform("validate")}>Validate workbook schema</Button>
        <Button disabled={!template || !valid || status !== "approved" || busy} onClick={() => void perform("export")}>Export approved workbook</Button>
      </div>
    </>}
    <Button variant="outline" disabled={busy} onClick={() => void perform("withdraw")}>Withdraw proposal</Button>
    {message && <p role="status">{message}</p>}{error && <p role="alert" className="risk-text">{error}</p>}
  </div>;
}

function History({ data, refresh }: { data: Workspace; refresh: () => void }) {
  return <section className="panel state-panel"><h2>Campaign proposals and activity</h2>
    {!data.history.length && <p>Saved drafts and their approval, simulation or export status appear here.</p>}
    {data.history.map((item) => <details key={item.id} className="profit-cost-evidence">
      <summary>{item.kind === "launch" ? "Campaign launch" : "Campaign edit"} #{item.id} · {title(item.status ?? "pending")} · {item.rows.length} rows</summary>
      <Rows proposal={item} /><ProposalActions item={item} mode={data.mode} refresh={refresh} />
    </details>)}
  </section>;
}

function Breakdown({ campaign }: { campaign: Campaign }) {
  return <div>{campaign.groups.length === 0 && <p className="muted">Import ad group, targeting or advertised product reports for this campaign.</p>}
    {campaign.groups.map((group) => <details className="profit-cost-evidence" key={group.id}>
      <summary>{group.name} · {group.status ?? "State unavailable"}</summary>
      <div className="table-scroll" role="region" tabIndex={0} aria-label={"Performance for " + group.name}>
        <table><caption className="sr-only">Targets and advertised products</caption><thead><tr>
          {["Target or SKU", "Type", "State", "Bid", "Spend", "Ad sales", "Orders", "Clicks", "ACoS", "ROAS"].map((label) => <th key={label} scope="col">{label}</th>)}
        </tr></thead><tbody>
          {[...group.targets.map((item) => ({ key: item.kind + item.id, label: item.name, type: item.match,
            state: item.status, bid: item.bid_paise, metrics: item.metrics })),
          ...group.products.map((item) => ({ key: "sku" + item.id, label: item.sku ?? item.asin ?? "Unknown product",
            type: "Advertised product", state: null, bid: null, metrics: item.metrics }))].map((item) => <tr key={item.key}>
              <th scope="row">{item.label}</th><td>{item.type}</td><td>{item.state ?? "—"}</td><td>{rupees(item.bid)}</td>
              <td>{money(item.metrics.spend)}</td><td>{money(item.metrics.ad_sales)}</td><td>{count(item.metrics.orders)}</td>
              <td>{count(item.metrics.clicks)}</td><td>{ratioText(item.metrics.acos_pct, "%")}</td><td>{ratioText(item.metrics.roas, "×")}</td>
          </tr>)}
        </tbody></table>
      </div>
    </details>)}
  </div>;
}

function ChangeForm({ selected, afterSave }: { selected: Campaign[]; afterSave: () => void }) {
  const [operation, setOperation] = useState("pause");
  const [proposal, setProposal] = useState<Proposal>();
  const [payload, setPayload] = useState<object>();
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const solo = selected.length === 1;
  const targetOperation = operation === "bid" || operation === "archive_negative";
  const candidates = solo ? selected[0].groups.flatMap((group) => group.targets)
    .filter((target) => operation === "bid" ? target.kind !== "negative" : target.kind === "negative") : [];
  async function perform(action: string, body: object) {
    setError(""); setNotice(""); setPending(true);
    try {
      const response = await post("edit/" + action, body);
      setProposal(await response.json() as Proposal);
      if (action === "save") { setNotice("Proposal saved. Review it in Campaign proposals and activity."); afterSave(); }
    } catch (failure) { setError((failure as Error).message); }
    finally { setPending(false); }
  }
  function preview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const target = String(fields.get("entity") || "").split(":");
    const numeric = (key: string) => fields.get(key) ? Number(fields.get(key)) : null;
    const body = { campaigns: selected.map((item) => item.id), operation, text: fields.get("text") || null,
      value_paise: numeric("value"), entity_kind: target[0] || null, entity_id: target[1] ? Number(target[1]) : null,
      existing_daily_paise: numeric("existing"), account_limit_paise: numeric("limit") };
    setPayload(body); void perform("preview", body);
  }
  return <section className="panel state-panel"><h2>Selected campaign actions</h2>
    <p>{selected.length} selected · Sponsored Products editing</p>
    {selected.length > 0 && <form className="profit-form" onSubmit={preview} onChange={() => { setProposal(undefined); setPayload(undefined); }}>
      <div className="profit-fields">
        <label className="profit-field">Operation<select value={operation} onChange={(event) => setOperation(event.target.value)}>
          <option value="pause">Pause</option><option value="activate">Activate</option><option value="budget">Set daily budgets</option>
          <option value="rename" disabled={!solo}>Rename campaign</option><option value="bid" disabled={!solo}>Reduce target bid</option>
          <option value="negative">Add campaign negative exact</option><option value="archive_negative" disabled={!solo}>Archive negative keyword</option>
        </select></label>
        {["budget", "bid"].includes(operation) && <label className="profit-field">Proposed value (paise)<input name="value" type="number" required min={1} max={100000000} /></label>}
        {["rename", "negative"].includes(operation) && <label className="profit-field">{operation === "rename" ? "New campaign name" : "Negative exact keyword"}<input name="text" required maxLength={80} /></label>}
        {targetOperation && <label className="profit-field">Target<select name="entity" required><option value="">Select an existing target</option>
          {candidates.map((item) => <option key={item.kind + item.id} value={item.kind + ":" + item.id}>{item.name} · {item.match}</option>)}
        </select></label>}
        {["activate", "budget"].includes(operation) && <>
          <label className="profit-field">Existing account commitments (paise)<input name="existing" min={0} type="number" /></label>
          <label className="profit-field">Total account daily limit (paise)<input name="limit" min={1} type="number" /></label>
        </>}
      </div>
      {targetOperation && candidates.length === 0 && <p>Import entity IDs and current values in an account bulk state snapshot.</p>}
      <Button type="submit" disabled={pending || targetOperation && !candidates.length}>Preview selected changes</Button>
    </form>}
    {proposal && <><Rows proposal={proposal} />
      {!proposal.id && payload && <Button variant="outline" disabled={pending} onClick={() => void perform("save", payload)}>Save campaign edit draft</Button>}
    </>}
    {notice && <p role="status">{notice}</p>}{error && <p role="alert">{error}</p>}
  </section>;
}

export function CampaignWorkbench({ dashboard, compare }: { dashboard?: Dashboard; compare: boolean }) {
  const { data, error, refresh } = useWorkspace(dashboard);
  const [query, setQuery] = useState("");
  const [channel, setChannel] = useState("");
  const [state, setState] = useState("");
  const [visibility, setVisibility] = useState<VisibilityState>({ cpc: false, ctr_pct: false, cvr_pct: false, impressions: false,
    clicks: false, orders: false, roas: false, sku_contribution: false });
  const [sorting, setSorting] = useState<SortingState>([]);
  const [views, setViews] = useState<Record<string, View>>({});
  const [viewName, setViewName] = useState("");
  const [chosen, setChosen] = useState<number[]>([]);
  useEffect(() => {
    try { setViews(JSON.parse(localStorage.getItem(viewKey) || "{}")); } catch { setViews({}); }
  }, []);
  function saveView(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const key = viewName.trim();
    if (!key) return;
    const next = { ...views, [key]: { query, channel, state, visibility, sorting } };
    localStorage.setItem(viewKey, JSON.stringify(next)); setViews(next); setViewName("");
  }
  function applyView(key: string) {
    const view = views[key];
    if (!view) return;
    setQuery(view.query); setChannel(view.channel); setState(view.state); setVisibility(view.visibility); setSorting(view.sorting);
  }
  const columns = useMemo<ColumnDef<Campaign>[]>(() => [
    { accessorKey: "name", header: "Campaign name", cell: ({ row }) => <strong>{row.original.name}{row.original.simulated && " · Demo simulation"}</strong> },
    { accessorKey: "ad_type", header: "Channel", cell: ({ row }) => displayChannel[row.original.ad_type] },
    { accessorKey: "status", header: "State", cell: ({ row }) => row.original.status ?? "Unavailable" },
    { accessorKey: "daily_paise", header: "Daily budget", cell: ({ row }) => rupees(row.original.daily_paise) },
    ...(Object.entries({ spend: "Ad cost", ad_sales: "Ad sales", orders: "Orders", impressions: "Impressions", clicks: "Clicks",
      cpc: "CPC", ctr_pct: "CTR", cvr_pct: "CVR", acos_pct: "ACoS", roas: "ROAS" }) as [keyof Metrics, string][]).map(([key, label]): ColumnDef<Campaign> => {
      const value = (raw: string | number | null) => key === "spend" || key === "ad_sales" || key === "cpc" ? money(raw) :
        key === "roas" ? ratioText(raw == null ? null : String(raw), "×") :
          key.endsWith("_pct") ? ratioText(raw == null ? null : String(raw), "%") : count(raw == null ? null : Number(raw));
      return { id: key, accessorFn: (item) => item.metrics[key] == null ? undefined : Number(item.metrics[key]),
        header: label, cell: ({ row }) => <>{value(row.original.metrics[key])}
          {compare && row.original.prior[key] != null && <small className="muted"> · Prior {value(row.original.prior[key])}</small>}</> };
    }),
    { id: "sku_contribution", accessorFn: (item) => item.sku_contribution === null ? undefined : Number(item.sku_contribution),
      header: "Linked SKU contribution", cell: ({ row }) => money(row.original.sku_contribution) },
  ], [compare]);
  const filtered = useMemo(() => (data?.campaigns ?? []).filter((c) => (!channel || c.ad_type === channel) &&
    (!state || (c.status ?? "unknown") === state) && [c.name, c.ad_type, ...c.groups.map((g) => g.name),
      ...c.groups.flatMap((g) => g.targets.map((t) => t.name).concat(g.products.map((p) => p.sku ?? p.asin ?? "")))]
      .join(" ").toLowerCase().includes(query.trim().toLowerCase())), [data, channel, state, query]);
  const table = useReactTable({ columns, data: filtered, state: { columnVisibility: visibility, sorting },
    onColumnVisibilityChange: setVisibility, onSortingChange: setSorting, getRowId: (row) => String(row.id),
    getCoreRowModel: getCoreRowModel(), getSortedRowModel: getSortedRowModel() });
  if (!data) return <section className="panel state-panel" role={error ? "alert" : "status"}>{error || "Loading campaign management…"}</section>;
  const selection = data.campaigns.filter((item) => chosen.includes(item.id));
  const selectable = filtered.filter((item) => data.capabilities[item.ad_type]?.drafts && item.status !== "archived");
  return <div className="profit-stack">
    <section className="panel state-panel"><h2>Campaign management</h2>
      <p>Compare equivalent attributed periods. Linked SKU contribution includes all sales channels and may span multiple campaigns.</p>
      {error && <p role="alert">{error}</p>}
      <Link href="/campaign-launcher" className="button button-outline"><Plus size={15} /> Open Campaign Launcher</Link>
      <div className="profit-fields">
        <label className="profit-field">Search hierarchy<input value={query} onChange={(event) => setQuery(event.target.value)} /></label>
        <label className="profit-field">Ad channel<select value={channel} onChange={(event) => setChannel(event.target.value)}><option value="">All channels</option>
          {Object.entries(displayChannel).map(([key, name]) => <option value={key} key={key}>{name}</option>)}</select></label>
        <label className="profit-field">Campaign state<select value={state} onChange={(event) => setState(event.target.value)}><option value="">All states</option>
          {["enabled", "paused", "archived", "unknown"].map((value) => <option value={value} key={value}>{title(value)}</option>)}</select></label>
      </div>
      <details className="profit-cost-evidence"><summary>Columns and saved views</summary>
        <div className="profit-fields">{table.getAllLeafColumns().filter((item) => item.id !== "name").map((item) =>
          <label className="profit-check" key={item.id}><input type="checkbox" checked={item.getIsVisible()} onChange={item.getToggleVisibilityHandler()} />
            {String(item.columnDef.header)}</label>)}</div>
        <form className="dialog-actions" onSubmit={saveView}><label className="profit-field">View name<input required maxLength={40} value={viewName}
          onChange={(event) => setViewName(event.target.value)} /></label><Button variant="outline" type="submit">Save view</Button></form>
        {Object.keys(views).length > 0 && <label className="profit-field">Load saved view<select defaultValue="" onChange={(event) => applyView(event.target.value)}>
          <option value="">Select a view</option>{Object.keys(views).map((value) => <option key={value}>{value}</option>)}</select></label>}
      </details>
      {!filtered.length ? <p>No managed campaigns match this scope. Import a campaign report to get started.</p> :
        <div className="table-scroll" tabIndex={0} role="region" aria-label="Managed campaign hierarchy">
          <table><caption className="sr-only">Managed campaigns and selected date-range performance</caption>
            <thead>{table.getHeaderGroups().map((group) => <tr key={group.id}><th scope="col"><input type="checkbox" aria-label="Select all editable results"
              disabled={!selectable.length} checked={!!selectable.length && selectable.every((item) => chosen.includes(item.id))}
              onChange={(event) => setChosen(event.target.checked ? Array.from(new Set([...chosen, ...selectable.map((item) => item.id)])) :
                chosen.filter((id) => !selectable.some((item) => item.id === id)))} /></th>
              {group.headers.map((header) => <th key={header.id} scope="col"
                aria-sort={header.column.getIsSorted() === "asc" ? "ascending" : header.column.getIsSorted() === "desc" ? "descending" : undefined}>
                <button type="button" aria-label={"Sort managed campaigns by " + header.column.columnDef.header}
                  onClick={header.column.getToggleSortingHandler()}>{flexRender(header.column.columnDef.header, header.getContext())} <ArrowUpDown size={13} /></button>
              </th>)}</tr>)}</thead>
            <tbody>{table.getRowModel().rows.map((item) => <tr key={item.id}><td><input type="checkbox" aria-label={"Select " + item.original.name}
              disabled={!data.capabilities[item.original.ad_type]?.drafts || item.original.status === "archived"}
              checked={chosen.includes(item.original.id)} onChange={(event) => setChosen(event.target.checked ? [...chosen, item.original.id] :
                chosen.filter((id) => id !== item.original.id))} /></td>
              {item.getVisibleCells().map((cell) => cell.column.id === "name" ?
                <th scope="row" key={cell.id}>{flexRender(cell.column.columnDef.cell, cell.getContext())}</th> :
                <td key={cell.id}>{flexRender(cell.column.columnDef.cell, cell.getContext())}</td>)}</tr>)}</tbody>
          </table>
        </div>}
      {filtered.map((item) => <details className="profit-cost-evidence" key={item.id}><summary>{item.name} · {item.groups.length} ad group or exclusion sections</summary><Breakdown campaign={item} /></details>)}
    </section>
    <Capabilities data={data} />
    {data.capabilities.SP.drafts && <ChangeForm key={chosen.join(",")} selected={selection} afterSave={refresh} />}
    {data.capabilities.SP.drafts && <History data={data} refresh={refresh} />}
  </div>;
}

export function CampaignLauncher() {
  const { data, error, refresh } = useWorkspace();
  const [step, setStep] = useState(1);
  const [skuId, setSkuId] = useState("");
  const [objective, setObjective] = useState("balanced");
  const [category, setCategory] = useState("");
  const [categoryId, setCategoryId] = useState("");
  const [budget, setBudget] = useState("");
  const [minimum, setMinimum] = useState("");
  const [bid, setBid] = useState("");
  const [margin, setMargin] = useState("");
  const [start, setStart] = useState(istToday());
  const [strategies, setStrategies] = useState<string[]>(["discovery"]);
  const [keywords, setKeywords] = useState("");
  const [brand, setBrand] = useState("");
  const [launch, setLaunch] = useState("");
  const [negative, setNegative] = useState("");
  const [competitors, setCompetitors] = useState("");
  const [harvests, setHarvests] = useState<Handoff[]>([]);
  const [plan, setPlan] = useState<Proposal>();
  const [message, setMessage] = useState("");
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState(false);
  const catalog = data?.catalog.filter((p) => p.asin) ?? [];
  const item = catalog.find((p) => String(p.id) === skuId);
  useEffect(() => {
    setHarvests([]);
    if (!skuId) return;
    const controller = new AbortController();
    readHandoffs(skuId, controller.signal).then((items) => {
      if (!controller.signal.aborted) setHarvests(items.filter((entry) => entry.campaign === null));
    }).catch(() => { if (!controller.signal.aborted) setHarvests([]); });
    return () => controller.abort();
  }, [skuId]);
  async function prepare(action: "preview" | "save") {
    if (!item) return;
    setBusy(true); setMessage(""); setFailure("");
    try {
      const response = await post("launch/" + action, { asin: item.asin, sku: item.sku, objective, category, category_id: categoryId.trim() || null,
        daily_budget: Number(budget), campaign_minimum: Number(minimum), bid_ceiling: Number(bid),
        target_margin_pct: margin, start, strategies, keywords: split(keywords), brand_terms: split(brand),
        launch_terms: split(launch), negative_terms: split(negative), competitor_asins: split(competitors).map((asin) => asin.toUpperCase()) });
      setPlan(await response.json() as Proposal);
      setStep(3);
      if (action === "save") { setMessage("Launch draft saved below. Review and approve its operations."); refresh(); }
    } catch (error) { setFailure((error as Error).message); }
    finally { setBusy(false); }
  }
  if (!data) return <section className="panel state-panel" role={error ? "alert" : "status"}>{error || "Loading launcher…"}</section>;
  return <div className="profit-stack">
    <section className="panel state-panel"><h2>Build a Sponsored Products campaign</h2>
      <p>Set guardrails, select targeting strategies and review the exact rows. New campaigns start paused.</p>
      {!data.capabilities.SP.drafts ? <p>Launch drafts are only available in Demo and Manual mode.</p> :
        catalog.length === 0 ? <p>Import a product or advertised product report with both an ASIN and a seller SKU. <Link href="/imports">Open Import Centre</Link></p> :
        <form className="profit-form" onSubmit={(event) => { event.preventDefault();
          if (step === 1) setStep(2); else if (step === 2) void prepare("preview"); }}>
          {step === 1 && <><h3>Product and guardrails</h3><div className="profit-fields">
            <label className="profit-field">Product ASIN and SKU<select required value={skuId} onChange={(event) => setSkuId(event.target.value)}>
              <option value="">Select a product</option>{catalog.map((record) => <option value={record.id} key={record.id}>{record.asin} · {record.sku}</option>)}</select></label>
            <label className="profit-field">Business objective<select value={objective} onChange={(event) => setObjective(event.target.value)}>
              <option value="balanced">Balanced discovery</option><option value="profit">Contribution profit</option><option value="launch">Product launch</option>
            </select></label>
            <label className="profit-field">Category label<input required maxLength={70} value={category} onChange={(event) => setCategory(event.target.value)} /></label>
            <label className="profit-field">Total launch budget per day (paise)<input required min={1} type="number" value={budget} onChange={(event) => setBudget(event.target.value)} /></label>
            <label className="profit-field">Account minimum per campaign (paise)<input required min={1} type="number" value={minimum} onChange={(event) => setMinimum(event.target.value)} /></label>
            <label className="profit-field">Maximum planning bid (paise)<input required min={1} type="number" value={bid} onChange={(event) => setBid(event.target.value)} /></label>
            <label className="profit-field">Target margin (%)<input required min={0} max={100} step=".01" type="number" value={margin} onChange={(event) => setMargin(event.target.value)} /></label>
            <label className="profit-field">Start date (India)<input type="date" required min={istToday()} value={start} onChange={(event) => setStart(event.target.value)} /></label>
          </div>{item && <p>Verified profit-based CPC ceiling {rupees(item.max_cpc_paise)} · Sellable stock {item.stock ?? "unavailable"}</p>}
          <Button type="submit">Continue to targeting</Button></>}
          {step === 2 && <><h3>Targeting strategies</h3><fieldset><legend>Choose one or more strategies</legend>
              {options.map((key, index) => <label key={key} className="profit-check"><input type="checkbox" disabled={key === "retargeting"}
                checked={strategies.includes(key)} onChange={(event) => setStrategies(event.target.checked ? [...strategies, key] : strategies.filter((value) => value !== key))} />
                {strategy[index]}{key === "retargeting" && " · Requires officially confirmed audience eligibility"}</label>)}
            </fieldset>
            {harvests.length > 0 && <Button type="button" variant="outline" onClick={() => {
              setKeywords(Array.from(new Set([...split(keywords), ...harvests.map((entry) => entry.term)])).slice(0, 40).join("\n"));
              setStrategies((current) => Array.from(new Set([...current, "exact"])));
            }}>Use {harvests.length} approved keyword handoffs</Button>}
            <div className="profit-fields">
              {([["Available keywords", keywords, setKeywords], ["Brand terms", brand, setBrand], ["Dedicated product launch terms", launch, setLaunch],
                ["Negative exact terms", negative, setNegative], ["Competitor ASINs", competitors, setCompetitors]] as const).map(([label, value, setter]) =>
                <label className="profit-field" key={label}>{label}<textarea rows={3} value={value} onChange={(event) => setter(event.target.value)} placeholder="One per line" /></label>)}
              <label className="profit-field">Verified Amazon category ID<input value={categoryId} onChange={(event) => setCategoryId(event.target.value)} inputMode="numeric" /></label>
            </div><div className="dialog-actions"><Button variant="outline" type="button" onClick={() => setStep(1)}>Back to guardrails</Button>
              <Button type="submit" disabled={!strategies.length || busy}>Generate campaign preview</Button></div>
          </>}
          {step === 3 && plan && <><h3>Campaign preview</h3><Rows proposal={plan} />
            <div className="dialog-actions"><Button variant="outline" type="button" onClick={() => setStep(2)}>Back to targeting</Button>
              <Button type="button" disabled={busy || !!plan.id} onClick={() => void prepare("save")}>Save launch draft</Button></div></>}
          {message && <p role="status">{message}</p>}{failure && <p role="alert" className="risk-text">{failure}</p>}
        </form>}
    </section>
    <Capabilities data={data} />
    <History data={data} refresh={refresh} />
  </div>;
}
