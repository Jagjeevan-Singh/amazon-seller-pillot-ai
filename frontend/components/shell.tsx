"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  AlarmClock, ArrowDown, ArrowUpRight, Bell, CalendarDays, Check, ChevronDown, ChevronRight,
  ChevronsUpDown, Coffee, Command, Menu, Moon, PanelLeftClose,
  PanelLeftOpen, Search, ShieldAlert, Sun, X,
} from "lucide-react";
import {
  createContext, useContext, useEffect, useRef, useState,
  type FormEvent, type KeyboardEvent, type ReactNode,
} from "react";
import { autopilotWrite, localGet } from "@/lib/api";
import type { Dashboard } from "@/lib/contracts";
import { istTime, istToday, shortDate } from "@/lib/format";
import { groups, modules, moduleTitle } from "@/lib/modules";
import { Button } from "./ui/button";
import { PublicFooter } from "./public-site";

function EmergencyStopButton() {
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  return <div><Button variant="outline" disabled={busy} onClick={async () => {
    setBusy(true);
    try {
      await autopilotWrite("control/stop");
      window.dispatchEvent(new Event("sellerpilot-autopilot-stop"));
      setMessage("Local AutoPilot emergency stop engaged.");
    }
    catch (failure) { setMessage((failure as Error).message); }
    finally { setBusy(false); }
  }}>Engage local emergency stop</Button>{message && <p role="status">{message}</p>}</div>;
}

type Range = { days: number } | { start: string; end: string };
type DialogName = "search" | "notifications" | "dates" | "account" | "connection" | "stop";
type Theme = "dark" | "light";

type ShellState = {
  data: Dashboard | undefined;
  loading: boolean;
  error: string;
  refresh: () => void;
  open: (dialog: DialogName) => void;
  theme: Theme;
  toggleTheme: () => void;
  compare: boolean;
  toggleCompare: () => void;
  rangeLabel: string;
};

const ShellContext = createContext<ShellState | null>(null);
export function useShell() {
  const state = useContext(ShellContext);
  if (!state) throw new Error("AppShell is required");
  return state;
}

function Modal({ title, close, children, className = "" }: { title: string; close: () => void; children: ReactNode; className?: string }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const trigger = document.activeElement;
    ref.current?.showModal();
    ref.current?.querySelector<HTMLElement>("[data-initial-focus]")?.focus();
    return () => { if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus(); };
  }, []);
  return <dialog ref={ref} className={"modal " + className} aria-labelledby="workspace-dialog-title" onClose={close}
    onClick={(event) => { if (event.target === event.currentTarget) event.currentTarget.close(); }}>
    <div className="modal-body">
      <div className="modal-title"><h2 id="workspace-dialog-title">{title}</h2>
        <button className="icon-button" type="button" aria-label="Close dialog" onClick={() => ref.current?.close()}><X size={18} /></button></div>
      {children}
    </div>
  </dialog>;
}

function CommandPalette({ navigate }: { navigate: (path: string) => void }) {
  const [search, setSearch] = useState("");
  const [active, setActive] = useState(0);
  const results = modules.filter((item) => (moduleTitle(item) + " " + item.label + " " + item.group).toLowerCase().includes(search.trim().toLowerCase()));
  const activeRef = useRef<HTMLButtonElement>(null);

  function onKey(event: KeyboardEvent<HTMLInputElement>) {
    if (!results.length) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      setActive((index) => (index + results.length + (event.key === "ArrowDown" ? 1 : -1)) % results.length);
      requestAnimationFrame(() => activeRef.current?.scrollIntoView({ block: "nearest" }));
    }
    if (event.key === "Enter") {
      event.preventDefault();
      navigate(results[active].path);
    }
  }

  return <>
    <label className="command-input"><Search size={19} /><input data-initial-focus value={search} aria-label="Search workspace modules"
      placeholder="Find a page or module…" onKeyDown={onKey} onChange={(event) => { setSearch(event.target.value); setActive(0); }} /></label>
    <div className="command-results" aria-label="Matching pages">
      {results.map((item, index) => <button type="button" key={item.path} ref={index === active ? activeRef : undefined}
        className={index === active ? "selected" : ""} onMouseEnter={() => setActive(index)} onClick={() => navigate(item.path)}>
        <item.icon size={17} /><span>{moduleTitle(item)}</span><small>{item.group}</small><ArrowUpRight size={14} /></button>)}
      {!results.length && <p className="muted">No pages match your search.</p>}
    </div>
    <div className="command-hint"><span><kbd>↑</kbd> <kbd>↓</kbd> Navigate</span><span><kbd>Enter</kbd> Open</span><span><kbd>Esc</kbd> Close</span></div>
  </>;
}

function DatePicker({ range, apply }: { range: Range; apply: (range: Range) => void }) {
  const today = istToday();
  const { data } = useShell();
  const [start, setStart] = useState("start" in range ? range.start : data?.current.start ?? today);
  const [end, setEnd] = useState("end" in range ? range.end : data?.current.end ?? today);
  const [error, setError] = useState("");
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const duration = (Date.parse(end) - Date.parse(start)) / 86_400_000 + 1;
    if (!Number.isFinite(duration) || duration < 1 || duration > 90 || end > today) {
      setError("Choose an inclusive range of 1–90 days ending today or earlier.");
      return;
    }
    apply({ start, end });
  }
  return <>
    <div className="date-presets">{[7, 14, 30, 60, 90].map((days) =>
      <button type="button" key={days} className={"button button-outline " + ("days" in range && range.days === days ? "selected" : "")}
        aria-pressed={"days" in range && range.days === days} onClick={() => apply({ days })}>Last {days} days</button>)}</div>
    <form className="date-form" onSubmit={submit}>
      <div><label htmlFor="range-start">Start date</label><input type="date" id="range-start" min="2000-01-01" max={today} value={start} onChange={(e) => setStart(e.target.value)} required /></div>
      <div><label htmlFor="range-end">End date</label><input type="date" id="range-end" min="2000-01-01" max={today} value={end} onChange={(e) => setEnd(e.target.value)} required /></div>
      {error && <p role="alert" className="risk-text">{error}</p>}
      <Button type="submit">Apply custom range</Button>
    </form>
  </>;
}

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  // Public pages render their own marketing/legal shell. The application shell
  // still wraps them because Next's root layout is shared, so do not add the
  // private-workspace footer a second time on those routes.
  const isPublicPage = new Set([
    "/", "/about", "/features", "/privacy-policy", "/privacy", "/terms-of-service", "/terms",
    "/data-protection", "/security", "/cookie-policy", "/acceptable-use", "/data-deletion", "/contact", "/support",
    "/login", "/register", "/forgot-password", "/reset-password",
  ]).has(pathname);
  const router = useRouter();
  const route = modules.find((item) => item.path === pathname);
  const [theme, setTheme] = useState<Theme>("dark");
  const [slim, setSlim] = useState(false);
  const [mobile, setMobile] = useState(false);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [dialog, setDialog] = useState<DialogName>();
  const [range, setRange] = useState<Range>({ days: 30 });
  const [compare, setCompare] = useState(true);
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<{ key: string; data?: Dashboard; error?: string }>();
  const [checked, setChecked] = useState<string>();
  const [seenDate, setSeenDate] = useState("");
  const [operationalAlerts, setOperationalAlerts] = useState<{ id: string; title: string; detail: string; path: string }[]>([]);
  const [alertsReady, setAlertsReady] = useState(false);
  const mobileMenu = useRef<HTMLButtonElement>(null);
  const mobileClose = useRef<HTMLButtonElement>(null);
  const query = "days" in range ? "days=" + range.days : new URLSearchParams(range).toString();
  const requestKey = query + ":" + attempt;
  const loading = result?.key !== requestKey;
  const data = result?.data;
  const mode = data?.current.mode;
  const error = loading ? "" : result?.error ?? "";
  const connectionLabel = error ? "Local API unavailable" : checked ? "Local API connected" : "Checking local API";
  const connectionSource = mode === "demo" ? "Demo dataset" : "Local workspace";
  const stockAlerts = data?.inventory.filter((item) => item.status === "critical" || item.status === "watch") ?? [];
  const alertKey = operationalAlerts.length ? JSON.stringify(operationalAlerts.map((item) => item.id).sort()) : data?.latest_fact_day;
  const unread = alertKey && seenDate !== alertKey ? operationalAlerts.length || stockAlerts.length : 0;
  function openDialog(name?: DialogName) {
    if (name === "notifications") setAlertsReady(false);
    setDialog(name);
  }
  const close = () => openDialog(undefined);

  useEffect(() => {
    if (dialog !== "notifications" || (mode !== "demo" && mode !== "manual")) return;
    const controller = new AbortController();
    Promise.allSettled([
      localGet<{ alerts: { id: string; title: string; detail: string; path: string }[] }>("api/v1/operations/alerts", controller.signal),
      localGet<{ alerts: { id: number; title: string; detail: string; path: string; read_at: string | null }[] }>("api/v1/reports/notifications", controller.signal),
    ]).then(([operations, reports]) => {
        if (!controller.signal.aborted) {
          const durable = reports.status === "fulfilled" ? reports.value.alerts.filter((row) => !row.read_at).slice(0, 12)
            .map((row) => ({ ...row, id: "report:" + row.id })) : [];
          setOperationalAlerts([...durable, ...(operations.status === "fulfilled" ? operations.value.alerts : [])]);
          setAlertsReady(true);
        }
      });
    return () => controller.abort();
  }, [dialog, mode]);

  useEffect(() => {
    const controller = new AbortController();
    localGet<Dashboard>("api/v1/dashboard?" + query, controller.signal)
      .then((payload) => {
        if (controller.signal.aborted) return;
        setResult({ key: requestKey, data: payload });
        setChecked(new Date().toISOString());
      })
      .catch((failure: Error) => {
        if (controller.signal.aborted) return;
        setResult((previous) => ({ key: requestKey, data: previous?.data, error: failure.message }));
        setChecked(new Date().toISOString());
      });
    return () => controller.abort();
  }, [query, requestKey]);

  useEffect(() => {
    try {
      setTheme(localStorage.getItem("sellerpilot-theme") === "light" ? "light" : "dark");
      setSlim(localStorage.getItem("sellerpilot-sidebar") === "slim");
      setSeenDate(localStorage.getItem("sellerpilot-notifications-seen") ?? "");
    } catch { /* In-memory controls remain available. */ }
    function commandShortcut(event: globalThis.KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        openDialog("search");
      }
    }
    window.addEventListener("keydown", commandShortcut);
    return () => window.removeEventListener("keydown", commandShortcut);
  }, []);

  useEffect(() => {
    if (!mobile) return;
    mobileClose.current?.focus();
    const layout = window.matchMedia("(max-width: 720px)");
    const closeOnResize = () => { if (!layout.matches) setMobile(false); };
    const closeOnEscape = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape" && !document.querySelector("dialog[open]")) setMobile(false);
    };
    layout.addEventListener("change", closeOnResize);
    window.addEventListener("keydown", closeOnEscape);
    return () => {
      layout.removeEventListener("change", closeOnResize);
      window.removeEventListener("keydown", closeOnEscape);
      requestAnimationFrame(() => mobileMenu.current?.focus());
    };
  }, [mobile]);

  const refresh = () => setAttempt((value) => value + 1);
  function toggleTheme() {
    const next = theme === "dark" ? "light" : "dark";
    setTheme(next);
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem("sellerpilot-theme", next); } catch { /* Optional preference. */ }
  }
  function toggleSlim() {
    setSlim(!slim);
    try { localStorage.setItem("sellerpilot-sidebar", slim ? "full" : "slim"); } catch { /* Optional preference. */ }
  }
  async function markSeen() {
    const latest = alertKey;
    if (!latest) return;
    if (operationalAlerts.some((item) => item.id.startsWith("report:"))) {
      try {
        await fetch("/local-api/api/v1/reports/notifications/read", { method: "PUT",
          headers: { "Content-Type": "application/json", "X-SellerPilot-Reports": "1" }, body: JSON.stringify({ ids: null }) });
      } catch { /* Preserve local visual acknowledgement when the API is unavailable. */ }
    }
    setSeenDate(latest);
    try { localStorage.setItem("sellerpilot-notifications-seen", latest); } catch { /* Optional preference. */ }
  }
  function navigate(path: string) {
    close();
    setMobile(false);
    router.push(path);
  }
  const rangeLabel = "days" in range ? "Last " + range.days + " days" : shortDate(range.start) + " – " + shortDate(range.end);
  const titles = { account: "Workspace account", dates: "Reporting dates", search: "Search & commands",
    notifications: "Notifications", connection: "Data & connection", stop: "Automation emergency stop" };

  return <ShellContext.Provider value={{ data, loading, error, refresh, open: openDialog, theme, toggleTheme,
    compare, toggleCompare: () => setCompare(!compare), rangeLabel }}>
    <div className={"workspace-shell " + (slim ? "shell-slim" : "") + (mobile ? " mobile-open" : "")}>
      <a className="skip-link" href="#workspace-main" inert={mobile}>Skip to main content</a>
      {mobile && <button type="button" className="mobile-scrim" tabIndex={-1} aria-label="Close navigation" onClick={() => setMobile(false)} />}
      <aside className="sidebar" aria-label="Workspace sidebar">
        <div className="sidebar-brand">
          <Link href="/dashboard" className="logo" aria-label="SellerPilot AI dashboard" onClick={() => setMobile(false)}>
            <span className="logo-mark"><span /><span /><span /></span><span className="logo-type">SellerPilot <span>AI</span></span>
          </Link>
          <button type="button" className="icon-button rail-toggle" aria-label={slim ? "Expand sidebar" : "Collapse sidebar"} aria-expanded={!slim} onClick={toggleSlim}>{slim ? <PanelLeftOpen size={17} /> : <PanelLeftClose size={17} />}</button>
          <button ref={mobileClose} type="button" className="icon-button mobile-close" aria-label="Close sidebar" onClick={() => setMobile(false)}><X size={19} /></button>
        </div>
        <button type="button" className="store-select" onClick={() => openDialog("account")}>
          <span className="store-icon"><Coffee size={17} /></span>
          <span className="store-text"><strong>Bold &amp; Brew</strong><small>Amazon India</small></span><ChevronsUpDown className="store-chevron" size={14} />
          <span className="sr-only">Select workspace and marketplace</span>
        </button>
        <nav className="side-nav" aria-label="Workspace navigation">
          {groups.map(({ label, icon: Icon, items }, index) => {
            const active = route?.group === label;
            const isExpanded = expanded[label] ?? (active || index === 1);
            return <div className={"nav-group " + (active ? "group-current" : "")} key={label}>
              {index === 0 ? <div className="nav-label">{label}</div> :
                <button type="button" className="nav-group-toggle" title={label}
                  aria-expanded={slim && !mobile ? false : isExpanded} aria-controls={"nav-group-" + index} onClick={() => {
                    if (slim && !mobile) toggleSlim();
                    setExpanded((state) => ({ ...state, [label]: slim && !mobile ? true : !isExpanded }));
                  }}><Icon size={16} /><span>{label}</span><ChevronDown className="nav-chevron" size={14} /></button>}
              <div id={"nav-group-" + index} hidden={index !== 0 && (!isExpanded || (slim && !mobile))} className="nav-links">
                {items.map(({ path, label, icon: ItemIcon }) => <Link key={path} href={path} prefetch={false}
                  title={label} onClick={() => setMobile(false)} aria-current={pathname === path ? "page" : undefined}>
                  <ItemIcon size={16} /><span>{label}</span>
                </Link>)}
              </div>
            </div>;
          })}
        </nav>
        <div className="sidebar-foot">
          <button type="button" className="connection-button" onClick={() => openDialog("connection")}>
            <span className={"pulse " + (error ? "pulse-risk" : !checked ? "pulse-idle" : "")} />
            <span><strong>{connectionLabel}</strong><small>{connectionSource}</small></span><ChevronRight size={14} />
            <span className="sr-only">Data and connection status</span>
          </button>
        </div>
      </aside>
      <div className="main-layout" inert={mobile}>
        <header className="topbar">
          <button ref={mobileMenu} className="icon-button mobile-menu" type="button" aria-label="Open navigation" aria-expanded={mobile} onClick={() => setMobile(true)}><Menu size={21} /></button>
          <Link className="mobile-wordmark" href="/dashboard">SellerPilot</Link>
          <div className="breadcrumbs"><span>Workspace</span><ChevronRight size={14} /><strong>{route?.group ?? "Pages"}</strong></div>
          <div className="header-actions">
            <button className="search-trigger" type="button" onClick={() => openDialog("search")} aria-keyshortcuts="Control+K Meta+K">
              <Search size={16} /><span className="search-text">Search anything…</span><kbd aria-hidden="true"><Command size={11} /> K</kbd>
              <span className="sr-only">Open command palette</span></button>
            <span className="header-divider" />
            <button type="button" className="icon-button" title="Toggle theme" aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"} onClick={toggleTheme}>{theme === "dark" ? <Sun size={17} /> : <Moon size={17} />}</button>
            <button type="button" className="icon-button bell-button" aria-label={unread ? "Notifications, " + unread + " unread" : "Notifications"} onClick={() => openDialog("notifications")}><Bell size={17} />{Boolean(unread) && <i />}</button>
            <button type="button" className="icon-button stop-button" title="Automation emergency stop" aria-label="Automation emergency stop" onClick={() => openDialog("stop")}><ShieldAlert size={18} /></button>
            <Link className="avatar" href="/account" aria-label="BB · Account settings" title="Account settings">BB</Link>
          </div>
        </header>
        <main id="workspace-main" tabIndex={-1}>{children}</main>
        {!isPublicPage && <PublicFooter />}
      </div>
    </div>
    {dialog && <Modal key={dialog} title={titles[dialog]} close={close} className={dialog === "search" ? "command-modal" : ""}>
      {dialog === "search" && <CommandPalette navigate={navigate} />}
      {dialog === "dates" && <DatePicker range={range} apply={(next) => { setRange(next); close(); }} />}
      {dialog === "account" && <>
        <p className="dialog-copy">SellerPilot is scoped to your single Bold &amp; Brew seller account.</p>
        <button type="button" className="account-option" onClick={close}><span className="store-icon"><Coffee size={17} /></span>
          <span><strong>Bold &amp; Brew</strong><small>Amazon India · INR · Asia/Kolkata</small></span><Check size={18} /></button>
        <button type="button" className="button button-outline" onClick={() => navigate("/account")}>Account settings <ArrowUpRight size={15} /></button>
      </>}
      {dialog === "connection" && <>
        <dl className="details-list">
          <div><dt>Local API</dt><dd>{error ? "Unavailable" : checked ? "Connected" : "Checking"}</dd></div>
          <div><dt>Last connection check</dt><dd>{checked ? istTime(checked) : "Pending"}</dd></div>
          <div><dt>Latest local fact</dt><dd>{data?.latest_fact_day ? shortDate(data.latest_fact_day) + (mode === "demo" ? " · Demo" : " · Imported") : "Unavailable"}</dd></div>
          <div><dt>Last Amazon sync</dt><dd>{data?.last_sync_at ? istTime(data.last_sync_at) : "Unavailable · provider unconnected"}</dd></div>
        </dl>
        <div className="dialog-actions"><Button onClick={refresh} disabled={loading}>{loading ? "Checking…" : "Check connection"}</Button>
          <button type="button" className="button button-outline" onClick={() => navigate("/integrations")}>Open integrations</button></div>
      </>}
      {dialog === "notifications" && <>
        {!alertsReady && (mode === "demo" || mode === "manual") ? <p className="dialog-copy" role="status">Loading local alerts…</p> :
          (operationalAlerts.length > 0 || stockAlerts.length > 0) ? <>
          <p className="dialog-copy">{operationalAlerts.some((item) => item.id.startsWith("report:")) ? "Local reporting and business alerts." :
            operationalAlerts.length ? "Inventory, price and contribution alerts from local observations." :
            mode === "demo" ? "Demo inventory alerts from the latest local snapshot." : "Inventory alerts from the latest imported snapshot."}</p>
          <div className="notification-list">{operationalAlerts.length ? operationalAlerts.map((item) =>
            <button type="button" key={item.id} onClick={() => navigate(item.path)}>
              <AlarmClock size={17} /><span><strong>{item.title}</strong><small>{item.detail}</small></span><ChevronRight size={16} />
            </button>) : stockAlerts.map((item) => <button type="button" key={item.sku} onClick={() => navigate("/inventory")}>
            <AlarmClock size={17} /><span><strong>{item.name}</strong><small>{item.days_cover} days of cover · {item.units} units</small></span><ChevronRight size={16} /></button>)}</div>
          {Boolean(unread) && <button type="button" className="button button-outline" onClick={markSeen} style={{ marginTop: 16 }}>Mark all as read</button>}
          {!unread && <p className="dialog-copy" role="status">All alerts read.</p>}
        </> : <p className="dialog-copy">No notifications are available for this workspace.</p>}
        <Link href="/reports" className="button button-outline" onClick={close}>Notification history</Link>
      </>}
      {dialog === "stop" && <>
        <div className="stop-notice"><ShieldAlert size={24} /><div><strong>Automation execution is disabled</strong>
          <p>The local stop blocks AutoPilot proposals and simulations until it is reset and AutoPilot is resumed.</p></div></div>
        {(mode === "demo" || mode === "manual") && <div className="dialog-actions"><EmergencyStopButton /></div>}
        <div className="dialog-actions"><Button variant="outline" onClick={() => navigate("/account-security")}>Review execution controls</Button></div>
      </>}
    </Modal>}
  </ShellContext.Provider>;
}

export function PageTools({ showCompare = true }: { showCompare?: boolean }) {
  const { open, rangeLabel, compare, toggleCompare } = useShell();
  return <div className="page-tools">
    <button type="button" className="button button-outline" onClick={() => open("dates")}><CalendarDays size={16} />{rangeLabel}<ChevronDown size={14} /></button>
    {showCompare && <button type="button" className="button button-outline compare-button" aria-pressed={compare} onClick={toggleCompare}><ArrowDown size={14} /><span>Compare</span></button>}
  </div>;
}

