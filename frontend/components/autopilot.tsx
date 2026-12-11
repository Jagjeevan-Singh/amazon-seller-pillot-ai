"use client";

import { useEffect, useState, type FormEvent } from "react";
import { ArrowDown, ArrowUp, FlaskConical, ShieldAlert, SlidersHorizontal } from "lucide-react";
import Link from "next/link";
import { autopilotWrite as change, localGet } from "@/lib/api";
import { money } from "@/lib/format";
import { Button } from "./ui/button";
import { useShell } from "./shell";
import { readHandoffs, type Handoff } from "./keyword-intelligence";

const modes = ["off", "analysis_only", "recommendation_only", "approval_required", "restricted_automatic"];
const strategies = ["profit_maximization", "acos_reduction", "profitable_sales_growth", "product_launch",
  "brand_awareness", "brand_defense", "inventory_clearance", "custom"];
const fields = [
  ["lookback_days", "Lookback days", 7, 90], ["min_clicks", "Minimum mature clicks", 10, 10000],
  ["target_acos_pct", "Target ACoS (%)", 1, 100], ["increase_pct", "Maximum increase (%)", 1, 50],
  ["decrease_pct", "Maximum reduction (%)", 1, 50], ["min_bid", "Minimum bid (paise)", 1, 100000000000],
  ["max_bid", "Maximum bid (paise)", 1, 100000000000], ["cooldown_days", "Cooldown days", 1, 60],
  ["conversion_prior_pct", "Prior conversion rate (%)", 0.1, 99.9],
  ["exploration_daily_paise", "Exploration limit (paise/day)", 0, 100000000],
] as const;

type Rule = { strategy: string; custom_goal: string } & Record<(typeof fields)[number][0], number>;
type Config = {
  mode: string; account: Rule; limit_paise: number | null; spending_verified_on: string | null;
  eligible_campaigns: number[]; overrides: Record<string, Rule>;
};
type Observation = { bids: { day: string; bid: number }[]; multiplier_bps: number; sku_id: number | null; brand: boolean; excess_stock: boolean };
type Plan = {
  id?: number; decision?: string | null; target: string; label: string; action: string; reason: string; strategy: string;
  current_paise: number | null; proposed_paise: number | null; confidence: string; approval_required: boolean;
  period: { start: string; end: string; delay_days: number }; evidence: Record<string, unknown>;
  conversion_posterior: { mean: number; low: number; high: number } | null;
  safety: Record<string, unknown>; effect: Record<string, unknown> | null;
};
type Snapshot = {
  state: { configuration: Config; observations: Record<string, Observation>; paused: boolean; emergency_stop: boolean };
  mode: string; today: string; campaigns: { id: number; label: string }[]; products: { id: number; sku: string }[];
  targets: { id: string; label: string; campaign: number; sku: number | null }[]; spent_paise: number | null; history: Plan[];
};
type Replay = { target: string; folds: number; clicks: number; brier_score: number | null; basis: string };

function title(value: string) {
  return value.replaceAll("_", " ");
}

function bid(value: number | null) {
  return value === null ? "—" : money(value / 100);
}

export function Autopilot() {
  const { data, error: connectionError } = useShell();
  const mode = data?.current.mode;
  const [snapshot, setSnapshot] = useState<Snapshot>();
  const [config, setConfig] = useState<Config>();
  const [scope, setScope] = useState("account");
  const [target, setTarget] = useState("");
  const [plans, setPlans] = useState<Plan[]>();
  const [replays, setReplays] = useState<Replay[]>();
  const [busy, setBusy] = useState(false);
  const [reload, setReload] = useState(0);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [researchSku, setResearchSku] = useState("");
  const [harvests, setHarvests] = useState<Handoff[]>([]);
  const [researchError, setResearchError] = useState("");

  useEffect(() => {
    setHarvests([]); setResearchError("");
    if (!researchSku) return;
    const controller = new AbortController();
    readHandoffs(researchSku, controller.signal).then((items) => {
      if (!controller.signal.aborted) setHarvests(items);
    }).catch((failure: Error) => {
      if (!controller.signal.aborted) setResearchError(failure.message);
    });
    return () => controller.abort();
  }, [researchSku]);

  useEffect(() => {
    function stopped() {
      setPlans(undefined);
      setReload((value) => value + 1);
    }
    window.addEventListener("sellerpilot-autopilot-stop", stopped);
    return () => window.removeEventListener("sellerpilot-autopilot-stop", stopped);
  }, []);

  useEffect(() => {
    if (mode !== "demo" && mode !== "manual") return;
    const controller = new AbortController();
    localGet<Snapshot>("api/v1/autopilot", controller.signal).then((next) => {
      if (controller.signal.aborted) return;
      setSnapshot(next);
      setConfig(next.state.configuration);
      setTarget((current) => current || next.targets[0]?.id || "");
    }).catch((failure: Error) => { if (!controller.signal.aborted) setError(failure.message); });
    return () => controller.abort();
  }, [mode, reload]);

  async function perform(task: () => Promise<void>, message: string) {
    setBusy(true);
    setError("");
    setStatus("");
    try { await task(); setStatus(message); }
    catch (failure) { setError((failure as Error).message); }
    finally { setBusy(false); }
  }

  if (mode && mode !== "demo" && mode !== "manual") return <section className="panel state-panel"><h2>Local workspace required</h2><p>AutoPilot supports Demo and Manual data.</p></section>;
  if (!snapshot || !config) return <section className="panel state-panel" role={error || connectionError ? "alert" : "status"}>
    {error || connectionError || "Loading AutoPilot…"}</section>;

  const rule = scope === "account" ? config.account : config.overrides[scope] ?? config.account;
  function editRule(next: Rule) {
    if (!config) return;
    setConfig(scope === "account" ? { ...config, account: next } : { ...config, overrides: { ...config.overrides, [scope]: next } });
  }
  const refresh = () => setReload((value) => value + 1);
  const saved = snapshot.state;
  const activeMode = saved.configuration.mode;
  const observed = saved.observations[target];
  const last = observed?.bids.slice().sort((a, b) => b.day.localeCompare(a.day))[0];
  const excluded = saved.emergency_stop || saved.paused || activeMode === "off";

  function saveObservation(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    const day = String(values.get("day"));
    void perform(async () => {
      await change("observation/" + encodeURIComponent(target), "PUT", {
        bids: [...(observed?.bids ?? []).filter((point) => point.day !== day), { day, bid: Number(values.get("bid")) }],
        multiplier_bps: Number(values.get("multiplier")), sku_id: Number(values.get("sku")) || null,
        brand: values.has("brand"), excess_stock: values.has("excess"),
      });
      setPlans(undefined); refresh();
    }, "Bid observation saved.");
  }

  return <div className="profit-stack">
    <section className="panel">
      <div className="panel-heading"><div><h2>AutoPilot control room</h2><p>Local {snapshot.mode} · deterministic, profit-constrained bidding</p></div><ShieldAlert size={19} className="muted" /></div>
      <div className="profit-detail">
        <p className="profit-sources"><span className="data-chip">{title(activeMode)}</span><span className="data-chip">{saved.emergency_stop ? "Emergency stop engaged" : saved.paused ? "Paused" : "Ready"}</span>
          <span>Observed spend today · {bid(snapshot.spent_paise)}</span></p>
        <div className="dialog-actions">
          <Button disabled={busy || excluded} onClick={() => perform(async () => {
            const result = await change<{ plans: Plan[] }>("run"); setPlans(result.plans);
            if (activeMode === "restricted_automatic") refresh();
          }, "Optimization run completed.")}>Run optimization</Button>
          <Button variant="outline" disabled={busy} onClick={() => perform(async () => {
            const controller = new AbortController();
            const result = await localGet<{ results: Replay[] }>("api/v1/autopilot/backtest", controller.signal);
            setReplays(result.results);
          }, "Historical replay completed.")}><FlaskConical size={15} /> Replay evidence</Button>
          {["pause", "resume", "stop", "reset"].map((action) => <Button key={action} variant="outline"
            disabled={busy || (action === "resume" && (!saved.paused || saved.emergency_stop)) || (action === "pause" && saved.paused)
              || (action === "stop" && saved.emergency_stop) || (action === "reset" && !saved.emergency_stop)}
            onClick={() => perform(async () => { await change("control/" + action); setPlans(undefined); refresh(); }, "Local control updated.")}>
            {({ pause: "Pause", resume: "Resume", stop: "Emergency stop", reset: "Reset emergency stop" })[action]}</Button>)}
        </div>
        <p className="muted profit-help">Restricted execution applies only to high-confidence bid reductions in Demo simulation. Live Amazon execution is unavailable.</p>
        {error && <p role="alert" className="risk-text">{error}</p>}{status && <p role="status">{status}</p>}
      </div>
    </section>
    <details className="panel profit-editor"><summary>Approved keyword research handoffs</summary>
      <div className="profit-form">
        <p>These are local harvest approvals. Bid optimization requires an existing imported target and its own maturity and safety checks.</p>
        <label className="profit-field">Research SKU<select value={researchSku} onChange={(event) => setResearchSku(event.target.value)}>
          <option value="">Select a researched SKU</option>
          {snapshot.products.map((product) => <option key={product.id} value={product.id}>{product.sku}</option>)}
        </select></label>
        {researchError && <p role="alert">{researchError}</p>}
        {harvests.length > 0 && <ul>{harvests.map((item) => <li key={item.term}>{item.term} · {
          item.campaign === null ? "Campaign Launcher draft" : snapshot.campaigns.find((campaign) => campaign.id === item.campaign)?.label || "Assigned campaign"
        }</li>)}</ul>}
        {researchSku && !harvests.length && !researchError && <p>No available approved handoffs for this SKU.</p>}
        <Link href="/keywords">Open Keyword Intelligence</Link>
      </div>
    </details>
    <details className="panel profit-editor">
      <summary><SlidersHorizontal size={16} style={{ display: "inline", marginRight: 7 }} />Settings and strategy</summary>
      <form className="profit-form" onSubmit={(event) => { event.preventDefault(); void perform(async () => {
        await change("settings", "PUT", config); setPlans(undefined); refresh();
      }, "AutoPilot settings saved."); }}>
        <div className="profit-fields">
          <div className="profit-field"><label htmlFor="ap-mode">Automation mode</label><select id="ap-mode" value={config.mode}
            onChange={(event) => setConfig({ ...config, mode: event.target.value })}>
            {modes.map((value) => <option key={value} value={value} disabled={value === "restricted_automatic" && snapshot.mode !== "demo"}>{title(value)}</option>)}</select></div>
          <label className="profit-field">Daily account limit (paise)<input type="number" min={1} max={100000000000} value={config.limit_paise ?? ""}
            onChange={(event) => setConfig({ ...config, limit_paise: Number(event.target.value) || null })} /></label>
          {snapshot.mode === "manual" && <label className="profit-check"><input type="checkbox" checked={config.spending_verified_on === snapshot.today}
            onChange={(event) => setConfig({ ...config, spending_verified_on: event.target.checked ? snapshot.today : null })} />I verified complete imported account spend for today</label>}
          <div className="profit-field"><label htmlFor="ap-scope">Strategy scope</label><select id="ap-scope" value={scope} onChange={(event) => setScope(event.target.value)}>
            <option value="account">Account default</option>
            {snapshot.campaigns.map((item) => <option key={item.id} value={"campaign:" + item.id}>Campaign · {item.label}</option>)}
            {snapshot.products.map((item) => <option key={item.id} value={"product:" + item.id}>Product · {item.sku}</option>)}
            {snapshot.targets.map((item) => <option key={item.id} value={"target:" + item.id}>Target · {item.label}</option>)}
          </select></div>
          <div className="profit-field"><label htmlFor="ap-strategy">Strategy</label><select id="ap-strategy" value={rule.strategy}
            onChange={(event) => editRule({ ...rule, strategy: event.target.value })}>
            {strategies.map((value) => <option key={value} value={value}>{title(value)}</option>)}</select></div>
          {rule.strategy === "custom" && <div className="profit-field"><label htmlFor="ap-goal">Custom objective</label><select id="ap-goal" value={rule.custom_goal}
            onChange={(event) => editRule({ ...rule, custom_goal: event.target.value })}>
            <option value="profit">Profit</option><option value="efficiency">Efficiency</option><option value="reach">Reach</option></select></div>}
          {fields.map(([key, label, min, max]) => <label className="profit-field" key={key}>{label}<input type="number" min={min} max={max}
            step={key === "conversion_prior_pct" || key === "target_acos_pct" ? "any" : 1} required value={rule[key]}
            onChange={(event) => editRule({ ...rule, [key]: Number(event.target.value) })} /></label>)}
        </div>
        {scope !== "account" && config.overrides[scope] && <Button type="button" variant="outline" onClick={() => {
          const overrides = { ...config.overrides }; delete overrides[scope]; setConfig({ ...config, overrides });
        }}>Use inherited strategy</Button>}
        <fieldset><legend>Eligible campaigns</legend>
          {snapshot.campaigns.length === 0 && <p className="muted">Import a campaign or targeting report to add campaigns.</p>}
          {snapshot.campaigns.map((item) => <label className="profit-check" key={item.id}><input type="checkbox"
            checked={config.eligible_campaigns.includes(item.id)} onChange={(event) => setConfig({ ...config,
              eligible_campaigns: event.target.checked ? [...config.eligible_campaigns, item.id] : config.eligible_campaigns.filter((id) => id !== item.id) })} />{item.label}</label>)}
        </fieldset>
        <Button type="submit" disabled={busy}>Save settings</Button>
      </form>
    </details>
    {snapshot.targets.length > 0 && <details className="panel profit-editor"><summary>Bid and target observations</summary>
      <div className="profit-form">
        <div className="profit-field"><label htmlFor="ap-observe-target">Target</label><select id="ap-observe-target" value={target} onChange={(event) => setTarget(event.target.value)}>
          {snapshot.targets.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}</select></div>
        <p className="muted profit-help">Use the effective date of the documented bid. The maximum multiplier must include placement and dynamic bid increases.</p>
        <form key={target + (last?.day ?? "")} onSubmit={saveObservation} className="profit-fields">
          <label className="profit-field">Bid effective date<input type="date" name="day" required max={snapshot.today} defaultValue={last?.day ?? snapshot.today} /></label>
          <label className="profit-field">Documented bid (paise)<input type="number" name="bid" min={1} max={10000000} required defaultValue={last?.bid} /></label>
          <label className="profit-field">Maximum multiplier (10000 = 1×)<input type="number" name="multiplier" min={10000} max={250000} required defaultValue={observed?.multiplier_bps} /></label>
          <div className="profit-field"><label htmlFor="ap-sku">Promoted SKU</label><select id="ap-sku" name="sku" defaultValue={observed?.sku_id ?? ""}>
            <option value="">Use source mapping</option>{snapshot.products.map((item) => <option key={item.id} value={item.id}>{item.sku}</option>)}</select></div>
          <label className="profit-check"><input type="checkbox" name="brand" defaultChecked={observed?.brand} />Branded target</label>
          <label className="profit-check"><input type="checkbox" name="excess" defaultChecked={observed?.excess_stock} />Excess stock confirmed</label>
          <Button type="submit" disabled={busy}>Save bid observation</Button>
        </form>
        {!!observed?.bids.length && <p className="muted">{observed.bids.length} dated bid observations stored.</p>}
      </div>
    </details>}
    <section className="panel">
      <div className="panel-heading"><div><h2>{plans === undefined ? "Recent proposals" : "Optimization results"}</h2><p>Comparisons are conditional estimates. All advisory changes require review.</p></div></div>
      <div className="profit-detail">
        {(plans ?? snapshot.history).length === 0 && <p className="muted">Enable a campaign and run optimization to see evaluated targets.</p>}
        {(plans ?? snapshot.history).map((plan) => <details className="profit-cost-evidence" key={plan.id ?? plan.target}>
          <summary>{plan.action === "increase" ? <ArrowUp size={14} style={{ display: "inline" }} /> : plan.action === "decrease" ? <ArrowDown size={14} style={{ display: "inline" }} /> : null} {plan.label} · {title(plan.action)} · {bid(plan.current_paise)} → {bid(plan.proposed_paise)}</summary>
          <p>{plan.reason}</p><p className="muted">Confidence {plan.confidence} · {title(plan.strategy)} · {plan.period.start} through {plan.period.end} · {plan.period.delay_days}-day maturity delay</p>
          {plan.conversion_posterior && <p>Estimated CVR {(plan.conversion_posterior.mean * 100).toFixed(2)}% · 90% credible interval {(plan.conversion_posterior.low * 100).toFixed(2)}–{(plan.conversion_posterior.high * 100).toFixed(2)}%</p>}
          {[["Supporting metrics", plan.evidence], ["Safety rules", plan.safety], ["Conditional effect", plan.effect]].map(([label, details]) => (
            <details key={String(label)}><summary>{String(label)}</summary>{details ? <dl className="details-list">{Object.entries(details).map(([key, value]) =>
              <div key={key}><dt>{title(key)}</dt><dd>{value == null ? "—" : typeof value === "object" ? JSON.stringify(value) : String(value)}</dd></div>)}</dl> :
              <p className="muted">No effect estimate for this result.</p>}</details>))}
          {plan.decision ? <p role="status">Decision · {title(plan.decision)}</p> : plan.id ? <p>Approval required</p> : null}
          {plan.id && !plan.decision && !excluded && activeMode === "approval_required" && <Button variant="outline" disabled={busy}
            onClick={() => perform(async () => {
              const result = await change<{ decision: string }>("approve/" + plan.id);
              setPlans((current) => current?.map((item) => item.id === plan.id ? { ...item, decision: result.decision } : item)); refresh();
            }, "Proposal reviewed.")}>{snapshot.mode === "demo" && plan.action !== "experiment" ? "Approve Demo simulation" : "Approve for review"}</Button>}
        </details>)}
      </div>
    </section>
    {replays && <section className="panel state-panel"><h2>Historical replay</h2>
      <p>Walk-forward prediction with attribution maturity. Historical observations cannot prove the effects of an alternative bid.</p>
      {replays.length === 0 && <p>No eligible targets to replay.</p>}
      <dl className="details-list">{replays.map((row) => <div key={row.target}><dt>{snapshot.targets.find((item) => item.id === row.target)?.label}</dt>
        <dd>{row.folds} folds · {row.clicks} clicks · Brier {row.brier_score ?? "unavailable"}</dd></div>)}</dl>
    </section>}
  </div>;
}
