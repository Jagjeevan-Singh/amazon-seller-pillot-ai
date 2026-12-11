"use client";

import Link from "next/link";
import { Activity, ArrowUpRight, Database, LockKeyhole, Plug, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Button } from "./ui/button";

type Connection = {
  provider: string; name: string; state: string; reason: string; endpoint: string | null; revision: number;
  reference: string | null; request_read_only: boolean; last_verified_at: string | null; last_sync_at: string | null;
  region: string; marketplace: string;
  operations: { name: string; status: string }[];
};
type Job = { request_key: string; kind: "sync" | "reports" | "provider_report"; source: string; state: string; finished_at: string;
  summary: { committed: number; added: number; rolled_back: number; rejected: number; source_rows: number;
    coverage_start: string | null; coverage_end: string | null; report_type?: string }; amazon_receipt: string | null };
type Registry = { mode: string; can_configure: boolean; can_run_local: boolean; live_dispatch: string; storage_ready: boolean;
  connections: Connection[]; marketplace: { label: string; id: string; currency: string; region: string };
  capabilities: { name: string; status: string; detail: string }[]; jobs: Job[] };
type AdsProfile = { profileId?: string; countryCode?: string; currencyCode?: string; accountInfo?: { marketplaceStringId?: string; name?: string }; accountType?: string };
const base = "/local-api/api/v1/integrations";
const title = (value: string) => value.replaceAll("_", " ").replace(/^./, item => item.toUpperCase());
const permissionLabel = (value: string) => value === "unknown" || value === "unavailable" ? "Not checked" : title(value);
const date = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata" });
const stamp = (value: string | null) => value ? date.format(new Date(value)) + " IST" : "Unavailable";

async function request<T>(path = "", method = "GET", data?: object, signal?: AbortSignal) {
  const reply = await fetch(base + path, {
    method, cache: "no-store", signal, body: data ? JSON.stringify(data) : undefined,
    headers: method === "GET" ? undefined : { "Content-Type": "application/json", "X-SellerPilot-Integration": "1" },
  });
  if (!reply.ok) {
    if (reply.status === 401) window.dispatchEvent(new Event("sellerpilot-session-expired"));
    const error = await reply.json().catch(() => ({}));
    throw new Error(typeof error.detail === "string" ? error.detail : "The Integration Centre request could not be completed.");
  }
  return reply.json() as Promise<T>;
}

export function IntegrationCentre() {
  const [data, setData] = useState<Registry>();
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [localKind, setLocalKind] = useState<"sync" | "reports" | "">("");
  const [adsProfiles, setAdsProfiles] = useState<AdsProfile[]>([]);
  const load = useCallback(async (signal?: AbortSignal) => {
    try { setData(await request<Registry>("", "GET", undefined, signal)); }
    catch (failure) { if (!signal?.aborted) setError((failure as Error).message); }
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  async function act<T>(operation: () => Promise<T>, done: (value: T) => string) {
    setBusy(true); setError(""); setNotice("");
    try { setNotice(done(await operation())); await load(); }
    catch (failure) { setError((failure as Error).message); }
    finally { setBusy(false); }
  }
  function runJob(kind: "sync" | "reports") {
    setLocalKind(kind);
    void act(() => request<Job>("/local/jobs", "POST", { kind, request_id: crypto.randomUUID() }),
      job => job.state === "simulated" ? "Demo checkpoint saved." : "Manual report checkpoint saved.");
  }
  async function connectAds() {
    setBusy(true); setError("");
    try { const result = await request<{ authorization_url: string }>("/ads/oauth/start"); window.location.assign(result.authorization_url); }
    catch (failure) { setError((failure as Error).message); setBusy(false); }
  }
  async function retrieveAdsProfiles() {
    setBusy(true); setError("");
    try { const result = await request<{ profiles: AdsProfile[] }>("/ads/profiles"); setAdsProfiles(result.profiles); setNotice("Advertising profiles retrieved. Select the Bold & Brew India profile below."); }
    catch (failure) { setError((failure as Error).message); }
    finally { setBusy(false); }
  }

  const local = (data?.mode === "demo" || data?.mode === "manual") && data.can_run_local;
  const lastLocal = data?.jobs.find(job => job.kind === "sync");
  const ollama = data?.capabilities.find(item => item.name === "Ollama");

  return <div className="int-centre">
    <section className="panel int-panel">
      <div className="int-heading"><div><span className="int-kicker"><Plug size={16} /> Provider management</span>
        <h2>Amazon connections</h2><p>Manage local configuration, verify access and inspect reconciliation history.</p></div>
        <span className="int-badge"><LockKeyhole size={15} /> Live dispatch locked</span></div>
      <div className="int-summary">
        <div><small>Marketplace</small><strong>{data?.marketplace.label ?? "Checking…"}</strong></div>
        <div><small>Operating mode</small><strong>{data ? title(data.mode) : "Checking…"}</strong></div>
        <div><small>Latest local reconciliation</small><strong>{stamp(lastLocal?.finished_at ?? null)}</strong></div>
      </div>
    </section>
    {data?.mode === "production" && <section className="panel int-panel int-message" aria-label="Secure credential setup">
      <div className="int-heading"><div><span className="int-kicker"><LockKeyhole size={15} /> Secure local setup</span>
        <h2>Credentials stay on this workstation</h2>
        <p>Enter the SP-API Client Secret and Refresh Token only through the local DPAPI-backed console. They are never sent through this browser or displayed by SellerPilot.</p>
        <p><code>python -m sellerpilot.security_admin credential-set sp_client_secret</code><br /><code>python -m sellerpilot.security_admin credential-set sp_refresh_token</code></p></div>
      </div>
    </section>}
    {error && <div className="panel int-panel int-message" role="alert">{error}
      <Button variant="outline" disabled={busy} onClick={() => { setError(""); void load(); }}>Retry</Button></div>}
    {notice && <p className="panel int-panel int-message" role="status">{notice}</p>}
    {!data && !error && <p className="panel int-panel" role="status">Loading integration status…</p>}
    {data && <>
      <section className="panel int-panel" aria-label="Local provider">
        <div className="int-heading"><div><span className="int-kicker"><Database size={15} /> Local data provider</span>
          <h2>{data.mode === "demo" ? "Demo simulation" : data.mode === "manual" ? "Manual reports" : "Local reconciliation"}</h2>
          <p>{data.mode === "demo" ? "Reconcile synthetic report coverage and record a Demo checkpoint." : data.mode === "manual" ?
            "Compare the latest committed reports with the previous local checkpoint. Rolled-back imports are excluded." :
            "Choose Demo or Manual mode to use local reconciliation."}</p></div>
          <div className="int-actions">
            {data.mode === "manual" && <Link className="button button-outline" href="/imports">Import Centre <ArrowUpRight size={15} /></Link>}
            <Button disabled={busy || !local} onClick={() => runJob("sync")}><RefreshCw size={15} /> Reconcile local data</Button>
            <Button variant="outline" disabled={busy || !local} onClick={() => runJob("reports")}>Track report coverage</Button>
          </div>
        </div>
        {busy && localKind && <p role="status">Updating local checkpoint…</p>}
        {!data.storage_ready ? <p>Run database migrations to enable connection management and reconciliation.</p> :
          !data.can_run_local && <p>Local reconciliation requires an Owner or Operator.</p>}
      </section>
      <section className="int-grid" aria-label="Official providers">
        {data.connections.map(connection => <article className="panel int-panel int-connection" key={connection.provider}>
          <div className="int-heading"><h3>{connection.name}</h3><span className="int-badge" data-state={connection.state}>{title(connection.state)}</span></div>
          <p>{connection.reason}</p>
          <dl className="int-dates">
            <div><dt>Region</dt><dd>{connection.region === "EU" ? "EU · IN" : "Pending verification"}</dd></div>
            <div><dt>Last verified</dt><dd>{stamp(connection.last_verified_at)}</dd></div>
            <div><dt>Amazon sync</dt><dd>{stamp(connection.last_sync_at)}</dd></div>
          </dl>
          {connection.endpoint && <p className="int-endpoint"><code>{connection.endpoint}</code></p>}
          <details>
            <summary>Permission and capability registry</summary>
            <ul className="int-permissions">{connection.operations.map(operation => <li key={operation.name}>
              <span>{title(operation.name)}</span><span>{permissionLabel(operation.status)}</span>
            </li>)}</ul>
          </details>
          {data.can_configure ? <details>
            <summary>Connection configuration</summary>
            <form className="int-form" key={connection.revision} onSubmit={event => {
              event.preventDefault(); setLocalKind("");
              const fields = new FormData(event.currentTarget);
              void act(() => request("/" + connection.provider + "/configuration", "PUT", {
                revision: connection.revision, marketplace: fields.get("marketplace"), region: fields.get("region"),
                reference: fields.get("reference"), request_read_only: fields.has("read"),
                ...(connection.provider === "ads" ? {
                  client_id: fields.get("client_id"), client_secret: fields.get("client_secret"),
                  refresh_token: fields.get("refresh_token"), redirect_uri: fields.get("redirect_uri"),
                } : {}),
              }), () => "Connection configuration saved.");
            }}>
              <label>Marketplace<select name="marketplace" defaultValue="IN"><option value="IN">Amazon India</option></select></label>
              <label>Endpoint region<select name="region" defaultValue={connection.region}>
                <option value={connection.region}>{connection.region === "EU" ? "Europe · India" : "Pending provider verification"}</option>
              </select></label>
              <label className="int-wide">{connection.provider === "sp" ? "Merchant token" : connection.provider === "ads" ? "Ads profile ID" : "Account reference"}
                {connection.provider === "ads" && adsProfiles.length ? <select name="reference" defaultValue={connection.reference ?? ""}><option value="">Select a profile</option>{adsProfiles.map(profile => <option key={profile.profileId} value={profile.profileId}>{profile.profileId} · {profile.countryCode} · {profile.currencyCode}</option>)}</select> :
                  <input name="reference" placeholder={connection.provider === "sp" ? "Enter your Amazon merchant token" : "Optional account reference"} defaultValue={connection.reference ?? ""} maxLength={64} />}</label>
              {connection.provider === "ads" && <>
                <label className="int-wide">Amazon Ads Client ID<input name="client_id" autoComplete="off" placeholder="amzn1.application-oa2-client…" /></label>
                <label>Client Secret<input name="client_secret" type="password" autoComplete="new-password" placeholder="Stored in encrypted vault" /></label>
                <label>Refresh Token<input name="refresh_token" type="password" autoComplete="off" placeholder="Stored in encrypted vault" /></label>
                <label className="int-wide">OAuth Redirect URI<input name="redirect_uri" type="url" placeholder="https://your-domain.example/ads/oauth/callback" /></label>
                <p className="int-help int-wide">Secrets are sent only to this authenticated local API and are encrypted immediately. They are never saved in connection metadata or shown again.</p>
              </>}
              {data.mode === "production" && <label className="int-wide int-check"><input type="checkbox" name="read"
                defaultChecked={connection.request_read_only} /> Record consent for future read-only verification</label>}
              <div className="int-actions int-wide"><Button type="submit" disabled={busy}>Save configuration</Button>
                <Button type="button" variant="outline" disabled={busy || connection.state === "disconnected"} onClick={() => {
                  setLocalKind("");
                  void act(() => request("/" + connection.provider + "/configuration/" + connection.revision, "DELETE"),
                    () => "Local connection configuration cleared.");
                }}>Clear configuration</Button></div>
            </form>
          </details> : data.storage_ready && <p>Connection setup requires an Owner.</p>}
          <div className="int-actions">
            {data.can_configure && <Button variant="outline" disabled={busy} onClick={() => {
              setLocalKind("");
              void act(() => request<{ reason: string }>("/" + connection.provider + "/validate", "POST"), result => result.reason);
            }}>Check readiness</Button>}
            {connection.provider === "ads" && data.can_configure && <>
              <Button variant="outline" disabled={busy} onClick={() => void connectAds()}>Connect Amazon Ads</Button>
              <Button variant="outline" disabled={busy} onClick={() => void retrieveAdsProfiles()}>Retrieve advertising profiles</Button>
            </>}
            {connection.provider === "amc" && <Link href="/marketing-cloud">Open AMC workspace <ArrowUpRight size={14} /></Link>}
            {connection.provider === "stream" && <Link href="/dayparting">Open hourly reports <ArrowUpRight size={14} /></Link>}
          </div>
          {connection.provider === "ads" && adsProfiles.length > 0 && <p className="int-help">{adsProfiles.length} profile(s) available. Reopen configuration to select one, then save and check readiness.</p>}
        </article>)}
      </section>
      <section className="panel int-panel" aria-label="Integration job history">
        <h2><Activity size={18} /> Integration job history</h2>
        <p>Local receipts record coverage and reconciliation. Provider receipts appear after verified adapter activity.</p>
        {!data.jobs.length && <p>No local integration jobs have been recorded.</p>}
        {data.jobs.map(job => <details key={job.request_key} className="int-job">
          <summary>{job.kind === "sync" ? "Local reconciliation" : job.kind === "provider_report" ? "Provider report" : "Report coverage"} · {title(job.state)} · {stamp(job.finished_at)}</summary>
          <dl className="int-dates">
            <div><dt>Source</dt><dd>{job.source === "demo" ? "Synthetic Demo" : job.source === "manual" ? "Manual imports" :
              data.connections.find(connection => connection.provider === job.source)?.name}</dd></div>
            {job.kind === "provider_report" ? <>
              <div><dt>Report type</dt><dd>{job.summary.report_type}</dd></div>
              <div><dt>Amazon receipt</dt><dd>{job.amazon_receipt ? "Verified" : "Unavailable"}</dd></div>
            </> : <>
            <div><dt>Committed reports</dt><dd>{job.summary.committed}</dd></div>
            <div><dt>New since checkpoint</dt><dd>{job.summary.added}</dd></div>
            <div><dt>Source rows</dt><dd>{job.summary.source_rows}</dd></div>
            <div><dt>Rolled back / rejected</dt><dd>{job.summary.rolled_back} / {job.summary.rejected}</dd></div>
            </>}
            <div><dt>Reported coverage</dt><dd>{job.summary.coverage_start && job.summary.coverage_end ?
              job.summary.coverage_start + " to " + job.summary.coverage_end : "Unavailable"}</dd></div>
          </dl>
        </details>)}
      </section>
      {ollama && <section className="panel int-panel"><h2>Ollama</h2><p>{ollama.detail}</p></section>}
    </>}
  </div>;
}
