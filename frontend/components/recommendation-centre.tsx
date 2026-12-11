"use client";

import Link from "next/link";
import { ArrowUpRight, ListChecks, ShieldAlert } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Button } from "./ui/button";
import { useShell } from "./shell";

type Evidence = Record<string, unknown>;
type Item = {
  key: string; fingerprint: string; revision: number; title: string; problem: string; action: string;
  category: string; source: string; route: string; status: string; applied: boolean; stale: boolean;
  note: string; snoozed_until: string | null; strategy: string; confidence: string; approval_requirement: string;
  current: Evidence | null; proposed: Evidence | null; impact: Evidence; data: Evidence; period: Evidence | null;
  risks: string[]; blockers: string[]; dispatch: string;
  priority: { score: number; factors: Record<string, number>; weights: Record<string, number> };
};
type Event = { id: number; event: string; detail: { actor: string; timestamp: string; key: string | null; before: unknown; after: unknown; result: unknown; compensation?: unknown } };
type Queue = { mode: string; stop: boolean; paused: boolean; categories: string[]; items: Item[];
  history: Event[]; conflicts: { first: string; second: string; reason: string }[] };
type Plan = { token: string; steps: { key: string; title: string; dispatch: string }[]; excluded: { key: string; reason: string }[] };
type Action = "approve" | "reject" | "snooze" | "edit" | "reopen";
const base = "api/v1/recommendation-centre";
const label = (value: string) => value.replaceAll("_", " ").replace(/^\w/, (first) => first.toUpperCase());
const ref = ({ key, revision, fingerprint }: Item) => ({ key, revision, fingerprint });
const date = (value: string) => new Intl.DateTimeFormat("en-IN", {
  dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata",
}).format(new Date(value));

function Values({ value }: { value: unknown }) {
  if (value === null || value === undefined || value === "") return <span>Unavailable</span>;
  if (Array.isArray(value)) return value.length ? <ul>{value.map((entry, index) => <li key={index}><Values value={entry} /></li>)}</ul> : <span>None</span>;
  if (typeof value === "object") {
    const fields = Object.entries(value);
    return fields.length ? <dl className="rc-values">{fields.map(([name, entry]) => <div key={name}>
      <dt>{label(name)}</dt><dd><Values value={entry} /></dd>
    </div>)}</dl> : <span>Unavailable</span>;
  }
  return <span>{typeof value === "boolean" ? (value ? "Yes" : "No") : String(value)}</span>;
}

async function submit<T>(path: string, body: unknown) {
  const response = await fetch("/local-api/" + base + "/" + path, { method: "POST", cache: "no-store",
    headers: { "Content-Type": "application/json", "X-SellerPilot-Recommendations": "1" }, body: JSON.stringify(body) });
  if (!response.ok) {
    const failure = await response.json().catch(() => ({}));
    throw new Error(typeof failure.detail === "string" ? failure.detail : "The request could not be validated.");
  }
  return response.json() as Promise<T>;
}

export function RecommendationCentre() {
  const { open } = useShell();
  const [queue, setQueue] = useState<Queue>();
  const [category, setCategory] = useState("");
  const [status, setStatus] = useState("active");
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [plan, setPlan] = useState<Plan>();
  const [message, setMessage] = useState("");
  const [failure, setFailure] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState<string>();
  const [note, setNote] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const response = await fetch("/local-api/" + base, { cache: "no-store", signal: AbortSignal.timeout(20000) });
      if (!response.ok) {
        const error = await response.json().catch(() => ({}));
        throw new Error(typeof error.detail === "string" ? error.detail : "Check that the local API and database are running.");
      }
      setQueue(await response.json() as Queue);
    }
    catch (error) { setFailure((error as Error).message); }
    finally { setLoading(false); }
  }, []);

  useEffect(() => {
    const refresh = () => { setPlan(undefined); void load(); };
    refresh();
    window.addEventListener("sellerpilot-autopilot-stop", refresh);
    return () => window.removeEventListener("sellerpilot-autopilot-stop", refresh);
  }, [load]);

  async function run<T>(operation: () => Promise<T>, complete: (value: T) => void, refresh = true) {
    setBusy(true); setFailure(""); setMessage("");
    try { complete(await operation()); if (refresh) await load(); }
    catch (error) { setFailure((error as Error).message); }
    finally { setBusy(false); }
  }

  const items = queue?.items ?? [];
  const stop = Boolean(queue?.stop || queue?.paused);
  const active = (item: Item) => !item.applied && ["proposed", "approved", "failed"].includes(item.status);
  const visible = items.filter((item) => (!category || item.category === category) &&
    (!status || (status === "active" ? active(item) : item.status === status)) &&
    (item.title + " " + item.problem + " " + item.source).toLowerCase().includes(search.toLowerCase().trim()));
  const selection = items.filter((item) => selected.includes(item.key) && !item.applied);
  const approvable = selection.filter((item) => ["proposed", "failed"].includes(item.status) && !item.blockers.length);
  const approved = selection.filter((item) => item.status === "approved");
  const names = new Map(items.map((item) => [item.key, item.title]));
  const undoable = new Set((queue?.history ?? []).filter((event) => event.detail.compensation).map((event) => event.detail.key));

  function change(action: Action, list: Item[], annotation?: string) {
    return run(() => submit("review", { action, items: list.map(ref), note: annotation }), () => {
      setPlan(undefined); setEditing(undefined); setMessage(label(action) + " recorded for " + list.length + " item(s).");
    });
  }

  return <div className="rc-workbench">
    <section className="panel rc-toolbar" aria-labelledby="rc-title">
      <div className="rc-heading">
        <div><span className="rc-kicker"><ListChecks size={15} /> Decision queue</span><h2 id="rc-title">Optimization recommendations</h2>
          <p>Review evidence, resolve overlapping changes, and apply eligible steps with local safeguards.</p></div>
        <Button variant="outline" onClick={() => open("stop")}><ShieldAlert size={16} /> {stop ? "Automation stopped" : "Emergency stop"}</Button>
      </div>
      <div className="rc-stats">
        <div><strong>{queue ? items.filter(active).length : "—"}</strong><span>Open recommendations</span></div>
        <div><strong>{queue ? items.filter((item) => item.status === "approved" && !item.applied).length : "—"}</strong><span>Ready for planning</span></div>
        <div><strong>{queue?.conflicts.length ?? "—"}</strong><span>Detected conflicts</span></div>
        <div><strong>{queue ? label(queue.mode) : "—"}</strong><span>Workspace mode</span></div>
      </div>
    </section>
    {failure && <div className="panel rc-notice" role="alert">{failure} <Button variant="outline" disabled={loading || busy} onClick={() => { setFailure(""); void load(); }}>Refresh queue</Button></div>}
    {message && <p className="panel rc-notice" role="status">{message}</p>}
    {!queue && loading && <section className="panel rc-toolbar" aria-busy="true"><p className="rc-loading">Loading recommendations…</p></section>}
    {queue && <>
      <section className="panel rc-toolbar" aria-label="Recommendation filters">
        <div className="rc-controls">
          <label>Search<input type="search" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Recommendation or module" /></label>
          <label>Category<select aria-label="Category" value={category} onChange={(event) => setCategory(event.target.value)}>
            <option value="">All categories</option>{queue.categories.map((value) => <option key={value}>{value}</option>)}</select></label>
          <label>Status<select aria-label="Status" value={status} onChange={(event) => setStatus(event.target.value)}>
            <option value="active">Open queue</option><option value="">All statuses</option>
            {["proposed", "approved", "reviewed", "rejected", "snoozed", "simulated", "exported", "submitted", "confirmed", "failed", "reverted"]
              .map((value) => <option key={value} value={value}>{label(value)}</option>)}</select></label>
        </div>
        <div className="rc-actions"><span>{visible.length} shown · {selection.length} selected</span>
          <Button variant="outline" disabled={!selection.length || busy} onClick={() => { setSelected([]); setPlan(undefined); }}>Clear selection</Button>
          <Button variant="outline" disabled={busy || stop || !approvable.length} onClick={() => void change("approve", approvable)}>Approve selected ({approvable.length})</Button>
          <Button disabled={busy || stop || !approved.length} onClick={() => void run(
            () => submit<Plan>("plan", { keys: approved.map((item) => item.key) }), setPlan, false)}>Preview execution plan ({approved.length})</Button>
        </div>
        {stop && <p className="rc-hint">Automation is paused. Approval, execution and compensation are paused until the global controls are cleared.</p>}
      </section>
      {queue.conflicts.length > 0 && <details className="panel rc-toolbar">
        <summary>Detected conflicts ({queue.conflicts.length})</summary>
        <ul>{queue.conflicts.map(({ first, second, reason }) => <li key={first + second}><strong>{names.get(first)} · {names.get(second)}</strong><p>{reason}</p></li>)}</ul>
      </details>}
      {plan && <section className="panel rc-toolbar" aria-label="Execution plan">
        <h2>Execution plan</h2><p>Local actions run against current evidence. Financial operations are checked again at execution.</p>
        {plan.steps.length > 0 ? <ol>{plan.steps.map((step) => <li key={step.key}>{step.title} · {step.dispatch === "review" ? "Record review" : queue.mode === "demo" && ["autopilot", "campaign"].includes(step.dispatch) ? "Eligible for local simulation" : "Stage in source module"}</li>)}</ol>
          : <p>No eligible steps.</p>}
        {plan.excluded.length > 0 && <ul>{plan.excluded.map(({ key, reason }) => <li key={key}><strong>{names.get(key) || key}</strong> · {reason}</li>)}</ul>}
        <Button disabled={!plan.steps.length || stop || busy} onClick={() => void run(
          () => submit<{ results: { key: string; result: string; reason?: string }[] }>("execute", { keys: approved.map((item) => item.key), token: plan.token }),
          ({ results }) => { setPlan(undefined); setMessage(results.map((entry) => (names.get(entry.key) || entry.key) + " · " + label(entry.result) + (entry.reason ? ". " + entry.reason : "")).join(" | ")); },
        )}>Apply plan locally</Button>
      </section>}
      {visible.length === 0 && <div className="panel rc-toolbar"><h3>No matching recommendations</h3><p>Clear the filters or generate evidence-backed proposals in a source module.</p></div>}
      <div className="rc-list">
        {visible.map((item) => <article className="panel rc-card" key={item.key}>
          <div className="rc-card-head"><div><div className="rc-tags"><span>{item.category}</span>
            <span data-state={item.status}>{label(item.status)}</span>{item.stale && <span>Refresh evidence</span>}</div>
            <h3>{item.title}</h3></div><div className="rc-score"><strong>{item.priority.score}</strong><span>Priority</span></div></div>
          <p>{item.problem}</p><p className="rc-proposed">{item.action}</p>
          <details className="rc-evidence"><summary>Evidence and decision details</summary>
            <div className="rc-detail-grid">
              <div><h4>Current</h4><Values value={item.current} /></div><div><h4>Proposed</h4><Values value={item.proposed} /></div>
              <div><h4>Potential impact range</h4><Values value={item.impact} /></div><div><h4>Data period</h4><Values value={item.period} /></div>
              <div><h4>Confidence and strategy</h4><p>{item.confidence} · {item.strategy}</p><p>{item.approval_requirement}</p></div>
              <div><h4>Risks and assumptions</h4><Values value={item.risks} /></div>
              <div><h4>Supporting data</h4><Values value={item.data} /></div>
              <div><h4>Priority factors</h4><dl className="rc-values">{Object.entries(item.priority.factors).map(([factor, grade]) =>
                <div key={factor}><dt>{label(factor)}</dt><dd>{grade}/4 · weight {item.priority.weights[factor]}</dd></div>)}</dl>
                <p>Ordinal grades are weighted for sorting. The score does not estimate financial results.</p></div>
            </div>
          </details>
          {item.blockers.length > 0 && <ul className="rc-blockers">{item.blockers.map((reason) => <li key={reason}>{reason}</li>)}</ul>}
          {item.snoozed_until && <p>Snoozed until {date(item.snoozed_until)} IST</p>}{item.note && <p>Review note · {item.note}</p>}
          {editing === item.key && <form className="rc-editor" onSubmit={(event) => { event.preventDefault(); void change("edit", [item], note); }}>
            <label>Review note<textarea value={note} onChange={(event) => setNote(event.target.value)} maxLength={1500} /></label>
            <p>Changes to financial values must be made and revalidated in the source module. Editing a note reopens an approved item.</p>
            <Button type="submit" disabled={busy}>Save edit</Button> <Button type="button" variant="outline" onClick={() => setEditing(undefined)}>Cancel</Button>
          </form>}
          <div className="rc-actions">
            <Link href={item.route}>Open source <ArrowUpRight size={14} /></Link>
            {!item.applied && <>
              <label className="rc-checkbox"><input type="checkbox" checked={selected.includes(item.key)} disabled={busy || (!selected.includes(item.key) && selected.length >= 40)}
                onChange={(event) => { setSelected(event.target.checked ? [...selected, item.key] : selected.filter((key) => key !== item.key)); setPlan(undefined); }} />Select {item.title}</label>
              {active(item) ? <>
                {item.status !== "approved" && <Button disabled={busy || stop || item.blockers.length > 0} onClick={() => void change("approve", [item])}>Approve</Button>}
                <Button variant="outline" disabled={busy} onClick={() => void change("reject", [item])}>Reject</Button>
                <Button variant="outline" disabled={busy} onClick={() => void change("snooze", [item])}>Snooze 24h</Button>
              </> : <Button variant="outline" disabled={busy} onClick={() => void change("reopen", [item])}>Reopen</Button>}
              <Button variant="outline" disabled={busy} onClick={() => { setEditing(item.key); setNote(item.note); }}>Edit review</Button>
            </>}
            {item.status === "simulated" && undoable.has(item.key) && <Button variant="outline" disabled={busy || stop}
              onClick={() => void run(() => submit("revert", ref(item)), () => setMessage("Local bid compensation recorded."))}>Revert simulated bid</Button>}
          </div>
        </article>)}
      </div>
      <section className="panel rc-toolbar" aria-label="Recommendation history"><h2>Recommendation history</h2>
        <p>Search previous module outcomes via the status filter. The latest 100 centre events appear here.</p>
        {queue.history.length === 0 && <p>No decisions have been recorded.</p>}
        {queue.history.map((event) => <details key={event.id} className="rc-event">
          <summary>{label(event.event.replace("recommendation_", ""))} · {names.get(event.detail.key || "") || event.detail.key || "Execution plan"} · {date(event.detail.timestamp)} IST</summary>
          <p>Actor · {event.detail.actor}</p><div className="rc-detail-grid"><div><h4>Before</h4><Values value={event.detail.before} /></div>
            <div><h4>After</h4><Values value={event.detail.after} /></div><div><h4>Result</h4><Values value={event.detail.result} /></div></div>
        </details>)}
      </section>
    </>}
  </div>;
}
