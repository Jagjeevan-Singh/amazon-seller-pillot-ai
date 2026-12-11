"use client";

import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";
import {
  Activity, ArrowUpRight, BadgeIndianRupee, CircleHelp, CircleSlash, Coffee,
  Database, Layers3, LockKeyhole, MousePointer2, RotateCw, ShieldCheck, Sparkles,
  Target, TrendingUp, TriangleAlert, Wallet,
} from "lucide-react";
import { motion, useReducedMotion } from "motion/react";
import { localGet } from "@/lib/api";
import type { Dashboard } from "@/lib/contracts";
import { count, money, ratioText, shortDate } from "@/lib/format";
import { modules, moduleTitle, type Module } from "@/lib/modules";
import { CampaignTable, Change, Funnel, InventoryPanel, PerformanceChart, ProductRanking } from "./analytics";
import { ImportCentre } from "./imports";
import { ProfitIntelligence } from "./profit";
import { Autopilot } from "./autopilot";
import { CampaignLauncher, CampaignWorkbench } from "./campaign-workspace";
import { KeywordIntelligence } from "./keyword-intelligence";
import { Dayparting } from "./dayparting";
import { ListingBuilder } from "./listing-builder";
import { CompetitorOperations, InventoryOperations, PricingOperations } from "./operations";
import { BusinessAssistant } from "./business-assistant";
import { ReportBuilder, ReportingCentre } from "./reporting";
import { Planning } from "./planning";
import { RecommendationCentre } from "./recommendation-centre";
import { AmcWorkspace } from "./amc-workspace";
import { IntegrationCentre } from "./integration-centre";
import { PageTools, useShell } from "./shell";
import { Button } from "./ui/button";

function SparkBars({ values }: { values: number[] }) {
  const points = values.slice(-18);
  const max = Math.max(1, ...points.map(Math.abs));
  return <span className="spark-bars" aria-hidden="true">
    {points.map((value, index) => <i key={index} style={{ height: Math.max(9, Math.abs(value) / max * 100) + "%" }} />)}
  </span>;
}

function MetricCards({ data, compare }: { data: Dashboard; compare: boolean }) {
  const { business, current, previous, previous_business: earlier } = data;
  const reduced = useReducedMotion();
  const points = (values: (string | null)[]) => values.flatMap((value) => value === null ? [] : [Number(value)]);
  const cards = [
    { label: "Total sales", value: business?.total_sales, previous: earlier?.total_sales, format: money, icon: BadgeIndianRupee,
      details: "Reported account sales across all channels.", route: "/profit", accent: "indigo", bars: points(business?.series.map((day) => day.total_sales) ?? []) },
    { label: "Ad spend", value: current.metrics.spend, previous: previous?.metrics.spend, format: money, icon: Wallet,
      details: "Spend across all campaigns available in the reporting window.", route: "/campaigns", accent: "violet", bars: points(current.series.map((day) => day.metrics.spend)) },
    { label: "ROAS", value: current.metrics.roas ?? undefined, previous: previous?.metrics.roas, format: (value: string) => value + "×", icon: Target,
      details: "Ad-attributed sales divided by ad spend.", route: "/campaigns", accent: "blue", bars: points(current.series.map((day) => day.metrics.roas)) },
    { label: "Contribution profit", value: business?.contribution_profit, previous: earlier?.contribution_profit, format: money, icon: TrendingUp,
      details: "Sales less variable costs and ad spend.", route: "/profit", accent: "emerald", bars: points(business?.series.map((day) => day.contribution_profit) ?? []) },
  ];
  return <motion.section className="kpi-grid" aria-label="Summary metrics"
    initial={reduced ? false : { y: 4 }} animate={{ y: 0 }} transition={{ duration: 0.2 }}>
    {cards.map((item) => <Link href={item.route} title={item.details}
    key={item.label} className={"panel kpi accent-" + item.accent}>
    <div className="kpi-top"><span className="metric-icon"><item.icon size={17} /></span><ArrowUpRight className="kpi-arrow" size={15} /></div>
    <span className="kpi-label">{item.label}</span>
    <div className="kpi-value">{item.value == null ? "—" : item.format(item.value)}</div>
    <div className="kpi-bottom">{compare && item.value != null && <><Change current={item.value} previous={item.previous} invert={item.label === "Ad spend"} />
      {item.previous != null && Number(item.previous) !== 0 && <span>vs prior</span>}</>}</div>
    <SparkBars values={item.bars} />
  </Link>)}</motion.section>;
}

function AdvertisingMetrics({ data }: { data: Dashboard }) {
  const { metrics } = data.current;
  const stats = [
    ["Ad sales", money(metrics.ad_sales), "Revenue attributed to advertising."],
    ["ACoS", ratioText(metrics.acos_pct, "%"), "Ad spend divided by ad-attributed sales."],
    ["TACoS", ratioText(data.business?.tacos_pct ?? null, "%"), "Ad spend divided by reported total sales for the same dates."],
    ["CPC", metrics.cpc == null ? "—" : money(metrics.cpc), "Ad spend divided by ad clicks."],
    ["CTR", ratioText(metrics.ctr_pct, "%"), "Ad clicks divided by ad impressions."],
    ["CVR", ratioText(metrics.cvr_pct, "%"), "Ad-attributed orders divided by ad clicks."],
    ["Orders", data.business ? count(data.business.orders) : count(metrics.orders), data.business ? "All reported account orders in this period." : "Orders attributed to advertising."],
  ];
  return <section className="panel efficiency" aria-label="Efficiency metrics">
    <div className="efficiency-heading"><Activity size={17} /><h2>Efficiency metrics</h2></div>
    <div className="efficiency-grid">{stats.map(([label, value, info]) => <div className="efficient-stat" key={label}>
      <span>{label} <span className="metric-help" role="img" tabIndex={0} aria-label={info}><CircleHelp size={12} /><span className="metric-tooltip" aria-hidden="true">{info}</span></span></span>
      <strong>{value}</strong>
    </div>)}</div>
  </section>;
}

function Insights({ data, full = false }: { data: Dashboard; full?: boolean }) {
  const low = [...data.inventory].filter(({ status }) => status === "critical").sort((a, b) => (a.days_cover ?? 0) - (b.days_cover ?? 0))[0];
  const mostSpent = [...data.current.campaigns].sort((a, b) => Number(b.metrics.spend) - Number(a.metrics.spend))[0];
  return <section className={"panel insight-panel " + (full ? "full-insights" : "")} aria-label="Recommendations">
    <div className="panel-heading"><div className="insight-heading"><span className="intelligence-icon"><Sparkles size={17} /></span><div><h2>Recommendations</h2>
      <p>Demo · rule-based</p></div></div><span className="insight-count">{Number(Boolean(low)) + Number(Boolean(mostSpent))}</span></div>
    {low && <Link className="insight-item insight-risk" href="/inventory">
      <span className="insight-kicker"><TriangleAlert size={13} /> Inventory risk</span><strong>Review {low.name} stock</strong>
      <span className="insight-copy">{low.days_cover} days of cover and {count(low.units)} units on hand in the sample inventory.</span><ArrowUpRight className="insight-arrow" size={15} />
    </Link>}
    {mostSpent && <Link className="insight-item insight-ad" href="/campaigns">
      <span className="insight-kicker"><Target size={13} /> Advertising</span><strong>Review your highest-spend campaign</strong>
      <span className="insight-copy">{mostSpent.name} spent {money(mostSpent.metrics.spend)} at {ratioText(mostSpent.metrics.acos_pct, "%")} ACoS.</span><ArrowUpRight className="insight-arrow" size={15} />
    </Link>}
    {!low && !mostSpent && <p className="panel-empty">No recommendations are available for this window.</p>}
    {!full && <Link className="insight-footer" href="/recommendations">See all recommendations <ArrowUpRight size={14} /></Link>}
  </section>;
}

function StatusLine({ data }: { data: Dashboard }) {
  const { open } = useShell();
  const expected = (Date.parse(data.current.end) - Date.parse(data.current.start)) / 86_400_000 + 1;
  return <div className="status-line">
    <span className="mode-pill"><i />{data.current.mode} mode</span>
    {data.current.mode === "demo" && <span className="source-label">Synthetic data</span>}
    {data.current.mode === "manual" && data.current.series.length > 0 && data.current.series.length < expected &&
      <span className="source-label">{data.current.series.length}/{expected} ad days covered</span>}
    <span className="status-divider" />
    <button type="button" className="freshness" onClick={() => open("connection")}>
      <Database size={13} /> {data.latest_fact_day ? "Data through " + shortDate(data.latest_fact_day) : "Data unavailable"}
    </button>
    <span className="attribution">{data.current.attribution_days}-day attribution</span>
  </div>;
}

function OverviewPage({ data }: { data: Dashboard }) {
  const { compare } = useShell();
  const demo = data.current.mode === "demo";
  const sample = data.business && data.business.products.length > 0;
  return <>
    <MetricCards data={data} compare={compare} />
    <div className="content-grid primary-grid"><PerformanceChart data={data} compare={compare} />{demo ? <Insights data={data} /> :
      <Unavailable title="Local report coverage" message="The Command Centre uses daily campaign reports and account-level sales reports for the selected dates." icon={Database}>
        <Link href="/imports" className="button button-outline">Open Import Centre</Link>
      </Unavailable>}</div>
    <AdvertisingMetrics data={data} />
    <div className="content-grid"><CampaignTable campaigns={data.current.campaigns} />
      {sample && data.business ? <ProductRanking products={data.business.products} totalSales={data.business.total_sales ?? "0"} /> :
        <Unavailable title="Product rankings unavailable" message="Product-level analytics require a consistent SKU or ASIN reporting view." />}</div>
    <div className="content-grid even-grid"><Funnel metrics={data.current.metrics} />
      <InventoryPanel inventory={data.inventory} snapshot={data.inventory_date ?? data.latest_fact_day} demo={demo} /></div>
  </>;
}

function Unavailable({ title, message, icon: Icon = CircleSlash, children }: { title: string; message: string; icon?: typeof CircleSlash; children?: ReactNode }) {
  return <section className="panel state-panel"><span className="state-icon"><Icon size={22} /></span>
    <h2>{title}</h2><p>{message}</p>{children}
  </section>;
}

function AccountPage() {
  const { data, theme, toggleTheme, open } = useShell();
  return <section className="panel settings-panel" aria-label="Account preferences">
    <div className="panel-heading"><div><h2>Workspace preferences</h2><p>Appearance and local account scope</p></div><Coffee size={20} className="muted" /></div>
    <dl className="details-list"><div><dt>Seller account</dt><dd>Bold &amp; Brew</dd></div><div><dt>Marketplace</dt><dd>Amazon India</dd></div>
      <div><dt>Currency and time zone</dt><dd>INR · Asia/Kolkata</dd></div><div><dt>Operating mode</dt><dd>{data?.current.mode ?? "Unavailable"}</dd></div></dl>
    <div className="settings-actions"><Button variant="outline" onClick={toggleTheme}>Use {theme === "dark" ? "light" : "dark"} theme</Button>
      <Button variant="outline" onClick={() => open("account")}>Workspace selector</Button></div>
  </section>;
}

function SecurityPage() {
  const { open } = useShell();
  type Controls = { password_minimum: number; maximum_password_age_days: number; authentication: string; secure_cookie: boolean;
    vault_protection: string; retention_days: number; events: {event: string; actor: string; created_at: string}[];
    credentials: { name: string; rotated: number }[] };
  const [status, setStatus] = useState<Controls>();
  const [error, setError] = useState("");
  const [users, setUsers] = useState<{id:number; username:string; email:string|null; full_name:string|null; role:string; active:boolean; approved:boolean; created_at:string|null; last_login:string|null}[]>([]);
  const [accountMessage, setAccountMessage] = useState("");
  const loadUsers = () => fetch("/local-api/api/v1/auth/admin/users", { cache: "no-store" }).then(async (reply) => {
    if (!reply.ok) throw new Error(reply.status === 403 ? "Owner approval is required to manage accounts." : "Account list unavailable.");
    setUsers((await reply.json()).users);
  }).catch((failure: Error) => setAccountMessage(failure.message));
  useEffect(() => {
    const control = new AbortController();
    fetch("/local-api/api/v1/security/status", { cache: "no-store", signal: control.signal })
      .then(async (reply) => {
        if (!reply.ok) throw new Error(reply.status === 403 ? "Security audit access requires the Owner role." : "Security audit data is unavailable.");
        setStatus(await reply.json());
      }).catch((failure: Error) => { if (!control.signal.aborted) setError(failure.message); });
    void loadUsers();
    return () => control.abort();
  }, []);
  async function updateUser(id: number, data: object) {
    setAccountMessage("");
    const reply = await fetch(`/local-api/api/v1/auth/admin/users/${id}`, { method: "PATCH", headers: { "Content-Type": "application/json", "X-SellerPilot-Auth": "1" }, body: JSON.stringify(data) });
    if (!reply.ok) { setAccountMessage((await reply.json().catch(() => ({}))).detail || "Account update failed."); return; }
    setAccountMessage("Account updated."); void loadUsers();
  }
  async function recoveryCode(id: number) {
    const reply = await fetch(`/local-api/api/v1/auth/admin/users/${id}/recovery-code`, { method: "POST", headers: { "X-SellerPilot-Auth": "1" } });
    const result = await reply.json().catch(() => ({}));
    setAccountMessage(reply.ok ? `Recovery code (shown once): ${result.recovery_code}` : result.detail || "Recovery code generation failed.");
  }
  return <section className="panel settings-panel">
    <div className="panel-heading"><div><h2>Operator and data protection</h2><p>Local configuration and recent account activity</p></div><ShieldCheck size={20} /></div>
    {!status ? <p role={error ? "alert" : "status"}>{error || "Loading security controls…"}</p> : <>
      <dl className="details-list">
        <div><dt>Authentication</dt><dd>{status.authentication}</dd></div>
        <div><dt>Password policy</dt><dd>{status.password_minimum} characters minimum · {status.maximum_password_age_days} days maximum</dd></div>
        <div><dt>Session transport</dt><dd>{status.secure_cookie ? "Secure-cookie configuration" : "Loopback HTTP configuration"}</dd></div>
        <div><dt>Credential vault</dt><dd>{status.vault_protection} · {status.credentials.length} credential records</dd></div>
        <div><dt>Inactive reports</dt><dd>{status.retention_days} days before eligible for operator purge</dd></div>
      </dl>
      <h3>Recent security events</h3>
      {status.events.length ? <ul>{status.events.map((entry, index) => <li key={index}>{entry.event.replace(/^security_/, "").replaceAll("_", " ")} · {entry.actor} · {entry.created_at}</li>)}</ul> : <p>No security events recorded.</p>}
      <h3>Account management</h3>
      {accountMessage && <p role="status">{accountMessage}</p>}
      {users.length ? <div className="responsive-table"><table><thead><tr><th>User</th><th>Role</th><th>Status</th><th>Actions</th></tr></thead><tbody>{users.map((user) => <tr key={user.id}><td><strong>{user.full_name || user.username}</strong><br /><small>{user.email || user.username}</small></td><td>{user.role}</td><td>{user.approved ? (user.active ? "Active" : "Inactive") : "Pending approval"}</td><td><div className="auth-actions">{!user.approved && <Button variant="outline" onClick={() => void updateUser(user.id, { approved: true })}>Approve</Button>}<Button variant="outline" onClick={() => void updateUser(user.id, { active: !user.active })}>{user.active ? "Deactivate" : "Activate"}</Button><Button variant="outline" onClick={() => void recoveryCode(user.id)}>Issue recovery code</Button></div></td></tr>)}</tbody></table></div> : <p>No account-management data available.</p>}
    </>}
    <div className="settings-actions"><Button variant="outline" onClick={() => open("stop")}>Emergency stop status</Button></div>
  </section>;
}

function Skeleton() {
  return <section aria-busy="true" className="loading-state" aria-label="Loading workspace data">
    <span role="status" className="sr-only">Loading workspace data</span>
    <div className="kpi-grid">{[0, 1, 2, 3].map((index) => <div className="panel skeleton kpi-skeleton" key={index} />)}</div>
    <div className="content-grid primary-grid"><div className="panel skeleton body-skeleton" /><div className="panel skeleton body-skeleton" /></div>
  </section>;
}

const descriptions: Record<string, string> = {
  "/": "Track sales, advertising, and operational health across your Amazon India business.",
  "/campaigns": "Monitor sponsored campaigns and compare their performance over time.",
  "/inventory": "Review stock cover and the products that need attention.",
  "/profit": "Compare SKU economics, protect contribution profit and test pricing or advertising scenarios.",
  "/recommendations": "Review opportunities across your workspace and prepare a safe execution plan.",
  "/imports": "Preview, map and validate Amazon reports before they enter the local seller dataset.",
  "/reports": "Review workspace alerts and reporting availability.",
  "/integrations": "Manage visibility into local data and official Amazon connections.",
  "/account": "Review your workspace, marketplace and appearance preferences.",
  "/account-security": "Review the execution boundary and automation controls.",
};

function ModuleBody({ item }: { item: Module }) {
  const { data, loading, error, refresh, compare } = useShell();
  if (item.prerequisite) return <Unavailable title="Unavailable in this release" message={item.prerequisite} icon={LockKeyhole}>
    <Link href="/integrations" className="button button-outline">Check data sources <ArrowUpRight size={14} /></Link></Unavailable>;
  if (item.path === "/integrations") return <IntegrationCentre />;
  if (item.path === "/imports") return <ImportCentre />;
  if (item.path === "/profit") return <ProfitIntelligence />;
  if (item.path === "/autopilot") return <Autopilot />;
  if (item.path === "/assistant") return <BusinessAssistant />;
  if (item.path === "/report-builder" || item.path === "/reports") {
    if (data && !["demo", "manual"].includes(data.current.mode)) return <Unavailable title="Local reporting unavailable"
      message="Use Demo or Manual mode for the reporting workspace." />;
    return item.path === "/report-builder" ? <ReportBuilder /> : <ReportingCentre />;
  }
  if (["/inventory", "/pricing", "/competitors"].includes(item.path)) {
    if (data && !["demo", "manual"].includes(data.current.mode)) return <Unavailable title="Local operations unavailable"
      message="Use Demo or Manual mode. Authorized Amazon providers are unconnected." />;
    if (item.path === "/inventory") return <InventoryOperations />;
    if (item.path === "/pricing") return <PricingOperations />;
    return <CompetitorOperations />;
  }
  if (item.path === "/listings") {
    if (data && !["demo", "manual"].includes(data.current.mode)) return <Unavailable title="Local listing workspace unavailable"
      message="Use Demo or Manual mode for listing drafts. SP-API is unconnected." />;
    return <ListingBuilder />;
  }
  if (item.path === "/dayparting") {
    if (data && !["demo", "manual"].includes(data.current.mode)) return <Unavailable title="Local scheduling unavailable"
      message="Choose a Demo or Manual workspace for local schedules." />;
    return <Dayparting />;
  }
  if (item.path === "/campaign-launcher") return <CampaignLauncher />;
  if (item.path === "/keywords" || item.path === "/reverse-asin") {
    if (data && !["demo", "manual"].includes(data.current.mode)) return <Unavailable title="Local research unavailable"
      message="Use Demo or Manual mode with authorized reports." />;
    return <KeywordIntelligence key={item.path} reverse={item.path === "/reverse-asin"} />;
  }
  if (item.path === "/budget-optimizer" || item.path === "/negative-keywords") {
    if (data && !["demo", "manual"].includes(data.current.mode)) return <Unavailable title="Local planning unavailable"
      message="Choose a Demo or Manual workspace to review advertising plans." />;
    return <Planning key={item.path} kind={item.path === "/budget-optimizer" ? "budget" : "negation"} />;
  }
  if (item.path === "/account") return <AccountPage />;
  if (item.path === "/account-security") return <SecurityPage />;
  if (item.path === "/recommendations") return <RecommendationCentre />;
  if (item.path === "/marketing-cloud") return <AmcWorkspace />;
  if (loading) return <Skeleton />;
  if (error) return <Unavailable title="Could not load workspace data" message={error} icon={TriangleAlert}>
    <Button onClick={refresh}><RotateCw size={15} /> Retry connection</Button>
  </Unavailable>;
  if (!data) return null;
  if (item.path === "/campaigns") return <>
    {data.current.series.length > 0 && <><PerformanceChart data={data} compare={compare} initial="advertising" switchable={false} />
      <AdvertisingMetrics data={data} /><CampaignTable campaigns={data.current.campaigns} searchable /></>}
    <CampaignWorkbench dashboard={data} compare={compare} />
  </>;
  const reportingData = data.current.series.length || (item.path === "/" && (data.business || data.inventory.length));
  if (!reportingData) return <Unavailable title="No data in this reporting window" message={data.current.mode === "demo"
    ? "Choose another reporting period or seed the local database to extend Demo coverage."
    : "A supported report import or authorized provider is required for this mode."} icon={Layers3} />;
  switch (item.path) {
    case "/": return <OverviewPage data={data} />;
    default: return <Unavailable title="Data source unavailable" message="A supported local report or authorized Amazon connection is required." />;
  }
}

export function WorkspacePage({ path }: { path: string }) {
  const found = modules.find((entry) => entry.path === path);
  const item = path === "/dashboard" && found ? { ...found, path: "/" } : found;
  if (!item) return null;
  const { data } = useShell();
  return <div className="page-content">
    <div className="page-head">
      <div><div className="page-eyebrow"><item.icon size={13} />{path === "/" ? "Store overview" : item.group}</div>
        <h1>{moduleTitle(item)}</h1>{descriptions[path] && <p>{descriptions[path]}</p>}</div>
      {!["/autopilot", "/budget-optimizer", "/negative-keywords", "/keywords", "/reverse-asin", "/dayparting", "/listings", "/inventory", "/pricing", "/competitors", "/assistant", "/reports", "/report-builder", "/recommendations", "/marketing-cloud"].includes(path) && <PageTools showCompare={path !== "/profit"} />}
    </div>
    {data && <StatusLine data={data} />}
    <div className="module-body"><ModuleBody item={item} /></div>
  </div>;
}
