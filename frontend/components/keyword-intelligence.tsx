"use client";

import Link from "next/link";
import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { localGet } from "@/lib/api";
import { istToday } from "@/lib/format";

const path = "api/v1/keyword-intelligence";
type Evidence = { value: unknown; source: string; start: string | null; end: string | null; confidence: string; references: number[][] };
type Entry = { term: string; cluster: string; intent: string; branded: boolean | null; harvest_ready: boolean;
  negative_review: boolean; generated_from: string | null; cpc: Evidence; orders: Evidence; clicks: Evidence; cvr: Evidence;
  volume: Evidence; profitability: Evidence; relevance: Evidence; listing_coverage: Evidence; suggested_bid: Evidence;
  competition: Evidence; frequency_rank: Evidence; campaign_overlap: Evidence; query_performance: Evidence[] };
type Saved = { favorite: boolean; tags: string[]; lists: string[]; campaign: number | null; harvest?: { sku_id: number } };
type Context = { description: string; listing: string; brands: string[]; attributes: string[] };
type Competitor = { asin: string; title: string; brand: string; note: string };
type Workspace = { mode: string; today: string; embedding_configured: boolean; items: Record<string, Saved>;
  products: Record<number, Context>; competitors: Record<string, Competitor>;
  catalog: { id: number; sku: string; asin: string | null; title: string | null }[];
  campaigns: { id: number; label: string }[] };
type Research = { rows: Entry[]; method: string; discovered_count: number; covered_sources: string[]; catalog_performance: Evidence[] };
type Reverse = { asin: string; catalog: Evidence; operator_note: Competitor | null; associations: { term: string; evidence: Evidence }[];
  own_targeting: { id: number; expression: string; campaign_key: string; group_key: string }[]; listing_gaps: string[];
  targeting_review?: Evidence | null; listing_compared: boolean; unavailable: string[] };

export type Handoff = { term: string; sku_id: number; campaign: number | null; day: string };
export function readHandoffs(sku: string | number, signal: AbortSignal) {
  return localGet<Handoff[]>(path + "/handoffs/" + sku, signal);
}

function startDate(today: string) {
  const date = new Date(today + "T00:00:00Z");
  date.setUTCDate(date.getUTCDate() - 29);
  return date.toISOString().slice(0, 10);
}

async function write(route: string, value: unknown, method = "POST") {
  const response = await fetch("/local-api/" + path + route, { method,
    headers: { "Content-Type": "application/json", "X-SellerPilot-Keywords": "1" }, body: JSON.stringify(value) });
  if (!response.ok) {
    const detail = (await response.json().catch(() => null))?.detail;
    throw new Error(typeof detail === "string" ? detail : detail?.[0]?.msg ?? "Keyword workspace request failed.");
  }
  return response.json();
}

const metricNames = { cpc: "CPC (₹)", cvr: "CVR (%)", orders: "Orders", clicks: "Clicks", volume: "Query volume",
  profitability: "Surplus per click (₹)", relevance: "Relevance", listing_coverage: "Listing coverage",
  suggested_bid: "Suggested bid (₹)", competition: "Associated ASINs", campaign_overlap: "Owned campaigns with this term",
  frequency_rank: "Search frequency rank" } as const;
type Metric = keyof typeof metricNames;
type Sort = "term" | "volume" | "cpc" | "orders" | "relevance";

function show(value: unknown): ReactNode {
  if (value === null || value === undefined) return "Unavailable";
  if (typeof value === "object") return Object.entries(value as Record<string, unknown>).filter(([, v]) => v != null)
    .map(([name, item]) => name.replaceAll("_", " ") + " " + String(item)).join(" · ") || "Unavailable";
  return String(value);
}

function MetricEvidence({ label, data }: { label: string; data: Evidence }) {
  return <div><dt>{label}</dt><dd>{show(data.value)} · {data.source} · {data.start ? data.start + " through " + data.end : "No source period"} · {data.confidence}
    {data.references.length > 0 && <small> · Import #{data.references[0][0]}, row {data.references[0][1]}</small>}</dd></div>;
}

function Opportunities({ rows }: { rows: Entry[] }) {
  const data = useMemo(() => {
    const clusters = new Map<string, { label: string; terms: number; ready: number }>();
    for (const item of rows.filter((row) => !row.generated_from)) {
      const current = clusters.get(item.cluster) ?? { label: item.cluster, terms: 0, ready: 0 };
      current.terms++;
      if (item.harvest_ready) current.ready++;
      clusters.set(item.cluster, current);
    }
    return Array.from(clusters.values()).sort((a, b) => b.terms - a.terms).slice(0, 7);
  }, [rows]);
  if (!data.length) return null;
  return <section className="panel state-panel"><h2>Keyword opportunity clusters</h2>
    <p>Observed terms and evidence-ready harvests by local similarity cluster.</p>
    <div aria-hidden="true"><ResponsiveContainer width="100%" height={230}><BarChart data={data} accessibilityLayer={false}>
      <CartesianGrid vertical={false} stroke="var(--line)" /><XAxis dataKey="label" tick={false} />
      <YAxis allowDecimals={false} tick={{ fill: "var(--subtle)" }} /><Tooltip />
      <Bar dataKey="terms" name="Observed terms" fill="#7971ef" radius={[5, 5, 0, 0]} />
      <Bar dataKey="ready" name="Harvest-ready" fill="#27b995" radius={[5, 5, 0, 0]} />
    </BarChart></ResponsiveContainer></div>
    <details><summary>Cluster counts</summary><ul>{data.map((entry) => <li key={entry.label}>{entry.label} · {entry.terms} observed · {entry.ready} harvest-ready</li>)}</ul></details>
  </section>;
}

export function KeywordIntelligence({ reverse = false }: { reverse?: boolean }) {
  const [data, setData] = useState<Workspace>();
  const [analysis, setAnalysis] = useState<Research>();
  const [result, setResult] = useState<Reverse>();
  const [id, setId] = useState("");
  const today = istToday();
  const [start, setStart] = useState(startDate(today));
  const [end, setEnd] = useState(today);
  const [useEmbeddings, setEmbeddings] = useState(false);
  const [asin, setAsin] = useState("");
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("all");
  const [sample, setSample] = useState("");
  const [sort, setSort] = useState<Sort>("orders");
  const [descending, setDescending] = useState(true);
  const [action, setAction] = useState("favorite");
  const [version, reload] = useState(0);
  const scope = { sku_id: id ? Number(id) : null, start, end, use_embeddings: useEmbeddings };
  useEffect(() => {
    const controller = new AbortController();
    localGet<Workspace>(path, controller.signal).then(setData).catch((failure: Error) => {
      if (!controller.signal.aborted) setError(failure.message);
    });
    return () => controller.abort();
  }, [version]);
  async function act(task: () => Promise<void>, success: string) {
    setBusy(true); setStatus(""); setError("");
    try { await task(); setStatus(success); }
    catch (failure) { setError((failure as Error).message); }
    finally { setBusy(false); }
  }
  const rows = useMemo(() => (analysis?.rows ?? []).filter((row) => {
    const saved = data?.items[row.term];
    return row.term.includes(query.trim().toLowerCase()) && (filter === "all" ||
      filter === "favorite" && saved?.favorite || filter === "branded" && row.branded === true ||
      filter === "generic" && row.branded === false || filter === "approved" && saved?.harvest ||
      filter === "review" && row.negative_review || filter.startsWith("list:") && saved?.lists.includes(filter.slice(5)) ||
      filter.startsWith("tag:") && saved?.tags.includes(filter.slice(4)));
  }).sort((a, b) => {
    if (sort === "term") return a.term.localeCompare(b.term) * (descending ? -1 : 1);
    if (a[sort].value == null) return b[sort].value == null ? 0 : 1;
    if (b[sort].value == null) return -1;
    return (Number(a[sort].value) - Number(b[sort].value)) * (descending ? -1 : 1);
  }), [analysis, data, query, filter, sort, descending]);
  if (!data) return <section className="panel state-panel" role={error ? "alert" : "status"}>
    {error || "Loading keyword workspace…"}{error && <button className="button button-outline" onClick={() => reload((n) => n + 1)}>Retry</button>}
  </section>;
  const context = data.products[Number(id)];
  const formNote = data.competitors[asin];
  const savedTerms = Object.keys(data.items);
  const lists = [...new Set(Object.values(data.items).flatMap((item) => item.lists))];
  const tags = [...new Set(Object.values(data.items).flatMap((item) => item.tags))];
  return <div className="profit-stack">
    <section className="panel state-panel">
      <span className="data-chip">{data.mode === "demo" ? "Demo mode · synthetic reports" : "Manual mode · imported evidence"}</span>
      <h2>{reverse ? "ASIN evidence search" : "Keyword opportunity research"}</h2>
      <p>{reverse ? "Look for an ASIN in supplied catalog records, Brand Analytics and your own targeting." : "Discover and compare query evidence, listing coverage and modeled profitability."}</p>
      <form className="profit-form" onSubmit={(event) => {
        event.preventDefault();
        void act(async () => {
          setSelected([]);
          if (reverse) {
            const params = new URLSearchParams({ start, end, ...(id ? { sku_id: id } : {}) });
            setResult(await localGet<Reverse>(path + "/reverse/" + asin + "?" + params, new AbortController().signal));
          } else setAnalysis(await write("/research", scope) as Research);
        }, "Research complete.");
      }}>
        <div className="profit-fields">
          {reverse && <label className="profit-field">Competitor ASIN<input required pattern="[A-Z0-9]{10}" value={asin} maxLength={10}
            onChange={(event) => { setAsin(event.target.value.toUpperCase()); setResult(undefined); }} /></label>}
          <label className="profit-field">Owned product<select value={id} onChange={(event) => { setId(event.target.value); setAnalysis(undefined); setResult(undefined); setSelected([]); }}>
            <option value="">{reverse ? "No listing comparison" : "All advertising data"}</option>
            {data.catalog.map((p) => <option key={p.id} value={p.id}>{p.sku}{p.asin ? " · " + p.asin : ""}</option>)}
          </select></label>
          <label className="profit-field">Research start<input type="date" required max={end} value={start} onChange={(event) => { setStart(event.target.value); setAnalysis(undefined); setResult(undefined); setSelected([]); }} /></label>
          <label className="profit-field">Research end<input type="date" required max={today} min={start} value={end} onChange={(event) => { setEnd(event.target.value); setAnalysis(undefined); setResult(undefined); setSelected([]); }} /></label>
        </div>
        {!reverse && <label className="profit-check"><input type="checkbox" checked={useEmbeddings} disabled={!data.embedding_configured}
          onChange={(event) => setEmbeddings(event.target.checked)} />Use local Ollama embeddings{!data.embedding_configured && " · configure a local embedding model"}</label>}
        <button type="submit" className="button" disabled={busy}>{reverse ? "Inspect ASIN" : "Run keyword research"}</button>
      </form>
      {status && <p role="status">{status}</p>}{error && <p role="alert" className="risk-text">{error}</p>}
    </section>
    {id && <details className="panel profit-editor" key={id + ":" + version}><summary>Product and listing context</summary>
      <form className="profit-form" onSubmit={(event) => {
        event.preventDefault();
        const f = new FormData(event.currentTarget);
        const lines = (key: string) => String(f.get(key)).split("\n").map((s) => s.trim()).filter(Boolean);
        void act(async () => { await write("/product/" + id, { description: f.get("description"), listing: f.get("listing"),
          brands: lines("brands"), attributes: lines("attributes") }, "PUT"); setAnalysis(undefined); setResult(undefined); reload((n) => n + 1); }, "Product context saved.");
      }}>
        <div className="profit-fields">
          <label className="profit-field">Product description<textarea name="description" maxLength={2000} defaultValue={context?.description} /></label>
          <label className="profit-field">Existing listing text<textarea name="listing" maxLength={6000} defaultValue={context?.listing} /></label>
          <label className="profit-field">Brand aliases, one per line<textarea name="brands" defaultValue={context?.brands.join("\n")} /></label>
          <label className="profit-field">Confirmed attributes, one per line<textarea name="attributes" defaultValue={context?.attributes.join("\n")} /></label>
        </div><button className="button button-outline" disabled={busy}>Save product context</button>
      </form>
    </details>}
    {reverse ? <>
      <details className="panel profit-editor" key={asin + ":" + version}><summary>Track a competitor manually</summary>
        <form className="profit-form" onSubmit={(event) => {
          event.preventDefault();
          const f = new FormData(event.currentTarget);
          void act(async () => { await write("/competitor", { asin, title: f.get("title"), brand: f.get("brand"), note: f.get("note") }, "PUT");
            reload((n) => n + 1); }, "Competitor note saved.");
        }}>
          <p>Enter an ASIN above. These fields are operator notes.</p>
          <div className="profit-fields">
            {(["title", "brand", "note"] as const).map((name) => <label className="profit-field" key={name}>Operator {name}
              <input name={name} maxLength={name === "brand" ? 100 : name === "title" ? 300 : 500} defaultValue={formNote?.[name]} /></label>)}
          </div><button className="button button-outline" disabled={busy || asin.length !== 10}>Save competitor note</button>
          {Object.keys(data.competitors).length > 0 && <label className="profit-field">Tracked ASIN<select value={data.competitors[asin] ? asin : ""}
            onChange={(event) => { setAsin(event.target.value); setResult(undefined); }}><option value="">Choose a tracked ASIN</option>
            {Object.keys(data.competitors).map((key) => <option key={key}>{key}</option>)}</select></label>}
        </form>
      </details>
      {result && <section className="panel state-panel"><h2>Evidence for {result.asin}</h2>
        <dl className="details-list"><MetricEvidence label="Authorized catalog" data={result.catalog} /></dl>
        {result.operator_note && <p>Operator notes · {[result.operator_note.title, result.operator_note.brand, result.operator_note.note].filter(Boolean).join(" · ")}</p>}
        <h3>Brand Analytics associations</h3>
        {result.associations.length ? <dl className="details-list">{result.associations.map((item) => <MetricEvidence key={item.term} label={item.term} data={item.evidence} />)}</dl> : <p>No supplied association for this ASIN and period.</p>}
        <h3>Owned ad targeting</h3>
        <p>{result.own_targeting.map((item) => item.campaign_key + " / " + item.group_key).join(" · ") || "No imported targeting references for this ASIN."}</p>
        {result.targeting_review && <dl className="details-list"><MetricEvidence label="Product-target review candidate" data={result.targeting_review} /></dl>}
        <h3>Listing keyword gaps</h3>
        <p>{result.listing_gaps.join(" · ") || (result.listing_compared ? "No supported keyword gaps found." : "Select an owned product and supply listing text to compare.")}</p>
        <p>Unavailable · {result.unavailable.join(" · ")}</p>
      </section>}
    </> : <>
      {analysis && <><Opportunities rows={rows} />
        <section className="panel state-panel"><h2>Keyword evidence table</h2>
          <p>{analysis.discovered_count} observed terms · {analysis.method} · Showing up to 180 observed terms and 12 generated ideas.</p>
          <p>Available reports · {analysis.covered_sources.join(" · ") || "None for this window"}</p>
          <div className="profit-fields">
            <label className="profit-field">Find keywords<input value={query} onChange={(event) => setQuery(event.target.value)} /></label>
            <label className="profit-field">Keyword filter<select value={filter} onChange={(event) => setFilter(event.target.value)}>
              <option value="all">All terms</option><option value="favorite">Favorites</option><option value="branded">Branded</option>
              <option value="generic">Non-branded</option><option value="approved">Approved harvests</option><option value="review">Negative review</option>
              {lists.map((name) => <option key={"l" + name} value={"list:" + name}>List · {name}</option>)}
              {tags.map((name) => <option key={"t" + name} value={"tag:" + name}>Tag · {name}</option>)}
            </select></label>
          </div>
          <div className="table-scroll" role="region" tabIndex={0} aria-label="Keyword evidence"><table><caption className="sr-only">Observed and derived keyword metrics</caption>
            <thead><tr><th scope="col"><input type="checkbox" aria-label="Select visible keywords" checked={!!rows.length && rows.slice(0, 100).every((x) => selected.includes(x.term))}
              onChange={(event) => setSelected(event.target.checked ? rows.slice(0, 100).map((item) => item.term) : [])} /></th>
              {([["term", "Keyword"], ["orders", "Orders"], ["cpc", "CPC (₹)"], ["volume", "Query volume"], ["relevance", "Relevance"]] as [Sort, string][]).map(([key, label]) =>
                <th scope="col" key={key} aria-sort={sort === key ? descending ? "descending" : "ascending" : undefined}>
                  <button type="button" onClick={() => { setSort(key); setDescending(sort === key ? !descending : key !== "term"); }}>{label}</button></th>)}
              <th scope="col">Intent and evidence</th></tr></thead>
            <tbody>{rows.map((item) => <tr key={item.term}><td><input type="checkbox" aria-label={"Select keyword " + item.term} checked={selected.includes(item.term)}
              onChange={(event) => setSelected(event.target.checked ? [...selected, item.term] : selected.filter((x) => x !== item.term))} /></td>
              <th scope="row">{item.term}<small> · {item.generated_from ? "Generated idea" : item.branded === true ? "Branded" : item.branded === false ? "Non-branded" : "Brand unknown"}</small></th>
              {(["orders", "cpc", "volume", "relevance"] as const).map((key) => <td key={key} title={item[key].source + " · " + item[key].confidence}>{show(item[key].value)}</td>)}
              <td><details><summary>{item.intent}</summary>
                <p>Overlap cluster · {item.cluster}{item.negative_review && " · Review negative exact in Smart Negation"}{item.harvest_ready && " · Harvest evidence passes"}</p>
                <dl className="details-list">{(Object.keys(metricNames) as Metric[]).map((key) => <MetricEvidence key={key} label={metricNames[key]} data={item[key]} />)}
                  {item.query_performance.map((point, index) => <MetricEvidence key={index} label="ASIN query funnel" data={point} />)}</dl>
              </details></td></tr>)}</tbody>
          </table></div>
          {!rows.length && <p>No terms match the selected scope. <Link href="/imports">Import authorized reports</Link>.</p>}
        </section>
        {analysis.catalog_performance.length > 0 && <section className="panel state-panel"><h2>ASIN catalog performance</h2><p>Catalog totals cover the ASIN across queries.</p>
          <dl className="details-list">{analysis.catalog_performance.map((point, index) => <MetricEvidence key={index} label="ASIN funnel" data={point} />)}</dl>
        </section>}
      </>}
      <section className="panel state-panel"><h2>Saved keyword workspace</h2>
        <p>{savedTerms.length} saved terms · {selected.length} selected</p>
        <form className="profit-form" onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault(); const f = new FormData(event.currentTarget);
          void act(async () => { await write("/bulk", { action, terms: selected, value: f.get("value") || "",
            campaign: f.get("campaign") ? Number(f.get("campaign")) : null, scope }); reload((n) => n + 1); }, "Keyword collection updated.");
        }}>
          <div className="profit-fields">
            <label className="profit-field">Bulk action<select value={action} onChange={(event) => setAction(event.target.value)}>
              {Object.entries({ favorite: "Favorite", unfavorite: "Remove favorite", tag: "Add tag", list: "Add to list",
                assign: "Assign to campaign", remove: "Remove saved terms", approve: "Approve harvest handoff", revoke: "Revoke handoff" })
                .map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
            {["tag", "list"].includes(action) && <label className="profit-field">Tag or list name<input name="value" required maxLength={60} /></label>}
            {["approve", "assign"].includes(action) && <label className="profit-field">Destination campaign<select name="campaign" required={action === "assign"}>
              <option value="">{action === "approve" ? "Campaign Launcher draft" : "Select a campaign"}</option>
              {data.campaigns.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}</select></label>}
          </div><button className="button button-outline" disabled={!selected.length || selected.length > 100 || busy || (action === "approve" && (!analysis || !id))}>Apply bulk action</button>
        </form>
        {savedTerms.length > 0 && <details><summary>Saved terms and assignments</summary>
          <label className="profit-field">Find saved terms<input value={sample} onChange={(event) => setSample(event.target.value)} /></label>
          <ul>{savedTerms.filter((term) => term.includes(sample.toLowerCase())).slice(0, 120).map((term) => <li key={term}><label className="profit-check">
            <input type="checkbox" checked={selected.includes(term)} onChange={(event) => setSelected(event.target.checked ? [...selected, term] : selected.filter((item) => item !== term))} />
            {term}{data.items[term].favorite && " · Favorite"}{data.items[term].harvest && " · Approved handoff"}{data.items[term].campaign && " · " +
              (data.campaigns.find((c) => c.id === data.items[term].campaign)?.label ?? "Saved campaign")}
            {[...data.items[term].tags, ...data.items[term].lists].map((value) => " · " + value).join("")}</label></li>)}</ul>
        </details>}
      </section>
    </>}
  </div>;
}
