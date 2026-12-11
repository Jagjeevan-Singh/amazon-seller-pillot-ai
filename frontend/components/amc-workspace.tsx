"use client";

import { Activity, ArrowUpRight, Cloud, Database, History, ListChecks, LockKeyhole, Play, Users } from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Button } from "./ui/button";

const prefix = "/local-api/api/v1/amc";
const unavailable = "An eligible Amazon Marketing Cloud instance and authorized connector are required.";
const amazon = "https://advertising.amazon.com/solutions/products/amazon-marketing-cloud";
const tabs = ["Reports", "Query console", "Saved SQL", "Execution history", "Audience Builder", "Connection"] as const;
type Tab = typeof tabs[number];
type Cell = string | number | null;
type Period = { start: string; end: string };
type Results = { columns: string[]; rows: Cell[][]; truncated: boolean; period: Period; source: string; title?: string };
type Entry<T> = { record_key: string; state: string; revision: number; created_at: string; updated_at: string; payload: T };
type Draft = { name: string; label: string; window: number; estimated_size: number | null; suppressed: boolean; destination: string };
type Metadata = { label: string; instance_reference: string };
type Template = { name: string; sql: string };
type Execution = Partial<Results> & { sql: string; error?: string; row_count?: number };
type Report = { key: string; title: string; description: string; sql: string | null };
type Cap = { state: "demo" | "unavailable" | "disabled" | "authorized"; reason: string };
type Workspace = {
  mode: string; enabled: boolean; automation_stopped: boolean; period: Period | null;
  connection: { state: string; record: Entry<Metadata> | null; revision: number; last_verified: string | null };
  capabilities: Record<string, Cap>; reports: Report[]; schema: { table: string; columns: string[] }[];
  segments: { key: string; label: string }[]; templates: Entry<Template>[]; history: Entry<Execution>[]; audiences: Entry<Draft>[];
};

const number = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 });
const time = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata" });
const pretty = (value: string) => value.replaceAll("_", " ").replace(/^\w/, letter => letter.toUpperCase());
const text = (value: Cell) => value === null ? "Unavailable" : typeof value === "number" ? number.format(value) : value;
const stamp = (value: string) => time.format(new Date(/Z$|[+-]\d\d:\d\d$/.test(value) ? value : value + "Z"));

async function request<T>(path = "", method = "GET", data?: unknown, signal?: AbortSignal) {
  const response = await fetch(prefix + path, { method, cache: "no-store", signal,
    headers: method === "GET" ? undefined : { "Content-Type": "application/json", "X-SellerPilot-Amc": "1" },
    body: data === undefined ? undefined : JSON.stringify(data) });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(typeof error.detail === "string" ? error.detail : "The local AMC request could not be completed.");
  }
  return response.json() as Promise<T>;
}

function DataTable({ result }: { result: Pick<Results, "columns" | "rows" | "truncated"> }) {
  if (!result.rows.length) return <p className="amc-empty">This query returned no rows.</p>;
  return <>
    <div className="amc-table-wrap" tabIndex={0} role="region" aria-label="Aggregate data table">
      <table><thead><tr>{result.columns.map((column, index) => <th key={index} scope="col">{pretty(column)}</th>)}</tr></thead>
        <tbody>{result.rows.map((row, index) => <tr key={index}>{row.map((cell, valueIndex) => <td key={valueIndex}>{text(cell)}</td>)}</tr>)}</tbody>
      </table>
    </div>
    {result.truncated && <p>Showing the first 150 rows. Add a filter to narrow the result.</p>}
  </>;
}

function ReportChart({ result }: { result: Results }) {
  const scores = result.rows.map(row => Number(row.at(-1)));
  const largest = Math.max(1, ...scores);
  return <div className="amc-chart" aria-hidden="true">
    {result.rows.map((row, index) => {
      const label = row.slice(0, result.columns[0] === "audience_a" || result.columns[0] === "first_asin_alias" ? 2 : 1).join(" → ");
      return <div className="amc-bar" key={index}>
        <div><span>{label}</span><strong>{number.format(scores[index])}{result.columns.at(-1)?.endsWith("_pct") ? "%" : ""}</strong></div>
        <div className="amc-track"><span style={{ width: Math.max(0, scores[index] / largest * 100) + "%" }} /></div>
      </div>;
    })}
  </div>;
}

export function AmcWorkspace() {
  const [workspace, setWorkspace] = useState<Workspace>();
  const [tab, setTab] = useState<Tab>("Reports");
  const [reportKey, setReportKey] = useState("funnel");
  const [report, setReport] = useState<Results>();
  const [reportError, setReportError] = useState("");
  const [sql, setSql] = useState("");
  const [query, setQuery] = useState<Entry<Execution>>();
  const [editingName, setEditingName] = useState("");
  const [failure, setFailure] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async (signal?: AbortSignal) => {
    try { setWorkspace(await request<Workspace>("", "GET", undefined, signal)); }
    catch (error) { if (!signal?.aborted) setFailure((error as Error).message); }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const refresh = () => { void load(controller.signal); };
    refresh();
    window.addEventListener("sellerpilot-autopilot-stop", refresh);
    return () => { controller.abort(); window.removeEventListener("sellerpilot-autopilot-stop", refresh); };
  }, [load]);

  const demo = workspace?.capabilities.query.state === "demo";
  useEffect(() => {
    if (!demo || tab !== "Reports") return;
    const controller = new AbortController();
    setReport(undefined); setReportError("");
    void request<Results>("/reports/" + reportKey, "GET", undefined, controller.signal)
      .then(setReport).catch((error: Error) => { if (!controller.signal.aborted) setReportError(error.message); });
    return () => controller.abort();
  }, [demo, reportKey, tab]);

  async function action<T>(work: () => Promise<T>, done: (value: T) => void, refresh = true) {
    setBusy(true); setFailure(""); setMessage("");
    try { done(await work()); if (refresh) await load(); }
    catch (error) { setFailure((error as Error).message); }
    finally { setBusy(false); }
  }

  function openSql(value: string, name = "") {
    setSql(value); setEditingName(name); setQuery(undefined); setTab("Query console");
  }

  function runQuery(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void action(() => request<Entry<Execution>>("/queries", "POST", { sql, request_id: crypto.randomUUID() }), setQuery);
  }

  const current = workspace?.connection.record?.payload;
  const activeReport = workspace?.reports.find(item => item.key === reportKey);
  return <div className="amc-workspace">
    <section className="panel amc-hero" aria-label="AMC status">
      <div className="amc-hero-title"><span className="amc-icon"><Cloud size={21} /></span>
        <div><h2>Clean room workspace</h2><p>Aggregated measurement and audience workflows for Amazon Ads.</p></div>
        <span className="amc-tag">{workspace ? demo ? "Synthetic Demo" : workspace.enabled ? "Disconnected" : "Disabled" : "Checking access"}</span>
      </div>
      <div className="amc-overview">
        <div><span>Data source</span><strong>{demo ? "Local synthetic aggregates" : "AMC instance required"}</strong></div>
        <div><span>Measurement period</span><strong>{workspace?.period ? workspace.period.start + " to " + workspace.period.end : "Unavailable"}</strong></div>
        <div><span>Activation</span><strong>{demo ? "Local simulation only" : "Unavailable"}</strong></div>
      </div>
    </section>
    {failure && <div className="panel amc-section amc-message" role="alert">{failure} <Button variant="outline" disabled={busy}
      onClick={() => { setFailure(""); void load(); }}>Refresh status</Button></div>}
    {message && <p className="panel amc-section amc-message" role="status">{message}</p>}
    {!workspace && !failure && <p className="panel amc-section amc-empty" role="status">Loading AMC workspace…</p>}
    {workspace && <>
      {!demo && <section className="panel amc-section amc-locked">
        <LockKeyhole size={19} /><div><h2>{workspace.enabled ? "AMC access required" : "AMC is disabled"}</h2>
          <p>{workspace.enabled ? unavailable : workspace.capabilities.query.reason}</p></div>
      </section>}
      <nav className="amc-nav" aria-label="AMC workspaces">
        {tabs.map(name => <Button key={name} variant={tab === name ? "default" : "outline"} aria-pressed={tab === name}
          onClick={() => { setTab(name); setFailure(""); setMessage(""); }}>{name}</Button>)}
      </nav>
      {tab === "Reports" && <div className="amc-report-layout">
        <section className="panel amc-section amc-report-list" aria-label="Aggregate reports">
          <h2>Measurement</h2>
          {workspace.reports.map(item => <button key={item.key} type="button" aria-pressed={item.key === reportKey}
            onClick={() => setReportKey(item.key)}><Activity size={16} /><span>{item.title}</span></button>)}
        </section>
        <section className="panel amc-section" aria-label={activeReport?.title || "Report"}>
          <div className="amc-heading"><div><h2>{activeReport?.title}</h2><p>{activeReport?.description}</p></div>
            {demo && <Button variant="outline" onClick={() => activeReport?.sql && openSql(activeReport.sql)}><Database size={15} /> Open Demo SQL</Button>}</div>
          {!demo && <p className="amc-empty">{workspace.capabilities[reportKey].reason}</p>}
          {demo && (reportError ? <p className="amc-empty" role="alert">{reportError}</p> :
            report ? <><p className="amc-caption">Synthetic aggregates · {report.period.start} to {report.period.end} IST</p>
              <ReportChart result={report} /><DataTable result={report} /></> :
              <p className="amc-empty" role="status">Loading aggregate report…</p>)}
        </section>
      </div>}
      {tab === "Query console" && <section className="panel amc-section" aria-label="Query console">
        <div className="amc-heading"><div><h2>Query console</h2><p>{demo ? "SQLite · local synthetic aggregate tables" : workspace.capabilities.query.reason}</p></div></div>
        <form onSubmit={runQuery}>
          <label className="amc-field">Query SQL<textarea className="amc-sql" value={sql} maxLength={6000} rows={6}
            disabled={!demo} onChange={event => setSql(event.target.value)} placeholder={demo ? "SELECT stage, cohort_count FROM demo_funnel" : "AMC access required"} /></label>
          <div className="amc-actions"><Button type="submit" disabled={!demo || busy || !sql.trim()}><Play size={15} /> Run Demo query</Button></div>
        </form>
        {demo && <form className="amc-actions" onSubmit={event => {
          event.preventDefault();
          void action(() => request("/templates", "POST", { sql, name: editingName }), () => setMessage("SQL template saved."));
        }}>
          <label className="amc-field">Template name<input value={editingName} onChange={event => setEditingName(event.target.value)} maxLength={80} required /></label>
          <Button disabled={busy || !sql.trim() || !editingName.trim()}>Save template</Button>
        </form>}
        {query && <div className="amc-output">
          <h3>Query result · {pretty(query.state)}</h3>
          {query.payload.error ? <p role="alert">{query.payload.error}</p> : query.payload.columns && query.payload.rows &&
            <DataTable result={{ columns: query.payload.columns, rows: query.payload.rows, truncated: Boolean(query.payload.truncated) }} />}
        </div>}
        {demo && <details className="amc-schema"><summary>Demo schema reference</summary>
          <ul>{workspace.schema.map(item => <li key={item.table}><code>{item.table}</code><span>{item.columns.join(", ")}</span></li>)}</ul>
        </details>}
      </section>}
      {tab === "Saved SQL" && <section className="panel amc-section">
        <h2>Saved SQL templates</h2>
        {!demo ? <p>{workspace.capabilities.templates.reason}</p> : <>
          <h3>Report starters</h3>
          <div className="amc-rows">{workspace.reports.map(item => <div className="amc-row" key={item.key}>
            <div><strong>{item.title}</strong><p>{item.description}</p></div>
            <Button variant="outline" onClick={() => openSql(item.sql || "")}>Load SQL</Button>
          </div>)}</div>
          <h3>Local saved templates</h3>
          {!workspace.templates.length && <p>No saved templates. Save a query from the console to reuse it here.</p>}
          <div className="amc-rows">{workspace.templates.map(item => <div className="amc-row" key={item.record_key}>
            <div><strong>{item.payload.name}</strong><p>Updated {stamp(item.updated_at)} IST</p></div>
            <div className="amc-actions"><Button variant="outline" onClick={() => openSql(item.payload.sql, item.payload.name)}>Open template</Button>
              <Button variant="outline" disabled={busy} onClick={() => void action(() =>
                request("/templates/" + item.record_key + "/" + item.revision, "DELETE"), () => setMessage("Template archived."))}>Archive</Button></div>
          </div>)}</div>
        </>}
      </section>}
      {tab === "Execution history" && <section className="panel amc-section">
        <h2><History size={17} /> Query execution history</h2>
        {!demo ? <p>{workspace.capabilities.history.reason}</p> : !workspace.history.length ? <p>No Demo queries have been run.</p> :
          <div className="amc-rows">{workspace.history.map(item => <div className="amc-row" key={item.record_key}>
            <div><span className="amc-tag">{pretty(item.state)}</span><p>{stamp(item.created_at)} IST · {item.payload.row_count ?? 0} rows</p>
              <code className="amc-snippet">{item.payload.sql}</code></div>
            <Button variant="outline" disabled={busy} onClick={() => void action(
              () => request<Entry<Execution>>("/queries/" + item.record_key), run => { openSql(run.payload.sql); setQuery(run); }, false)}>Open run</Button>
          </div>)}</div>}
      </section>}
      {tab === "Audience Builder" && <section className="panel amc-section">
        <h2><Users size={18} /> Audience Builder</h2>
        {!demo ? <p>{workspace.capabilities.audience_builder.reason} Activation also requires a separately authorized destination.</p> : <>
          <p>Choose a synthetic aggregate segment, review its size, then explicitly approve and simulate activation. The only destination is the local workspace.</p>
          <form className="amc-audience-form" onSubmit={event => {
            event.preventDefault();
            const fields = new FormData(event.currentTarget);
            void action(() => request<Entry<Draft>>("/audiences", "POST", { request_id: crypto.randomUUID(),
              name: fields.get("name"), segment: fields.get("segment"), window: Number(fields.get("window")) }),
            () => setMessage("Audience preview saved."));
          }}>
            <label className="amc-field">Audience name<input name="name" required maxLength={80} placeholder="Product viewers to review" /></label>
            <label className="amc-field">Segment<select name="segment" aria-label="Segment">{workspace.segments.map(item =>
              <option key={item.key} value={item.key}>{item.label}</option>)}</select></label>
            <label className="amc-field">Lookback<select name="window" aria-label="Lookback" defaultValue="28">
              <option value="7">7 days</option><option value="14">14 days</option><option value="28">28 days</option>
            </select></label>
            <Button disabled={busy}>Create audience preview</Button>
          </form>
          <h3><ListChecks size={16} /> Activation workflow</h3>
          {workspace.automation_stopped && <p>Automation is stopped. Approval and simulation are paused.</p>}
          {!workspace.audiences.length && <p>No audience drafts yet.</p>}
          <div className="amc-rows">{workspace.audiences.map(item => <div className="amc-row" key={item.record_key}>
            <div><strong>{item.payload.name}</strong> <span className="amc-tag">{pretty(item.state)}</span>
              <p>{item.payload.label} · {item.payload.window} days · {item.payload.destination}</p>
              <p>{item.payload.suppressed ? "Estimate suppressed · below the local Demo cohort floor" :
                "Synthetic estimate · " + text(item.payload.estimated_size)}</p></div>
            {item.state !== "simulated" && <Button variant="outline"
              disabled={busy || workspace.automation_stopped || item.payload.suppressed}
              onClick={() => {
                const step = item.state === "draft" ? "approve" : "simulate";
                void action(() => request("/audiences/" + item.record_key + "/" + step, "POST", { revision: item.revision, approved: true }),
                  () => setMessage(step === "approve" ? "Audience approved for local simulation." : "Local activation simulation recorded."));
              }}>{item.state === "draft" ? "Approve audience" : "Simulate activation"}</Button>}
          </div>)}</div>
        </>}
      </section>}
      {tab === "Connection" && <section className="panel amc-section">
        <div className="amc-heading"><div><h2>Connection management</h2>
          <p>Save a local display name and instance reference for setup tracking. Verified connection status requires an authorized provider.</p></div>
          <a className="amc-link" href={amazon} target="_blank" rel="noreferrer">Official AMC access <ArrowUpRight size={14} /></a></div>
        <form className="amc-actions" key={workspace.connection.revision} onSubmit={event => {
          event.preventDefault();
          const fields = new FormData(event.currentTarget);
          void action(() => request("/connection", "PUT", { label: fields.get("label"), instance_reference: fields.get("instance"),
            revision: workspace.connection.revision }), () => setMessage("Local connection metadata saved."));
        }}>
          <label className="amc-field">Connection label<input name="label" disabled={!workspace.enabled} required maxLength={80} defaultValue={current?.label} placeholder="Bold & Brew AMC" /></label>
          <label className="amc-field">Instance reference<input name="instance" disabled={!workspace.enabled} maxLength={80}
            pattern={"[a-zA-Z0-9_\\-]*"} defaultValue={current?.instance_reference} placeholder="Optional instance reference" /></label>
          <Button disabled={busy || !workspace.enabled}>Save connection metadata</Button>
          {current && <Button type="button" variant="outline" disabled={busy || !workspace.enabled} onClick={() => void action(
            () => request("/connection/" + workspace.connection.revision, "DELETE"), () => setMessage("Local connection metadata cleared."))}>Clear local record</Button>}
        </form>
        <p className="amc-caption">Last verified · {workspace.connection.last_verified ? stamp(workspace.connection.last_verified) + " IST" : "Unavailable"}</p>
        <h3>Capability registry</h3>
        <div className="amc-cap-list">{Object.entries(workspace.capabilities).map(([key, value]) => <div className="amc-cap" key={key}>
          <span>{workspace.reports.find(item => item.key === key)?.title || pretty(key)}</span>
          <span className="amc-tag">{pretty(value.state)}</span><small>{value.reason}</small>
        </div>)}</div>
      </section>}
    </>}
  </div>;
}
