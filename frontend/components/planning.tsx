"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Download, ShieldCheck, SlidersHorizontal } from "lucide-react";
import { localGet } from "@/lib/api";
import { money } from "@/lib/format";
import { Button } from "./ui/button";

type Kind = "budget" | "negation";
type Rule = { current: number; minimum: number; maximum: number; commitment: number; priority: number; goal: string; updated_on: string; locked: boolean };
type Budget = { daily_limit: number; monthly_target: number; launch_reserve: number; awareness_reserve: number;
  max_change_pct: number; outside_daily_commitment: number; outside_month_spend: number; pacing_confirmed_on: string | null; campaigns: Record<number, Rule> };
type Destination = { ad_group: number; bid_paise: number; manual_confirmed: boolean };
type Negation = { protected: string[]; relevant: string[]; irrelevant_phrases: string[]; min_clicks: number; min_spend_paise: number;
  destinations: Record<number, Destination>; product_terms: Record<number, string> };
type History = { id: number; module: string; status: string; created_at: string; proposal: { term?: string; label?: string; action?: string; match_type?: string; reason?: string; keyword?: string; before_paise?: number; after_paise?: number } };
type Scope = { mode: string; today: string; blocked: boolean; settings: Budget | Negation; terms: number;
  campaigns: { id: number; label: string; ad_type: string; latest_budget_paise: number | null }[];
  groups: Record<string, { campaign: number; group_key: string; sku: number | null }>;
  products: Record<string, { sku: string; title: string | null }>; history: History[] };
type Metrics = Record<string, unknown>;
type Allocation = { campaign: number; label: string; current: number; proposed: number; goal: string;
  metrics: Metrics; reasons: string[]; conditional_effect: { spend_delta_range_paise: number[]; target_surplus_delta_range_paise: number[];
    attributed_order_delta_range?: number[] } | null };
type Candidate = { term: string; group: number; action: string; keyword: string; reason: string; match_type: string | null; metrics: Metrics };
type Preview = { error?: string; missing?: string[]; allocations?: Allocation[]; items?: Candidate[];
  candidate_count?: number; before_paise?: number; after_paise?: number; effective_daily_paise?: number;
  monthly_reported_paise?: number; conditional_monthly_paise?: number; projection_basis?: string };

const base = "api/v1/planning";
const blankRule = (today: string, current: number, type: string): Rule => ({
  current, minimum: Math.max(1, Math.floor(current / 2)), maximum: Math.max(1, current * 2), commitment: 0,
  priority: 1, goal: type === "SB" ? "awareness" : "profit", updated_on: today, locked: false,
});
const modeText = (value: string) => value.replaceAll("_", " ");
const inr = (value?: number) => value === undefined ? "—" : money(value / 100);

async function write(path: string, payload?: unknown, method = "POST") {
  const form = payload instanceof FormData;
  const response = await fetch("/local-api/" + base + "/" + path, {
    method, headers: { "X-SellerPilot-Planning": "1", ...(form ? {} : { "Content-Type": "application/json" }) },
    body: payload === undefined ? undefined : form ? payload : JSON.stringify(payload),
  });
  if (!response.ok) {
    const value = (await response.json().catch(() => null))?.detail;
    throw new Error(typeof value === "string" ? value : value?.[0]?.msg ?? "Planning request failed.");
  }
  return response;
}

function Evidence({ metrics }: { metrics: Metrics }) {
  return <details><summary>Supporting evidence</summary><dl className="details-list">
    {Object.entries(metrics).map(([name, value]) => <div key={name}><dt>{modeText(name)}</dt>
      <dd>{value == null ? "Unavailable" : typeof value === "object" ? JSON.stringify(value) : String(value)}</dd></div>)}
  </dl></details>;
}

function BudgetResults({ plan }: { plan: Preview }) {
  if (plan.error) return <div className="panel state-panel" role="status"><h2>Allocation unavailable</h2>
    <p>{plan.error}</p>{plan.missing?.length ? <p>{plan.missing.join(", ")}</p> : null}</div>;
  return <section className="panel state-panel">
    <h2>Before and after</h2>
    <dl className="details-list">
      <div><dt>Current daily allocation</dt><dd>{inr(plan.before_paise)}</dd></div>
      <div><dt>Proposed daily allocation</dt><dd>{inr(plan.after_paise)}</dd></div>
      <div><dt>Effective daily planning cap</dt><dd>{inr(plan.effective_daily_paise)}</dd></div>
      <div><dt>Reported month-to-date spend through yesterday</dt><dd>{inr(plan.monthly_reported_paise)}</dd></div>
      <div><dt>Month-end budget scenario</dt><dd>{inr(plan.conditional_monthly_paise)}</dd></div>
    </dl>
    <p>{plan.projection_basis}</p>
    {plan.allocations?.map((row) => <details key={row.campaign} className="profit-cost-evidence">
      <summary>{row.label} · {inr(row.current)} → {inr(row.proposed)} · {row.goal}</summary>
      {row.reasons.map((reason) => <p key={reason}>{reason}</p>)}
      {row.conditional_effect && <p>Daily spend change {row.conditional_effect.spend_delta_range_paise.map(inr).join(" to ")} · daily surplus above the profit target {row.conditional_effect.target_surplus_delta_range_paise.map(inr).join(" to ")}</p>}
      {row.conditional_effect?.attributed_order_delta_range && <p>Daily attributed order change {row.conditional_effect.attributed_order_delta_range.join(" to ")}</p>}
      <Evidence metrics={row.metrics} />
    </details>)}
  </section>;
}

function BudgetSettings({ snapshot, value, save, busy }: { snapshot: Scope; value: Budget; save: (data: Budget) => void; busy: boolean }) {
  const [rules, setRules] = useState(() => Object.fromEntries(
    Object.entries(value.campaigns ?? {}).map(([id, rule]) => [id, {
      ...rule, commitment: rule.commitment ?? 0, priority: rule.priority ?? 1,
    }]),
  ));
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    save({ campaigns: rules, daily_limit: Number(fields.get("daily")), monthly_target: Number(fields.get("monthly")),
      launch_reserve: Number(fields.get("launch")), awareness_reserve: Number(fields.get("awareness")),
      outside_daily_commitment: Number(fields.get("outside")), outside_month_spend: Number(fields.get("outside-spend")),
      max_change_pct: Number(fields.get("movement")),
      pacing_confirmed_on: fields.get("confirmed") ? snapshot.today : null });
  }
  return <form onSubmit={submit} className="profit-form">
    <div className="profit-fields">
      <Numeric name="daily" label="Daily account limit (paise)" min={1} value={value.daily_limit} />
      <Numeric name="monthly" label="Monthly spending target (paise)" min={1} value={value.monthly_target} />
      <Numeric name="launch" label="Minimum launch allocation (paise)" value={value.launch_reserve ?? 0} />
      <Numeric name="awareness" label="Minimum awareness allocation (paise)" value={value.awareness_reserve ?? 0} />
      <Numeric name="outside" label="Outside daily commitments (paise)" value={value.outside_daily_commitment ?? 0} />
      <Numeric name="outside-spend" label="Month-to-date spend outside imported campaigns (paise)" value={value.outside_month_spend ?? 0} />
      <Numeric name="movement" label="Maximum daily campaign adjustment (%)" value={value.max_change_pct ?? 10} min={1} max={30} />
    </div>
    {snapshot.mode === "manual" && <label className="profit-check"><input type="checkbox" name="confirmed"
      defaultChecked={value.pacing_confirmed_on === snapshot.today} />I verified account spend coverage through yesterday, including activity outside these campaigns</label>}
    <p className="muted">Record each campaign budget and its observation date. Keep unsupported or lifetime budgets fixed and record commitments for any activity outside the imported campaign set separately.</p>
    {snapshot.campaigns.map((campaign) => {
      const rule = rules[campaign.id];
      const update = (next: Rule) => setRules((current) => ({ ...current, [campaign.id]: next }));
      return <details className="profit-cost-evidence" key={campaign.id}>
        <summary>{campaign.label} · {rule ? inr(rule.current) : "Budget required"}</summary>
        {!rule ? <Button type="button" variant="outline" onClick={() => update(blankRule(snapshot.today, campaign.latest_budget_paise ?? 0, campaign.ad_type))}>Record observed budget</Button> :
          <div className="profit-fields">
            {([["current", "Current budget"], ["minimum", "Minimum budget"], ["maximum", "Maximum budget"], ["commitment", "Committed amount"], ["priority", "Priority (1–5)"]] as const).map(([key, label]) =>
              <label className="profit-field" key={key}>{label}{key !== "priority" && " (paise)"}<input type="number" required value={rule[key]} min={key === "commitment" ? 0 : 1}
                max={key === "priority" ? 5 : 100000000} onChange={(event) => update({ ...rule, [key]: Number(event.target.value) })} /></label>)}
            <label className="profit-field">Campaign goal<select value={rule.goal} onChange={(event) => update({ ...rule, goal: event.target.value })}>
              <option value="profit">Profit</option><option value="launch">Launch</option><option value="awareness">Awareness</option>
            </select></label>
            <label className="profit-field">Observation date<input type="date" required value={rule.updated_on} max={snapshot.today}
              onChange={(event) => update({ ...rule, updated_on: event.target.value })} /></label>
            <label className="profit-check"><input type="checkbox" checked={rule.locked ?? false} onChange={(event) => update({ ...rule, locked: event.target.checked })} />Keep budget fixed</label>
          </div>}
      </details>;
    })}
    <Button type="submit" disabled={busy}>Save budget settings</Button>
  </form>;
}

function Numeric({ label, name, value, min = 0, max = 100000000000 }: { label: string; name: string; value?: number; min?: number; max?: number }) {
  return <label className="profit-field">{label}<input type="number" name={name} min={min} max={max} defaultValue={value ?? undefined} required /></label>;
}

function NegationSettings({ snapshot, value, save, busy }: { snapshot: Scope; value: Negation; save: (data: Negation) => void; busy: boolean }) {
  const [destinations, setDestinations] = useState(value.destinations);
  const [vocabulary, setVocabulary] = useState(value.product_terms);
  const keys = [["protected", "Protected keywords"], ["relevant", "Relevant phrases"], ["irrelevant_phrases", "Confirmed irrelevant phrases"]] as const;
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const terms = Object.fromEntries(keys.map(([key]) => [key, String(form.get(key)).split("\n").map((line) => line.trim()).filter(Boolean)]));
    save({ ...value, ...terms, product_terms: vocabulary, destinations,
      min_clicks: Number(form.get("clicks")), min_spend_paise: Number(form.get("spend")) });
  }
  return <form onSubmit={submit} className="profit-form">
    <div className="profit-fields">
      {keys.map(([key, label]) => <label className="profit-field" key={key}>{label}<textarea name={key} rows={3} defaultValue={value[key].join("\n")} placeholder="One phrase per line" /></label>)}
      <Numeric name="clicks" label="Minimum mature clicks" min={25} max={5000} value={value.min_clicks} />
      <Numeric name="spend" label="Minimum mature spend (paise)" min={100} max={100000000} value={value.min_spend_paise} />
    </div>
    <p className="muted">Harvesting requires a confirmed manual Sponsored Products ad group promoting the same SKU. Add vocabulary to identify searches relevant to each product.</p>
    {Object.entries(snapshot.products).map(([id, product]) => {
      const sku = Number(id);
      const selector = Object.entries(snapshot.groups).filter(([, group]) => group.sku === sku);
      const destination = destinations[sku];
      const update = (next: Destination) => setDestinations((all) => ({ ...all, [sku]: next }));
      return <details key={id} className="profit-cost-evidence"><summary>{product.title || product.sku} · {product.sku}</summary>
        <div className="profit-fields">
          <label className="profit-field">Product relevance vocabulary<input maxLength={250} value={vocabulary[sku] ?? ""} onChange={(event) => {
            const text = event.target.value;
            setVocabulary((previous) => {
              const next = { ...previous };
              if (text.trim()) next[sku] = text; else delete next[sku];
              return next;
            });
          }} /></label>
          <label className="profit-field">Destination ad group<select value={destination?.ad_group ?? ""} onChange={(event) => {
            if (event.target.value) update({ ad_group: Number(event.target.value), bid_paise: 100, manual_confirmed: false });
            else setDestinations((all) => { const next = { ...all }; delete next[sku]; return next; });
          }}><option value="">No harvest destination</option>
            {selector.map(([groupId, group]) => <option value={groupId} key={groupId}>{snapshot.campaigns.find((item) => item.id === group.campaign)?.label} · {group.group_key}</option>)}
          </select></label>
          {destination && <>
            <label className="profit-field">Harvest bid (paise)<input type="number" min={1} max={100000} required value={destination.bid_paise}
              onChange={(event) => update({ ...destination, bid_paise: Number(event.target.value) })} /></label>
            <label className="profit-check"><input type="checkbox" checked={destination.manual_confirmed}
              onChange={(event) => update({ ...destination, manual_confirmed: event.target.checked })} />I verified manual keyword targeting</label>
          </>}
        </div>
      </details>;
    })}
    <Button type="submit" disabled={busy}>Save negation settings</Button>
  </form>;
}

export function Planning({ kind }: { kind: Kind }) {
  const [snapshot, setSnapshot] = useState<Scope>();
  const [preview, setPreview] = useState<Preview>();
  const [selected, setSelected] = useState<number[]>([]);
  const [template, setTemplate] = useState<File>();
  const [feedback, setFeedback] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    const abort = new AbortController();
    localGet<Scope>(base + "/" + kind, abort.signal).then(setSnapshot).catch((failure: Error) => {
      if (!abort.signal.aborted) setError(failure.message);
    });
    return () => abort.abort();
  }, [kind, refresh]);
  useEffect(() => {
    function stopped() {
      setRefresh((index) => index + 1);
    }
    window.addEventListener("sellerpilot-autopilot-stop", stopped);
    return () => window.removeEventListener("sellerpilot-autopilot-stop", stopped);
  }, []);
  async function perform(action: () => Promise<void>, message: string) {
    setError(""); setFeedback(""); setBusy(true);
    try { await action(); setFeedback(message); }
    catch (failure) { setError((failure as Error).message); }
    finally { setBusy(false); }
  }
  function save(value: Budget | Negation) {
    void perform(async () => {
      await write(kind + "/settings", value, "PUT");
      setPreview(undefined); setSelected([]); setRefresh((index) => index + 1);
    }, "Settings saved.");
  }
  function download(bulk: boolean) {
    void perform(async () => {
      let body: FormData | { ids: number[] } = { ids: selected };
      if (bulk && template) {
        const form = new FormData();
        form.set("template", template);
        form.set("selection", JSON.stringify(body));
        body = form;
      }
      const response = await write("negation/" + (bulk ? "bulk-file" : "review-file"), body);
      const href = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = href; link.download = bulk ? "sellerpilot-sponsored-products.xlsx" : "sellerpilot-negation-review.csv";
      link.click();
      setTimeout(() => URL.revokeObjectURL(href), 1000);
      setRefresh((index) => index + 1);
    }, bulk ? "Workbook generated. Verify rows and Amazon IDs before uploading once." : "Review CSV downloaded.");
  }
  if (!snapshot) return <section className="panel state-panel" role={error ? "alert" : "status"}>
    {error || "Loading planning workspace…"} {error && <Button onClick={() => { setError(""); setRefresh((n) => n + 1); }}>Retry</Button>}
  </section>;
  const budget = kind === "budget";
  return <div className="profit-stack">
    <section className="panel state-panel">
      <span className="data-chip">Local {snapshot.mode}</span>
      <h2>{budget ? "Campaign budget planning" : "Search-term review"}</h2>
      <p>{budget ? "Compare a constrained allocation against current budgets. Amazon can exhaust daily budgets early and use unspent funds on busier days. These are planning limits." :
        "Review supported exclusions, manual keyword harvests and overlapping targeting. Search phrases use mature attributed performance and product vocabulary."}</p>
      {!budget && <p>{snapshot.terms} search-term and ad-group combinations available.</p>}
      <div className="dialog-actions">
        <Button disabled={busy || snapshot.blocked} onClick={() => void perform(async () => {
          const response = await write(kind + "/run");
          const result = await response.json() as { preview: Preview; history: History[] };
          setPreview(result.preview); setSnapshot((current) => current && { ...current, history: result.history });
        }, "Analysis complete.")}>Generate {budget ? "allocation" : "search-term review"}</Button>
        <Link className="button button-outline" href="/autopilot"><ShieldCheck size={15} /> AutoPilot controls</Link>
        <Link className="button button-outline" href="/profit">Product economics</Link>
      </div>
      {snapshot.blocked && <p role="status">AutoPilot is paused or the emergency stop is engaged. Open AutoPilot controls to resume.</p>}
      {feedback && <p role="status">{feedback}</p>}{error && <p role="alert" className="risk-text">{error}</p>}
    </section>
    <details className="panel profit-editor">
      <summary><SlidersHorizontal size={16} style={{ display: "inline", marginRight: 7 }} />{budget ? "Budget settings" : "Search protection and harvesting settings"}</summary>
      {budget ? <BudgetSettings snapshot={snapshot} value={snapshot.settings as Budget} save={save} busy={busy} /> :
        <NegationSettings snapshot={snapshot} value={snapshot.settings as Negation} save={save} busy={busy} />}
    </details>
    {preview && (budget ? <BudgetResults plan={preview} /> : <section className="panel state-panel">
      <h2>Search-term findings</h2>
      <p>{preview.candidate_count} findings. Showing up to 100 candidates.</p>
      {preview.items?.map((item) => <details className="profit-cost-evidence" key={item.group + ":" + item.term + ":" + item.action}>
        <summary>{item.term} · {modeText(item.action)}{item.match_type ? " · " + item.match_type : ""}</summary>
        <p>{item.reason}</p>{item.keyword !== item.term && <p>Candidate phrase · {item.keyword}</p>}
        <Evidence metrics={item.metrics} />
      </details>)}
    </section>)}
    <section className="panel state-panel">
      <h2>Approvals and activity</h2>
      {snapshot.history.length === 0 && <p>Analyses with actionable changes appear here for review.</p>}
      {snapshot.history.map((item) => <details className="profit-cost-evidence" key={item.id}>
        <summary>{budget ? "Campaign allocation #" + item.id : item.proposal.keyword + " · " + item.proposal.match_type} · {modeText(item.status)}</summary>
        {budget ? <BudgetResults plan={item.proposal} /> : <p>{item.proposal.reason}</p>}
        <div className="dialog-actions">
          {item.status === "pending" && <Button disabled={busy || snapshot.blocked} onClick={() => void perform(async () => {
            await write(kind + "/" + item.id + "/approve"); setRefresh((index) => index + 1);
          }, "Approved for local review.")}>Approve proposal</Button>}
          {!item.status.startsWith("withdrawn") && <Button variant="outline" disabled={busy} onClick={() => void perform(async () => {
            await write(kind + "/" + item.id + "/withdraw"); setSelected((ids) => ids.filter((id) => id !== item.id)); setRefresh((index) => index + 1);
          }, budget ? "Allocation withdrawn locally." : "Withdrawn locally. If already uploaded, review the corresponding change in Amazon Ads.")}>Withdraw proposal</Button>}
          {!budget && ["approved", "exported"].includes(item.status) && <label className="profit-check">
            <input type="checkbox" checked={selected.includes(item.id)} onChange={(event) => setSelected((ids) =>
              event.target.checked ? [...ids, item.id] : ids.filter((id) => id !== item.id))} />Include in export</label>}
        </div>
        <p className="muted">{item.created_at.split("T")[0]} · Proposal #{item.id}</p>
      </details>)}
      {!budget && <div className="profit-form">
        <p>Approve and select operations to export. A withdrawn approval cannot undo a workbook you already uploaded.</p>
        <Button variant="outline" disabled={!selected.length || busy || snapshot.blocked} onClick={() => download(false)}><Download size={15} /> Download review CSV</Button>
        {snapshot.mode === "manual" && <>
          <label className="profit-field">Official Sponsored Products XLSX template<input type="file" accept=".xlsx" onChange={(event) => setTemplate(event.target.files?.[0])} /></label>
          <Button disabled={!selected.length || !template || busy || snapshot.blocked} onClick={() => download(true)}>Generate Amazon bulk workbook</Button>
        </>}
      </div>}
    </section>
  </div>;
}

export function PlanningRecommendations({ children }: { children?: ReactNode }) {
  const [items, setItems] = useState<History[]>();
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    localGet<History[]>(base + "/recommendations", controller.signal).then(setItems).catch((failure: Error) => {
      if (!controller.signal.aborted) setError(failure.message);
    });
    return () => controller.abort();
  }, []);
  const labels = { budget: "Budget Optimizer", negation: "Smart Negation", autopilot: "AI AutoPilot" };
  const routes = { budget: "/budget-optimizer", negation: "/negative-keywords", autopilot: "/autopilot" };
  return <div className="profit-stack">
    <section className="panel state-panel"><h2>Optimization recommendations</h2>
      {!items && <p role={error ? "alert" : "status"}>{error || "Loading proposals…"}</p>}
      {items?.length === 0 && <p>Saved bid, budget and search-term proposals appear here.</p>}
      <ul>{items?.map((item) => {
        const module = item.module as keyof typeof routes;
        return <li key={item.id}><Link href={routes[module]}>{labels[module]}</Link> · {item.proposal.term ?? item.proposal.label ?? "Campaign allocation"} · {modeText(item.status)}</li>;
      })}</ul>
    </section>{children}
  </div>;
}
