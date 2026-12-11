"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { CalendarClock, Play, ShieldCheck } from "lucide-react";
import { localGet } from "@/lib/api";
import { Button } from "./ui/button";

const base = "api/v1/dayparting";
const weekdays = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const hours = Array.from({ length: 24 }, (_, index) => index);
const pad = (value: number) => String(value).padStart(2, "0");
const multiplier = (value: number) => (value / 100).toFixed(value % 100 ? 2 : 0) + "%";
type Window = { weekday: number; start: number; end: number; multiplier: number };
type Event = { name: string; kind: "holiday" | "promotion"; start: string; end: string; multiplier: number };
type Policy = { timezone: string; kind: "manual" | "recommended"; enabled: boolean; windows: Window[]; events: Event[];
  lookback: number; min_clicks: number; min_dates: number; high: number; low: number };
type Metric = "cvr_pct" | "cpc" | "spend" | "ad_sales" | "acos_pct" | "roas" | "orders";
const labels: Record<Metric, string> = { cvr_pct: "Mature CVR", cpc: "CPC", spend: "Spend", ad_sales: "Mature ad sales", acos_pct: "Mature ACoS", roas: "Mature ROAS", orders: "Mature orders" };
type Cell = { weekday: number; hour: number; metrics: Record<Metric, string | number | null>; mature_cpc: string | null;
  mature_clicks: number | null; mature_dates: number; sources: string[]; import_jobs: number[];
  cvr_interval: number[] | null; surplus_per_click: (string | number)[] | null; signal: string };
type Preview = { evidence: { cells: Cell[]; latest_hour_date: string | null; mature_through: string; fresh: boolean; unaligned_observations: number; target_cpa: string | null };
  calendar: { date: string; hours: { time: string; multiplier: number; reason: string }[] }[];
  recommendations: { weekday: number; hour: number; multiplier: number }[];
  simulation: { affected_hours: number; observed_hours: number; observed_affected_spend_paise: string | null; spend_weighted_multiplier_bps: number | null };
  conflict: string | null };
type Detail = Preview & { policy: Policy; revision: number; history: { id: number; status: string; slot: string; expires: string; multiplier: number; reason: string }[] };
type Scope = { mode: string; background_enabled: boolean; campaigns: { id: number; label: string }[] };

async function write(path: string, body?: unknown, method = "POST") {
  const response = await fetch("/local-api/" + base + "/" + path, {
    method, headers: { "Content-Type": "application/json", "X-SellerPilot-Dayparting": "1" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const detail = (await response.json().catch(() => null))?.detail;
    throw new Error(typeof detail === "string" ? detail : detail?.[0]?.msg ?? "Dayparting request failed.");
  }
  return response.json();
}

function measure(key: Metric, value?: string | number | null) {
  if (value == null) return "—";
  return key.endsWith("_pct") ? value + "%" : key === "roas" ? value + "×" :
    ["spend", "cpc", "ad_sales"].includes(key) ? "₹" + value : String(value);
}

function Heatmap({ preview }: { preview: Preview }) {
  const [metric, setMetric] = useState<Metric>("cvr_pct");
  const [selection, setSelection] = useState<number>();
  const cells = useMemo(() => new Map(preview.evidence.cells.map((item) => [item.weekday * 24 + item.hour, item])), [preview]);
  const values = preview.evidence.cells.flatMap((item) => item.metrics[metric] == null ? [] : [Number(item.metrics[metric])]);
  const max = Math.max(1, ...values);
  const selected = selection === undefined ? undefined : cells.get(selection);
  return <section className="panel state-panel">
    <h2>Hourly performance heatmap</h2>
    <p>Last reported day {preview.evidence.latest_hour_date ?? "unavailable"} · mature conversions through {preview.evidence.mature_through}</p>
    {!preview.evidence.fresh && <p>Recent hourly coverage is missing. Recommendations are withheld.</p>}
    {!!preview.evidence.unaligned_observations && <p>{preview.evidence.unaligned_observations} source hours cross the selected timezone&apos;s hour boundaries and were excluded.</p>}
    {!cells.size ? <p>No actual hourly observations in this scope. Import a campaign hourly report with IST dates and hours or create a manual schedule. <Link href="/imports">Open Import Centre</Link></p> : <>
      <label className="profit-field">Heatmap metric<select value={metric} onChange={(event) => setMetric(event.target.value as Metric)}>
        {Object.entries(labels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select></label>
      <div className="table-scroll" role="region" tabIndex={0} aria-label="Weekday and hourly performance">
        <table><caption>Observed rows only. Select a cell for evidence. Darker cells represent larger values.</caption>
          <thead><tr><th scope="col">Weekday</th>{hours.map((hour) => <th scope="col" key={hour}>{pad(hour)}</th>)}</tr></thead>
          <tbody>{weekdays.map((day, index) => <tr key={day}><th scope="row">{day}</th>{hours.map((hour) => {
            const cell = cells.get(index * 24 + hour);
            const value = cell?.metrics[metric];
            return <td key={hour} style={value == null ? undefined : { backgroundColor: "rgba(100, 91, 224, " + (.09 + .38 * Number(value) / max) + ")" }}>
              {cell ? <button type="button" className="button button-outline" aria-label={day + " " + pad(hour) + ":00 " + labels[metric] + " " + measure(metric, value)}
                onClick={() => setSelection(index * 24 + hour)}>{measure(metric, value)}</button> : "—"}
            </td>;
          })}</tr>)}</tbody>
        </table>
      </div>
      {selected && <dl className="details-list">
        <div><dt>Selected hour</dt><dd>{weekdays[selected.weekday]} {pad(selected.hour)}:00 · {selected.signal}</dd></div>
        <div><dt>Supporting data</dt><dd>{selected.sources.join(", ")} · {selected.mature_dates} mature dates · {selected.mature_clicks ?? "—"} clicks</dd></div>
        <div><dt>90% CVR interval</dt><dd>{selected.cvr_interval ? selected.cvr_interval.slice(1).map((value) => (value * 100).toFixed(2) + "%").join(" to ") : "Unavailable"}</dd></div>
        <div><dt>Conditional profit surplus per click</dt><dd>{selected.surplus_per_click ? selected.surplus_per_click.slice(1).map((item) => "₹" + item).join(" to ") : "Unavailable"}</dd></div>
        <div><dt>Source report jobs</dt><dd>{selected.import_jobs.join(", ") || "Unavailable"}</dd></div>
      </dl>}
    </>}
  </section>;
}

function Calendar({ data }: { data: Preview }) {
  return <section className="panel state-panel"><h2>Upcoming scheduling calendar</h2>
    <p>Seven local dates. Times carry the selected timezone offset. 100% is the baseline.</p>
    {data.calendar.map((day) => <details className="profit-cost-evidence" key={day.date}>
      <summary>{day.date} · {day.hours.filter((hour) => hour.multiplier !== 10000).length} adjusted hours</summary>
      <ul>{day.hours.map((hour) => <li key={hour.time}>{hour.time.slice(11)} · {multiplier(hour.multiplier)} · {hour.reason}</li>)}</ul>
    </details>)}
  </section>;
}

export function Dayparting() {
  const [scope, setScope] = useState<Scope>();
  const [id, setId] = useState("");
  const [data, setData] = useState<Detail>();
  const [policy, setPolicy] = useState<Policy>();
  const [result, setResult] = useState<Preview>();
  const [approved, setApproved] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [reload, setReload] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    localGet<Scope>(base, controller.signal).then(setScope).catch((failure: Error) => {
      if (!controller.signal.aborted) setError(failure.message);
    });
    return () => controller.abort();
  }, []);
  useEffect(() => {
    if (!id) return;
    const controller = new AbortController();
    localGet<Detail>(base + "/" + id, controller.signal).then((value) => {
      if (!controller.signal.aborted) {
        setData(value); setPolicy(value.policy); setResult(value); setApproved(false);
      }
    }).catch((failure: Error) => { if (!controller.signal.aborted) setError(failure.message); });
    return () => controller.abort();
  }, [id, reload]);
  async function act(action: () => Promise<void>, message: string) {
    setError(""); setStatus(""); setBusy(true);
    try { await action(); setStatus(message); }
    catch (failure) { setError((failure as Error).message); }
    finally { setBusy(false); }
  }
  function change(next: Policy) {
    setPolicy(next); setApproved(false);
  }
  return <div className="profit-stack">
    <section className="panel state-panel">
      {scope && <span className="data-chip">{scope.mode === "demo" ? "Demo mode · simulation" : "Manual mode · pending review"}</span>}
      <h2>Advertising schedule controls</h2>
      <p>Hourly optimization needs actual hourly observations. Daily totals cannot populate the heatmap.</p>
      <p>{scope ? scope.background_enabled ? "Background scheduler enabled · checks every 30 seconds" : "Background scheduler disabled · use Run scheduler now to reconcile saved schedules" : "Loading campaigns…"}</p>
      <div className="dialog-actions">
        <label className="profit-field">Schedule campaign<select value={id} onChange={(event) => {
          setId(event.target.value); setData(undefined); setPolicy(undefined); setResult(undefined); setError(""); setStatus("");
        }}><option value="">Select a Sponsored Products campaign</option>
          {scope?.campaigns.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
        </select></label>
        <Button variant="outline" disabled={!data || busy} onClick={() => void act(async () => {
          await write("tick/now"); setReload((n) => n + 1);
        }, "Saved schedules reconciled.")}><Play size={15} />Run scheduler now</Button>
        <Link href="/autopilot" className="button button-outline"><ShieldCheck size={15} /> Emergency-stop controls</Link>
      </div>
      {error && <p role="alert" className="risk-text">{error}</p>}{status && <p role="status">{status}</p>}
      {result?.conflict && <p role="status">{result.conflict}</p>}
      {scope?.campaigns.length === 0 && <p>Import a Sponsored Products campaign or hourly report to start.</p>}
    </section>
    {data && policy && <form className="panel state-panel profit-form" onSubmit={(event) => {
      event.preventDefault();
      void act(async () => { await write(id, { revision: data.revision, approved, policy }, "PUT"); setReload((n) => n + 1); }, "Schedule saved.");
    }}>
      <h2><CalendarClock size={18} /> Campaign policy</h2>
      <div className="profit-fields">
        <label className="profit-field">Schedule timezone<input required value={policy.timezone} maxLength={60}
          onChange={(event) => change({ ...policy, timezone: event.target.value })} /></label>
        <label className="profit-field">Schedule type<select value={policy.kind} onChange={(event) => change({ ...policy,
          kind: event.target.value as Policy["kind"], windows: event.target.value === "recommended" ? [] : policy.windows })}>
          <option value="manual">Manual weekly windows</option><option value="recommended">Recommended from hourly evidence</option>
        </select></label>
        {([["lookback", "Lookback days", 28, 90], ["min_clicks", "Minimum mature clicks", 30, 5000], ["min_dates", "Minimum mature dates per hour", 3, 12],
          ["high", "High-performance multiplier (bps)", 10000, 12000], ["low", "Low-performance multiplier (bps)", 8000, 10000]] as const)
          .map(([key, label, min, max]) => <label className="profit-field" key={key}>{label}<input type="number" required min={min} max={max}
            value={policy[key]} onChange={(event) => change({ ...policy, [key]: Number(event.target.value) })} /></label>)}
      </div>
      <p className="muted">Multipliers use basis points. 10,000 = 100%. Weekly windows end before the listed end hour. Split overnight windows.</p>
      {policy.kind === "manual" && <>
        <h3>Weekly windows</h3>
        {policy.windows.map((window, index) => <fieldset key={index} className="profit-fields"><legend>Window {index + 1}</legend>
          <label className="profit-field">Weekday<select value={window.weekday} onChange={(event) => change({ ...policy,
            windows: policy.windows.map((item, i) => i === index ? { ...item, weekday: Number(event.target.value) } : item) })}>
            {weekdays.map((day, i) => <option value={i} key={day}>{day}</option>)}
          </select></label>
          {([["start", "Start hour", 0, 23], ["end", "End hour", 1, 24], ["multiplier", "Bid multiplier (bps)", 8000, 12000]] as const)
            .map(([field, label, min, max]) => <label className="profit-field" key={field}>{label}<input required type="number" min={min} max={max}
              value={window[field]} onChange={(event) => change({ ...policy, windows: policy.windows.map((item, i) =>
                i === index ? { ...item, [field]: Number(event.target.value) } : item) })} /></label>)}
          <Button type="button" variant="outline" onClick={() => change({ ...policy, windows: policy.windows.filter((_, i) => i !== index) })}>Remove window</Button>
        </fieldset>)}
        <Button type="button" variant="outline" disabled={policy.windows.length >= 168}
          onClick={() => change({ ...policy, windows: [...policy.windows, { weekday: 0, start: 9, end: 12, multiplier: 11000 }] })}>Add weekly window</Button>
      </>}
      <h3>Holiday and promotion overrides</h3>
      <p className="muted">An event replaces the weekly or recommended multiplier for every hour of its inclusive date range.</p>
      {policy.events.map((item, index) => {
        const replace = (next: Event) => change({ ...policy, events: policy.events.map((value, i) => i === index ? next : value) });
        return <fieldset key={index} className="profit-fields"><legend>Event {index + 1}</legend>
          <label className="profit-field">Event name<input required maxLength={70} value={item.name} onChange={(event) => replace({ ...item, name: event.target.value })} /></label>
          <label className="profit-field">Event type<select value={item.kind} onChange={(event) => replace({ ...item, kind: event.target.value as Event["kind"] })}>
            <option value="holiday">Holiday</option><option value="promotion">Promotion</option>
          </select></label>
          <label className="profit-field">First date<input type="date" required value={item.start} onChange={(event) => replace({ ...item, start: event.target.value })} /></label>
          <label className="profit-field">Last date<input type="date" required value={item.end} onChange={(event) => replace({ ...item, end: event.target.value })} /></label>
          <label className="profit-field">Event multiplier (bps)<input type="number" min={8000} max={12000} required value={item.multiplier}
            onChange={(event) => replace({ ...item, multiplier: Number(event.target.value) })} /></label>
          <Button type="button" variant="outline" onClick={() => change({ ...policy, events: policy.events.filter((_, i) => i !== index) })}>Remove event</Button>
        </fieldset>;
      })}
      <Button type="button" variant="outline" disabled={policy.events.length >= 50} onClick={() => change({ ...policy,
        events: [...policy.events, { name: "", kind: "promotion", start: "", end: "", multiplier: 10000 }] })}>Add event override</Button>
      <label className="profit-check"><input type="checkbox" checked={policy.enabled} onChange={(event) => change({ ...policy, enabled: event.target.checked })} />Enable saved schedule</label>
      {policy.enabled && <label className="profit-check"><input type="checkbox" checked={approved} onChange={(event) => setApproved(event.target.checked)} />
        I approve these local scheduling rules</label>}
      <div className="dialog-actions">
        <Button type="button" variant="outline" disabled={busy} onClick={() => void act(async () => {
          setResult(await write(id + "/preview", policy) as Preview);
        }, "Preview refreshed. Saved rules are unchanged.")}>Preview and simulate</Button>
        <Button type="submit" disabled={busy || (policy.enabled && !approved)}>Save schedule</Button>
      </div>
    </form>}
    {result && <>
      <Heatmap key={id} preview={result} />
      <section className="panel state-panel"><h2>Recommendations and simulation</h2>
        <p>{result.recommendations.length} qualifying weekday-hour cells. High and low require a profitability interval on one side of the target. This replay compares exposure against observed hours and assumes no change in sales or spend.</p>
        {result.recommendations.length > 0 && <details><summary>View recommended hours</summary><ul>{result.recommendations.map((r) =>
          <li key={r.weekday + ":" + r.hour}>{weekdays[r.weekday]} {pad(r.hour)}:00 · {multiplier(r.multiplier)}</li>)}</ul></details>}
        <dl className="details-list">
          <div><dt>Affected observed hours</dt><dd>{result.simulation.affected_hours} of {result.simulation.observed_hours}</dd></div>
          <div><dt>Historical affected spend</dt><dd>{result.simulation.observed_affected_spend_paise === null ? "Unavailable" :
            "₹" + (Number(result.simulation.observed_affected_spend_paise) / 100).toFixed(2)}</dd></div>
          <div><dt>Spend-weighted multiplier</dt><dd>{result.simulation.spend_weighted_multiplier_bps === null ? "Unavailable" : multiplier(result.simulation.spend_weighted_multiplier_bps)}</dd></div>
        </dl>
      </section>
      <Calendar data={result} />
    </>}
    {data && <section className="panel state-panel"><h2>Job execution history</h2>
      <p>Demo actions are simulated. Manual actions remain local pending records and expire at the end of the hour.</p>
      {data.history.length ? <div className="table-scroll" role="region" tabIndex={0} aria-label="Schedule job history"><table>
        <caption>Most recent campaign schedule jobs</caption><thead><tr>{["Scheduled time (UTC)", "Status", "Multiplier", "Explanation"].map((label) =>
          <th scope="col" key={label}>{label}</th>)}</tr></thead><tbody>{data.history.map((row) => <tr key={row.id}>
          <th scope="row">{new Date(row.slot).toISOString().slice(0, 16).replace("T", " ")}</th>
          <td>{row.status}</td><td>{multiplier(row.multiplier)}</td><td>{row.reason}</td>
        </tr>)}</tbody></table></div> : <p>No jobs have been recorded for this campaign.</p>}
    </section>}
  </div>;
}
