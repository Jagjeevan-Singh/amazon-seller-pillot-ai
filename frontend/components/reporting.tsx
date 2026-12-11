"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ArrowDown, ArrowUp, Bell, CalendarClock, Download, Plus, Sparkles } from "lucide-react";
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Button } from "./ui/button";

const root = "/local-api/api/v1/reports";
const formats = ["pdf", "csv", "xlsx"] as const;
type Format = typeof formats[number];
type Widget = { dataset: string; dimension: string; metrics: string[]; aggregations?: Record<string, string>;
  chart: string; campaign: string; sku: string; brand_terms: string[] };
type Spec = { title: string; period: string; start?: string | null; end?: string | null; comparison: string; widgets: Widget[] };
type Schedule = { enabled: boolean; cadence: string; hour: number; minute: number; weekday: number; monthday: number };
type Template = { id: number; revision: number; name: string; spec: Spec; schedule: Schedule };
type Run = { id: number; name: string; slot: string; status: string; error: string | null };
type Dataset = { label: string; dimensions: string[]; aggregations: Record<string, string>; defaults: string[] };
type Workspace = { mode: string; worker_enabled: boolean; ollama_enabled: boolean; templates: Template[];
  runs: Run[]; datasets: Record<string, Dataset>; metrics: Record<string, string> };
type Table = { title: string; dimension: string; metrics: string[]; chart: string; source: string; caveat: string; start: string; end: string;
  rows: Record<string, string | number | null>[] };
type Report = { title: string; mode: string; tables: Table[]; comparison: Table[] };
type Alert = { id: number; title: string; detail: string; path: string; created_at: string; read_at: string | null; deliveries: Record<string, string> };
type Preferences = { enabled: string[]; cooldown_hours: number; spend_change_pct: number; acos_increase_points: number;
  sales_drop_pct: number; stale_days: number; campaign_cpc_rise_pct: number; email: boolean; telegram: boolean; disclosures_confirmed: boolean };
type Notices = { alerts: Alert[]; unread: number; preferences: Preferences; types: Record<string, string>; channels: Record<"email" | "telegram", boolean> };
const scheduleDefault: Schedule = { enabled: false, cadence: "weekly", hour: 9, minute: 0, weekday: 0, monthday: 1 };
const indianDate = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata" });
const number = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 });
const currency = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 });
const moneyKeys = new Set(["sales", "spend", "cpc", "net", "contribution", "budget"]);
const pctKeys = new Set(["acos", "ctr", "cvr", "tacos", "usage"]);
const routes = new Set(["/", "/campaigns", "/dayparting", "/autopilot", "/integrations", "/imports", "/reports", "/inventory", "/profit"]);
const scopedCampaign = new Set(["campaign", "ad_group", "search_term", "keyword", "brand", "placement", "waste", "budget"]);

function stamp(value: string) {
  return indianDate.format(new Date(/Z$|[+-]\d{2}:\d{2}$/.test(value) ? value : value + "Z")) + " IST";
}

function metric(key: string, value: string | number | null) {
  if (value == null) return "Unavailable";
  return moneyKeys.has(key) ? currency.format(Number(value)) : number.format(Number(value)) + (pctKeys.has(key) ? "%" : "");
}

const headers = { "Content-Type": "application/json", "X-SellerPilot-Reports": "1" };

async function request(path = "", method = "GET", body?: unknown, signal?: AbortSignal) {
  const response = await fetch(root + path, { method, cache: "no-store", signal, headers,
    body: body === undefined ? undefined : JSON.stringify(body) });
  if (!response.ok) {
    const detail = (await response.json().catch(() => null))?.detail;
    throw new Error(typeof detail === "string" ? detail : detail?.[0]?.msg ?? "The local reports API could not complete this request.");
  }
  return response;
}

async function call<T>(path = "", method = "GET", body?: unknown, signal?: AbortSignal) {
  return (await request(path, method, body, signal)).json() as Promise<T>;
}

async function download(spec: Spec, format: Format) {
  const response = await request("/export?format=" + format, "POST", spec);
  const url = URL.createObjectURL(await response.blob());
  const anchor = document.createElement("a");
  anchor.href = url; anchor.download = "sellerpilot-report." + format; anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function useLoad<T>(path = "") {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const ctrl = new AbortController();
    call<T>(path, "GET", undefined, ctrl.signal).then(setData).catch((failure: Error) => {
      if (failure.name !== "AbortError") setError(failure.message);
    });
    return () => ctrl.abort();
  }, [path, revision]);
  function reload() { setError(""); setRevision((state) => state + 1); }
  async function act(work: () => Promise<void>, message: string, refresh = false) {
    setBusy(true); setError(""); setStatus("");
    try { await work(); setStatus(message); if (refresh) reload(); }
    catch (problem) { setError((problem as Error).message); }
    finally { setBusy(false); }
  }
  return { data, error, busy, status, reload, act };
}

function Feedback({ error, busy, status, reload }: { error: string; busy: boolean; status: string; reload: () => void }) {
  return <>{(busy || status) && <p role="status">{busy ? "Working on the local report…" : status}</p>}
    {error && <div className="panel state-panel"><p role="alert">{error}</p>
      <Button variant="outline" onClick={reload}>Reload workspace</Button></div>}</>;
}

function ChartTable({ table, names }: { table: Table; names: Record<string, string> }) {
  const [chosen, setChosen] = useState("");
  const key = table.metrics.includes(chosen) ? chosen : table.metrics[0];
  const points = table.rows.slice(0, 60).map((row) => ({ name: row.label, value: row[key] == null ? null : Number(row[key]) }));
  const axes = <><CartesianGrid stroke="var(--line)" vertical={false} />
    <XAxis dataKey="name" minTickGap={20} tick={{ fill: "var(--muted)", fontSize: 10 }} tickFormatter={(v) => String(v).slice(0, 12)} />
    <YAxis width={48} tick={{ fill: "var(--muted)", fontSize: 10 }} />
    <Tooltip formatter={(v) => [metric(key, Number(v)), names[key]]} contentStyle={{ background: "var(--panel-raised)", borderColor: "var(--line)" }} /></>;
  return <article className="panel report-block"><h3>{table.title}</h3><p>{table.start} to {table.end} IST · {table.source}</p>
    {table.chart !== "table" && !!table.rows.length && <>
      <label className="profit-field report-chart-select">Chart metric<select value={key} onChange={(e) => setChosen(e.target.value)}>
        {table.metrics.map((m) => <option key={m} value={m}>{names[m]}</option>)}</select></label>
      {points.some(({ value }) => value != null) ? <div className="report-chart" role="img" aria-label={names[key] + " chart for " + table.title}>
        <ResponsiveContainer width="100%" height="100%">{table.chart === "line" ?
          <LineChart data={points} accessibilityLayer={false}>{axes}
            <Line dataKey="value" stroke="var(--chart-primary)" isAnimationActive={false} connectNulls={false} /></LineChart> :
          <BarChart data={points} accessibilityLayer={false}>{axes}<Bar dataKey="value" fill="var(--chart-primary)" maxBarSize={40}
            radius={[4, 4, 0, 0]} isAnimationActive={false} /></BarChart>}</ResponsiveContainer>
      </div> : <p>Chart values unavailable.</p>}
      {table.rows.length > 60 && <p>Chart shows the first 60 rows.</p>}
    </>}
    {table.rows.length ? <details className="report-detail" open={table.chart === "table" ? true : undefined}>
      <summary>Data table · {table.rows.length} rows</summary><div className="table-scroll" role="region" aria-label={table.title + " data"} tabIndex={0}>
      <table><thead><tr><th scope="col">{table.dimension}</th>{table.metrics.map((m) => <th scope="col" key={m}>{names[m]}</th>)}</tr></thead>
        <tbody>{table.rows.map((row, i) => <tr key={i}><th scope="row">{row.label}</th>
          {table.metrics.map((m) => <td key={m}>{metric(m, row[m])}</td>)}</tr>)}</tbody></table></div>
    </details> : <p>No eligible data for this widget.</p>}
    {!!table.caveat && <p>{table.caveat}</p>}
  </article>;
}

function Result({ data, names }: { data: Report; names: Record<string, string> }) {
  return <section className="report-results"><div className="report-section-heading"><h2>{data.title}</h2>
    <span className="data-chip">{data.mode === "demo" ? "Synthetic Demo data" : "Manual report data"}</span></div>
    <div className="report-widget-grid">{data.tables.map((table, i) => <ChartTable key={i} table={table} names={names} />)}</div>
    {!!data.comparison.length && <><h3 className="report-comparison">Comparison period</h3>
      <div className="report-widget-grid">{data.comparison.map((table, i) => <ChartTable key={i} table={table} names={names} />)}</div></>}
  </section>;
}

function defaultWidget(key: string, data: Workspace): Widget {
  return { dataset: key, dimension: data.datasets[key].dimensions[0], metrics: data.datasets[key].defaults, chart: "bar",
    campaign: "", sku: "", brand_terms: ["Bold & Brew", "Bold and Brew"] };
}

function ScheduleFields({ schedule, set, worker }: { schedule: Schedule; set: (value: Schedule) => void; worker: boolean }) {
  return <details className="report-detail"><summary>Schedule in Asia/Kolkata</summary>
    <p>{worker ? "The local worker is enabled." : "The worker is disabled. Use Run due reports in Reports & Notifications."}
      {" "}Jobs cannot run while this computer is offline. The newest slot can recover for two days.</p>
    <label className="report-toggle"><input type="checkbox" checked={schedule.enabled} onChange={(e) => set({ ...schedule, enabled: e.target.checked })} />
      Enable this template’s schedule</label>
    {schedule.enabled && <div className="report-form">
      <label className="profit-field">Cadence<select value={schedule.cadence} onChange={(e) => set({ ...schedule, cadence: e.target.value })}>
        <option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly">Monthly</option></select></label>
      <label className="profit-field">Run time (IST)<input type="time" value={String(schedule.hour).padStart(2, "0") + ":" + String(schedule.minute).padStart(2, "0")}
        onChange={(e) => { const [hour, minute] = e.target.value.split(":").map(Number); if (Number.isInteger(hour) && Number.isInteger(minute)) set({ ...schedule, hour, minute }); }} /></label>
      {schedule.cadence === "weekly" && <label className="profit-field">Weekday<select value={schedule.weekday} onChange={(e) => set({ ...schedule, weekday: Number(e.target.value) })}>
        {["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"].map((day, i) => <option key={day} value={i}>{day}</option>)}</select></label>}
      {schedule.cadence === "monthly" && <label className="profit-field">Month day (1–28)<input type="number" min={1} max={28} value={schedule.monthday}
        onChange={(e) => set({ ...schedule, monthday: Number(e.target.value) })} /></label>}
    </div>}
  </details>;
}

export function ReportBuilder() {
  const store = useLoad<Workspace>();
  const [question, setQuestion] = useState("");
  const [draft, setDraft] = useState<Spec>();
  const [selected, setSelected] = useState<{ id: number; revision: number }>();
  const [schedule, setSchedule] = useState(scheduleDefault);
  const [result, setResult] = useState<Report>();
  const data = store.data;
  const spec = draft ?? (data ? { title: "Business performance", period: "last_7", comparison: "none", widgets: [defaultWidget("business", data)] } : undefined);
  function edit(next?: Spec) { setDraft(next); setResult(undefined); }
  function reset() { edit(); setSelected(undefined); setSchedule(scheduleDefault); }
  const presets = ["Weekly business sales compared with last week", "Placement performance and ad group spending", "SKU and ASIN profit this month"];
  return <div className="reports-layout">
    <section className="panel state-panel report-hero"><span className="report-icon"><Sparkles size={20} /></span>
      <div><h2>Build a report</h2><p>Draft from a natural-language request or configure the widgets directly.</p></div>
      {data && <span className="data-chip">{data.mode === "demo" ? "Demo mode" : "Manual mode"}</span>}</section>
    <Feedback {...store} />
    {!data && !store.error && <p role="status">Loading the local report workspace…</p>}
    {data && spec && <>
      <form className="panel state-panel" onSubmit={(event) => {
        event.preventDefault();
        void store.act(async () => {
          const response = await call<{ spec: Spec }>("/draft", "POST", { question });
          reset(); edit(response.spec);
        }, "Validated report specification ready.");
      }}>
        <label className="profit-field">Describe your report<textarea rows={2} value={question} maxLength={600}
          onChange={(e) => setQuestion(e.target.value)} placeholder="Example: placement performance last month with a bar chart" /></label>
        <div className="report-actions">{presets.map((item) => <button type="button" className="button button-outline" key={item}
          onClick={() => setQuestion(item)} disabled={store.busy}>{item}</button>)}</div>
        <Button type="submit" disabled={store.busy || question.trim().length < 3}>Draft report specification</Button>
        <p>{data.ollama_enabled ? "Local Ollama planning enabled." : "Deterministic natural-language reporting enabled."}</p>
      </form>
      <section className="panel state-panel"><div className="report-section-heading"><h2>Report configuration</h2>
        <Button variant="outline" onClick={reset} disabled={store.busy}><Plus size={15} /> New report</Button></div>
        <div className="report-form">
          <label className="profit-field">Saved template<select value={selected?.id ?? ""} onChange={(e) => {
            const saved = data.templates.find((item) => item.id === Number(e.target.value));
            if (saved) { edit(saved.spec); setSelected({ id: saved.id, revision: saved.revision }); setSchedule(saved.schedule); } else reset();
          }}><option value="">Unsaved report</option>{data.templates.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
          <label className="profit-field">Report title<input value={spec.title} maxLength={100} onChange={(e) => edit({ ...spec, title: e.target.value })} /></label>
          <label className="profit-field">Report period<select value={spec.period} onChange={(e) => edit({ ...spec, period: e.target.value, start: null, end: null })}>
            {Object.entries({ last_7: "Last 7 completed days", last_28: "Last 28 completed days", this_week: "Week to date",
              last_week: "Last week", this_month: "Month to date", last_month: "Last month", custom: "Custom dates" })
              .map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
          <label className="profit-field">Comparison<select value={spec.comparison} onChange={(e) => edit({ ...spec, comparison: e.target.value })}>
            <option value="none">None</option><option value="previous_period">Previous equal period</option><option value="previous_week">Previous week</option>
            <option value="previous_month">Previous month</option></select></label>
          {spec.period === "custom" && <><label className="profit-field">Start date<input type="date" value={spec.start ?? ""} onChange={(e) => edit({ ...spec, start: e.target.value })} /></label>
            <label className="profit-field">End date<input type="date" value={spec.end ?? ""} onChange={(e) => edit({ ...spec, end: e.target.value })} /></label></>}
        </div>
        {spec.widgets.map((item, i) => {
          const info = data.datasets[item.dataset];
          const change = (next: Widget) => edit({ ...spec, widgets: spec.widgets.map((original, j) => j === i ? next : original) });
          const move = (step: number) => { const widgets = [...spec.widgets]; [widgets[i], widgets[i + step]] = [widgets[i + step], widgets[i]]; edit({ ...spec, widgets }); };
          return <section key={i + ":" + item.dataset} className="report-widget-settings" aria-label={info.label + " widget " + (i + 1)}>
            <div className="report-section-heading"><h3>{info.label}</h3><div className="report-actions">
              <Button variant="outline" aria-label={"Move widget " + (i + 1) + " up"} disabled={i === 0 || store.busy} onClick={() => move(-1)}><ArrowUp size={14} /></Button>
              <Button variant="outline" aria-label={"Move widget " + (i + 1) + " down"} disabled={i + 1 === spec.widgets.length || store.busy} onClick={() => move(1)}><ArrowDown size={14} /></Button>
              <Button variant="outline" disabled={spec.widgets.length <= 1 || store.busy} onClick={() => edit({ ...spec, widgets: spec.widgets.filter((_, j) => j !== i) })}>Remove widget</Button>
            </div></div>
            <div className="report-form">
              <label className="profit-field">Dataset<select value={item.dataset} onChange={(e) => change(defaultWidget(e.target.value, data))}>
                {Object.entries(data.datasets).map(([key, value]) => <option key={key} value={key}>{value.label}</option>)}</select></label>
              <label className="profit-field">Dimension<select value={item.dimension} onChange={(e) => change({ ...item, dimension: e.target.value })}>
                {info.dimensions.map((key) => <option key={key} value={key}>{key.replaceAll("_", " ")}</option>)}</select></label>
              <label className="profit-field">Chart style<select value={item.chart} onChange={(e) => change({ ...item, chart: e.target.value })}>
                <option value="bar">Bar chart</option><option value="line">Line chart</option><option value="table">Table</option></select></label>
              {scopedCampaign.has(item.dataset) && <label className="profit-field">Campaign ID or name<input value={item.campaign} maxLength={120}
                onChange={(e) => change({ ...item, campaign: e.target.value })} /></label>}
              {["sku_profit", "asin_profit", "inventory"].includes(item.dataset) && <label className="profit-field">SKU or ASIN<input value={item.sku}
                maxLength={80} onChange={(e) => change({ ...item, sku: e.target.value })} /></label>}
              {item.dataset === "brand" && <label className="profit-field">Brand phrases, separated by commas
                <input defaultValue={item.brand_terms.join(", ")} onBlur={(e) => change({ ...item,
                  brand_terms: e.target.value.split(",").map((term) => term.trim()).filter(Boolean) })} /></label>}
            </div><fieldset className="report-checks"><legend>Metrics and aggregation</legend>
              {Object.entries(info.aggregations).map(([key, aggregation]) => <label key={key}><input type="checkbox" checked={item.metrics.includes(key)}
                disabled={store.busy || (!item.metrics.includes(key) && item.metrics.length >= 5)}
                onChange={(e) => { const metrics = e.target.checked ? [...item.metrics, key] : item.metrics.filter((m) => m !== key);
                  if (metrics.length) change({ ...item, metrics, aggregations: undefined }); }} />{data.metrics[key]} <small>· {aggregation}</small></label>)}
            </fieldset>
          </section>;
        })}
        <div className="report-actions">
          <Button variant="outline" disabled={store.busy || spec.widgets.length >= 8} onClick={() => edit({ ...spec, widgets: [...spec.widgets, defaultWidget("campaign", data)] })}><Plus size={14} /> Add widget</Button>
          <Button disabled={store.busy} onClick={() => store.act(async () => setResult(await call<Report>("/preview", "POST", spec)), "Report generated.")}>Preview report</Button></div>
        <ScheduleFields schedule={schedule} set={setSchedule} worker={data.worker_enabled} />
        <div className="report-actions"><Button variant="outline" disabled={store.busy} onClick={() => store.act(async () => {
          setSelected(await call<{ id: number; revision: number }>("/templates", "PUT", { ...selected, spec, schedule }));
        }, "Report template saved.", true)}>Save report template</Button>
        {result && formats.map((f) => <Button key={f} variant="outline" disabled={store.busy}
          onClick={() => store.act(() => download(spec, f), f.toUpperCase() + " exported.")}><Download size={14} /> {f.toUpperCase()}</Button>)}</div>
      </section>
      {result && <Result data={result} names={data.metrics} />}
    </>}
  </div>;
}

const limits: [keyof Preferences, string, number, number][] = [
  ["cooldown_hours", "Cooldown hours", 1, 168], ["spend_change_pct", "Spend increase (%)", 5, 500],
  ["acos_increase_points", "ACoS increase (points)", 1, 100], ["sales_drop_pct", "Sales drop (%)", 5, 100],
  ["stale_days", "Stale coverage (days)", 1, 90], ["campaign_cpc_rise_pct", "Campaign CPC rise (%)", 5, 500],
];

function SettingsPane({ data, busy, save }: { data: Notices; busy: boolean; save: (prefs: Preferences) => void }) {
  const [prefs, setPrefs] = useState(data.preferences);
  return <details className="report-detail"><summary>Notification preferences and thresholds</summary>
    <fieldset className="report-checks" disabled={busy}><legend>Local alert types</legend>
      {Object.entries(data.types).map(([key, label]) => <label key={key}><input type="checkbox" checked={prefs.enabled.includes(key)}
        onChange={(e) => setPrefs({ ...prefs, enabled: e.target.checked ? [...prefs.enabled, key] : prefs.enabled.filter((item) => item !== key) })} />{label}</label>)}
    </fieldset>
    <div className="report-form">{limits.map(([key, label, min, max]) => <label className="profit-field" key={key}>{label}
      <input type="number" min={min} max={max} value={Number(prefs[key])} onChange={(e) => setPrefs({ ...prefs, [key]: Number(e.target.value) })} />
    </label>)}</div>
    <p>Only enable external channels if your Amazon data-sharing disclosures and policies permit it. The message is a generic notice.</p>
    <label className="report-toggle"><input type="checkbox" checked={prefs.disclosures_confirmed} onChange={(e) => setPrefs({ ...prefs,
      disclosures_confirmed: e.target.checked, ...(e.target.checked ? {} : { email: false, telegram: false }) })} />I confirm permission for external notifications</label>
    {(["email", "telegram"] as const).map((key) => <label className="report-toggle" key={key}>
      <input type="checkbox" checked={prefs[key]} disabled={busy || !prefs.disclosures_confirmed || !data.channels[key]}
        onChange={(e) => setPrefs({ ...prefs, [key]: e.target.checked })} />
      {key === "email" ? "Email" : "Telegram"} {data.channels[key] ? "" : "· configuration required"}</label>)}
    <Button disabled={busy} variant="outline" onClick={() => save(prefs)}>Save notification preferences</Button>
  </details>;
}

export function ReportingCentre() {
  const reports = useLoad<Workspace>();
  const alerts = useLoad<Notices>("/notifications");
  const [snapshot, setSnapshot] = useState<Report>();
  const [permission, setPermission] = useState("");
  const workspace = reports.data;
  const data = alerts.data;
  const latest = data?.alerts.find((item) => !item.read_at)?.id;
  useEffect(() => {
    const timer = setInterval(alerts.reload, 60000);
    return () => clearInterval(timer);
  }, [alerts.reload]);
  useEffect(() => {
    if (!latest || typeof Notification === "undefined" || Notification.permission !== "granted") return;
    const identifier = "sellerpilot-desktop-alert-id:" + workspace?.mode;
    try {
      if (localStorage.getItem("sellerpilot-desktop-alerts") !== "1" || localStorage.getItem(identifier) === String(latest)) return;
      new Notification("SellerPilot AI", { body: "A local notification is available in SellerPilot." });
      localStorage.setItem(identifier, String(latest));
    } catch { /* In-app delivery remains available. */ }
  }, [latest, workspace?.mode]);
  function mark(ids: number[] | null) {
    return alerts.act(async () => { await call("/notifications/read", "PUT", { ids }); }, "Notifications marked as read.", true);
  }
  return <div className="reports-layout">
    <section className="panel state-panel report-hero"><span className="report-icon"><CalendarClock size={20} /></span>
      <div><h2>Reporting and alerts</h2><p>Scheduled snapshots and local notification history for this workspace.</p></div>
      {workspace && <span className="data-chip">{workspace.mode === "demo" ? "Demo mode" : "Manual mode"}</span>}</section>
    <Feedback {...reports} /><Feedback {...alerts} />
    <section className="panel state-panel"><div className="report-section-heading"><h2>Scheduled reports</h2>
      <span className="data-chip">{workspace?.worker_enabled ? "Worker enabled" : "Worker unavailable or disabled"}</span></div>
      <p>Jobs run while SellerPilot and the computer are online. The newest due slot can recover on restart.</p>
      <div className="report-actions"><Link href="/report-builder" className="button button-outline">Open Report Builder</Link>
        <Button disabled={reports.busy || !workspace} onClick={() => reports.act(async () => {
          await call("/run-due", "POST"); alerts.reload();
        }, "Scheduled reports and alerts checked.", true)}>Run due reports and check alerts</Button></div>
      {workspace?.runs.length ? <div className="table-scroll" role="region" aria-label="Scheduled report runs" tabIndex={0}>
        <table><thead><tr><th scope="col">Report</th><th scope="col">IST slot</th><th scope="col">Status</th><th scope="col">Actions</th></tr></thead>
          <tbody>{workspace.runs.map((run) => <tr key={run.id}><th scope="row">{run.name}</th><td>{stamp(run.slot)}</td>
            <td>{run.status}{run.error && <span className="report-secondary">{run.error}</span>}</td><td>{run.status === "complete" ?
              <div className="report-actions"><Button variant="outline" onClick={() => reports.act(async () =>
                setSnapshot(await call<Report>("/runs/" + run.id)), "Scheduled snapshot opened.")}>View snapshot</Button>
                {formats.map((f) => <a className="button button-outline" key={f} href={root + "/runs/" + run.id + "/export?format=" + f}>{f.toUpperCase()}</a>)}</div> :
              "Snapshot unavailable"}</td></tr>)}</tbody></table></div> : <p>No scheduled runs recorded.</p>}
    </section>
    {snapshot && workspace && <Result data={snapshot} names={workspace.metrics} />}
    <section className="panel state-panel"><div className="report-section-heading"><h2>Notification history</h2>
      <span className="data-chip">{data ? data.unread + " unread" : "Loading alerts"}</span></div>
      <div className="report-actions"><Button variant="outline" disabled={alerts.busy || !data?.unread} onClick={() => mark(null)}>Mark all report alerts as read</Button>
        <Button variant="outline" onClick={async () => {
          if (typeof Notification === "undefined") { setPermission("Desktop notifications are unavailable in this browser."); return; }
          try {
            const permission = await Notification.requestPermission();
            if (permission === "granted") localStorage.setItem("sellerpilot-desktop-alerts", "1");
            setPermission(permission === "granted" ? "Generic desktop notices enabled." : "Desktop permission was not granted.");
          } catch { setPermission("Desktop notifications are unavailable in this browser."); }
        }}><Bell size={14} /> Enable desktop notices</Button></div>
      {!!permission && <p role="status">{permission}</p>}
      {data?.alerts.length ? <div className="report-notices">{data.alerts.map((item) => <article key={item.id}>
        <div><strong>{item.title}</strong><p>{item.detail}</p><small>{stamp(item.created_at)} · {item.read_at ? "Read" : "Unread"}
          {!!Object.keys(item.deliveries).length && " · " + Object.entries(item.deliveries).map(([key, value]) => key + " " + value.replaceAll("_", " ")).join(", ")}</small></div>
        <div className="report-actions">{routes.has(item.path) && <Link href={item.path} className="button button-outline">Open workspace</Link>}
          {!item.read_at && <Button disabled={alerts.busy} variant="outline" onClick={() => mark([item.id])}>Mark as read</Button>}</div>
      </article>)}</div> : <p>No report notifications recorded.</p>}
      {data && <SettingsPane key={JSON.stringify(data.preferences)} data={data} busy={alerts.busy}
        save={(preferences) => alerts.act(async () => { await call("/notifications/preferences", "PUT", preferences); },
          "Notification preferences saved.", true)} />}
    </section>
  </div>;
}
