"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ClipboardCheck, FileJson, History, ScanLine, Search, ShieldCheck, Sparkles } from "lucide-react";
import { Button } from "./ui/button";

const base = "/local-api/api/v1/listings";
const fields = {
  title: "Product title", bullets: "Bullet points", description: "Product description", search_terms: "Backend search terms",
  placement: "Keyword placement", a_plus: "A+ content", faq: "Product FAQ", creative: "Image and creative brief",
} as const;
type Field = keyof typeof fields;
type Copy = Record<Exclude<Field, "bullets" | "placement">, string> & { bullets: string[]; placement: string[] };
type Editable = Record<Field, string>;
type Facts = {
  brand: string; product_name: string; composition: string; ingredients: string;
  net_weight: string; evidence: string; product_type: string; locale: string; keywords: string[];
};
type Limits = { title: number; bullets: number; bullet: number; description: number; search_bytes: number; prohibited_phrases: string[] };
type Product = { id: number; sku: string; asin: string | null; title: string | null };
type Catalog = { mode: string; ollama_enabled: boolean; products: Product[] };
type Assessment = {
  score: number | null; dimensions: Record<string, number>; blocking: boolean;
  findings: { dimension: string; level: string; message: string }[];
  coverage: { term: string; present: boolean }[];
};
type Official = { state: string; errors: string[]; message: string };
type Result = { audit: Assessment; official: Official };
type Workspace = Result & {
  product: Product; revision: number; facts: Facts; limits: Limits; facts_ready: boolean;
  current: Copy; proposed: Copy; current_version: number | null; proposed_version: number | null;
  current_audit: Assessment | null; current_official: Official | null; definition_version: string | null;
  proposal: { status: string; request_preview: object | null } | null;
  history: { version: number; kind: string; title: string | null; source: string | null;
    created_at: string; digest: string | null; parent: number | null }[];
};
const listFields = (key: Field): key is "bullets" | "placement" => key === "bullets" || key === "placement";
const editable = (copy: Copy) => Object.fromEntries(
  Object.keys(fields).map((key) => [key, listFields(key as Field) ? (copy[key as Field] as string[]).join("\n") : copy[key as Field]]),
) as Editable;
const lines = (value: string) => value.split("\n").map((line) => line.trim()).filter(Boolean);
const payloadCopy = (copy: Editable) => ({ ...copy, bullets: lines(copy.bullets), placement: lines(copy.placement) });

async function api<T>(path = "", method = "GET", payload?: unknown, signal?: AbortSignal): Promise<T> {
  const response = await fetch(base + path, {
    cache: "no-store", method, signal, headers: { "Content-Type": "application/json", "X-SellerPilot-Listings": "1" },
    body: payload === undefined ? undefined : JSON.stringify(payload),
  });
  if (!response.ok) {
    const detail = (await response.json().catch(() => null))?.detail;
    throw new Error(typeof detail === "string" ? detail :
      (Array.isArray(detail) ? detail[0]?.msg : null) ?? "The local Listing Builder could not complete this request.");
  }
  return response.json();
}

const factLabels = {
  brand: "Brand", product_name: "Product name", composition: "Coffee composition", ingredients: "Ingredients",
  net_weight: "Net weight", evidence: "Evidence reference", product_type: "Amazon product type",
} as const;
const limitLabels = { title: "Title characters", bullets: "Bullet count", bullet: "Characters per bullet",
  description: "Description characters", search_bytes: "Search terms UTF-8 bytes" } as const;
const limitsRange = { title: [20, 500], bullets: [1, 15], bullet: [30, 800], description: [100, 8000], search_bytes: [20, 900] };
const tabs = { copy: "Listing copy", content: "A+, FAQ & creative", history: "Version history" } as const;
const labelForKind: Record<string, string> = {
  settings: "Fact sheet and rules", existing: "Existing copy", draft: "Saved draft",
  approved: "Approved proposal", restored: "Restored draft", definition: "Product Type Definition",
};

function AuditPanel({ result, existing, stale }: { result: Result; existing: Result | null; stale: boolean }) {
  const [showExisting, setShowExisting] = useState(false);
  const original = showExisting && existing;
  if (original) result = original;
  if (original) stale = false;
  return <section className="panel state-panel listing-audit" aria-label="Listing audit">
    <div className="listing-panel-head">
      <span className="listing-icon"><ScanLine size={20} aria-hidden="true" /></span>
      <div><h2>Listing audit</h2><p>SellerPilot proprietary assessment</p></div>
      <strong className="listing-score">{stale || result.audit.score === null ? "—" : result.audit.score}<small> / 100</small></strong>
    </div>
    {existing && <div className="listing-tabs" role="group" aria-label="Listing audit comparison">
      <button type="button" aria-pressed={!original} onClick={() => setShowExisting(false)}>Proposed</button>
      <button type="button" aria-pressed={!!original} onClick={() => setShowExisting(true)}>Existing</button>
    </div>}
    {stale ? <p>Run audit to refresh the findings for your edits.</p> : <>
      <dl className="listing-scores">
        {Object.entries(result.audit.dimensions).map(([name, value]) => <div key={name}>
          <dt>{name}</dt><dd>{value}</dd><dd className="listing-progress"><progress aria-label={name} value={value} max={100} /></dd>
        </div>)}
      </dl>
      <h3>Improvement recommendations</h3>
      {result.audit.findings.length ? <ul className="listing-findings">{result.audit.findings.map((finding, index) =>
        <li key={index}><strong className={finding.level === "block" ? "listing-block" : ""}>
          {finding.level === "block" ? "Blocking" : "Review"} · {finding.dimension}</strong>
          <span>{finding.message}</span></li>)}</ul> : <p>No findings from the current local checks.</p>}
      {result.audit.coverage.length > 0 && <ul className="listing-chips" aria-label="Keyword coverage">
        {result.audit.coverage.map((item) => <li key={item.term}>{item.term} · {item.present ? "covered" : "review"}</li>)}
      </ul>}
      <div className="listing-definition">
        <h3>Product Type Definition</h3><p><strong>{result.official.state}</strong> · {result.official.message}</p>
        {result.official.errors.length > 0 && <ul>{result.official.errors.map((error, index) => <li key={index}>{error}</li>)}</ul>}
      </div>
    </>}
  </section>;
}

function SourceImport({ label, help, onImport, busy }: {
  label: string; help: string; onImport: (text: string) => Promise<void>; busy: boolean;
}) {
  const [text, setText] = useState("");
  const [fileError, setFileError] = useState("");
  return <div className="listing-source">
    <label className="profit-field">{label} JSON file
      <input type="file" accept=".json,application/json" disabled={busy} onChange={async (event) => {
        const file = event.currentTarget.files?.[0];
        setFileError("");
        if (file && file.size <= 650_000) {
          try { setText(new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(await file.arrayBuffer())); }
          catch { setFileError("Use a UTF-8 JSON file."); }
        } else if (file) setFileError("Use a JSON file up to 650 KB.");
      }} />
    </label>
    <label className="profit-field">{label} JSON<textarea value={text} rows={3} maxLength={650000} disabled={busy}
      onChange={(event) => setText(event.target.value)} spellCheck={false} /></label>
    <p>{help}</p>
    {fileError && <p role="alert">{fileError}</p>}
    <Button variant="outline" disabled={busy || !text.trim()} onClick={async () => { await onImport(text); }}>
      <FileJson size={15} /> Import {label.toLowerCase()}
    </Button>
  </div>;
}

function ProductEditor({ product, aiEnabled }: { product: Product; aiEnabled: boolean }) {
  const [data, setData] = useState<Workspace>();
  const [copy, setCopy] = useState<Editable>();
  const [facts, setFacts] = useState<Facts>();
  const [limits, setLimits] = useState<Limits>();
  const [result, setResult] = useState<Result>();
  const [stale, setStale] = useState(false);
  const [approved, setApproved] = useState(false);
  const [tab, setTab] = useState<keyof typeof tabs>("copy");
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const path = "/" + product.id;

  function apply(next: Workspace, preserve?: Editable) {
    setData(next);
    setFacts(next.facts);
    setLimits(next.limits);
    setCopy(preserve ?? editable(next.proposed));
    setResult(next);
    setStale(!!preserve && JSON.stringify(preserve) !== JSON.stringify(editable(next.proposed)));
    setApproved(false);
  }

  useEffect(() => {
    const controller = new AbortController();
    api<Workspace>(path, "GET", undefined, controller.signal).then((next) => apply(next)).catch((failure: Error) => {
      if (failure.name !== "AbortError") setError(failure.message);
    });
    return () => controller.abort();
  }, [path]);

  function work(fn: () => Promise<void>) {
    setError("");
    setStatus("");
    setBusy(true);
    return fn().catch((failure: Error) => setError(failure.message)).finally(() => setBusy(false));
  }

  if (!data || !copy || !facts || !limits || !result) return <section className="panel state-panel">
    {error ? <><p role="alert">{error}</p><Button onClick={() => work(async () => apply(await api<Workspace>(path)))} disabled={busy}>
      Retry product</Button></> : <p role="status">Loading listing workspace…</p>}
  </section>;

  const dirty = JSON.stringify(copy) !== JSON.stringify(editable(data.proposed));
  const inputsDirty = JSON.stringify(facts) !== JSON.stringify(data.facts) || JSON.stringify(limits) !== JSON.stringify(data.limits);
  const revision = data.revision;
  const existing = editable(data.current);
  const post = (type: string, payload: object, method = "POST") => api(path + "/" + type, method, { revision, ...payload });
  const refresh = async (preserve?: Editable) => apply(await api<Workspace>(path), preserve);
  const chosenFields: Field[] = tab === "copy" ? ["title", "bullets", "description", "search_terms", "placement"] :
    ["a_plus", "faq", "creative"];
  const readyForApproval = !!data.proposed_version && !data.proposal && !dirty && !inputsDirty && !stale &&
    !result.audit.blocking && result.official.state !== "failed";

  return <>
    <section className="panel state-panel listing-setup">
      <div className="listing-panel-head">
        <span className="listing-icon"><ShieldCheck size={20} aria-hidden="true" /></span>
        <div><h2>{product.title ?? product.sku}</h2><p>{product.sku}{product.asin ? " · " + product.asin : ""} · Amazon India</p></div>
        <span className="data-chip">{data.facts_ready ? "Facts recorded" : "Facts required"}</span>
      </div>
      <details className="listing-details" open={data.facts_ready ? undefined : true}>
        <summary>Verified product facts and local content limits</summary>
        <p>Use the product label, approved specification or other business record. Confirm composition, ingredients and net weight before drafting. Limits below are your local editorial settings.</p>
        <fieldset disabled={busy} className="listing-form">
          {Object.entries(factLabels).map(([key, label]) => <label key={key} className="profit-field">{label}
            <input value={facts[key as keyof typeof factLabels]} maxLength={key === "product_type" ? 80 : 180}
              placeholder={key === "net_weight" ? "e.g. 100 g" : key === "evidence" ? "e.g. Approved pack label, rev. 2" : undefined}
              onChange={(event) => setFacts({ ...facts, [key]: event.target.value })} />
          </label>)}
          <label className="profit-field">Listing language<select value={facts.locale} onChange={(event) => setFacts({ ...facts, locale: event.target.value })}>
            <option value="en_IN">English (India)</option><option value="en_GB">English (UK)</option><option value="en_US">English (US)</option>
          </select></label>
          <label className="profit-field listing-wide">Verified keyword phrases, one per line
            <textarea rows={3} defaultValue={facts.keywords.join("\n")} key={data.revision + "-keywords"}
              onChange={(event) => setFacts({ ...facts, keywords: lines(event.target.value) })} /></label>
          {Object.entries(limitLabels).map(([key, label]) => {
            const name = key as keyof typeof limitLabels;
            const [min, max] = limitsRange[name];
            return <label key={key} className="profit-field">{label}<input type="number" min={min} max={max}
              value={limits[name]} onChange={(event) => setLimits({ ...limits, [name]: Number(event.target.value) })} /></label>;
          })}
          <label className="profit-field listing-wide">Additional prohibited phrases, one per line
            <textarea rows={2} defaultValue={limits.prohibited_phrases.join("\n")} key={data.revision + "-phrases"}
              onChange={(event) => setLimits({ ...limits, prohibited_phrases: lines(event.target.value) })} /></label>
        </fieldset>
        <Button variant="outline" disabled={busy || !inputsDirty} onClick={() => work(async () => {
          await post("settings", { facts, limits }, "PUT"); await refresh(copy); setStatus("Verified inputs and local limits saved.");
        })}>Save facts and limits</Button>
      </details>
      <details className="listing-details">
        <summary>Import existing copy or a Product Type Definition</summary>
        <div className="listing-sources">
          <SourceImport key={product.id + "-existing"} label="Existing listing" busy={busy || inputsDirty}
            help="Use an authorized Listings Items response or a JSON object with title, bullets, description and search_terms."
            onImport={(document) => work(async () => { await post("import", { document }); await refresh(copy); setStatus("Existing listing imported."); })} />
          <SourceImport key={product.id + "-definition"} label="Product Type Definition" busy={busy || inputsDirty}
            help="Import a downloaded enforced definition bundle with its schema embedded. The product type, locale and marketplace must match."
            onImport={(document) => work(async () => { await post("definition", { document }); await refresh(copy); setStatus("Product Type Definition loaded."); })} />
        </div>
      </details>
    </section>

    <section className="panel state-panel listing-toolbar" aria-label="Listing draft tools">
      <div className="listing-tabs" role="group" aria-label="Listing workspace views">
        {Object.entries(tabs).map(([key, label]) => <button type="button" key={key} aria-pressed={tab === key}
          onClick={() => setTab(key as keyof typeof tabs)}>{label}</button>)}
      </div>
      <div className="listing-actions">
        <Button disabled={busy || inputsDirty || !data.facts_ready || dirty} onClick={() => work(async () => {
          const generated = await api<Result & { proposed: Copy; source: string }>(path + "/generate", "POST", { revision, use_ai: aiEnabled });
          setCopy(editable(generated.proposed)); setResult(generated); setStale(false); setApproved(false);
          setTab("copy"); setStatus("Draft generated with " + generated.source + ".");
        })}><Sparkles size={15} /> Generate draft</Button>
        <Button variant="outline" disabled={busy || inputsDirty} onClick={() => work(async () => {
          setResult(await api<Result>(path + "/audit", "POST", { revision, content: payloadCopy(copy) }));
          setStale(false); setStatus("Listing audit updated.");
        })}><ScanLine size={15} /> Run audit</Button>
        <Button variant="outline" disabled={busy || inputsDirty || !dirty} onClick={() => work(async () => {
          await post("draft", { content: payloadCopy(copy) }, "PUT"); await refresh(); setStatus("Draft saved.");
        })}>Save draft</Button>
        {dirty && <Button variant="outline" disabled={busy} onClick={() => {
          setCopy(editable(data.proposed)); setResult(data); setStale(false); setApproved(false); setStatus("Unsaved copy discarded.");
        }}>Discard unsaved copy</Button>}
      </div>
      {inputsDirty && <p>Save your product inputs before running tools.</p>}
      {!data.facts_ready && <p>Save the verified fact sheet to enable generation.</p>}
      {dirty && <p>Save or discard your current edits before generating another draft.</p>}
      {busy && <p role="status">Working on your listing…</p>}
      {status && <p role="status">{status}</p>}
      {error && <div><p role="alert">{error}</p>
        <Button variant="outline" disabled={busy} onClick={() => work(async () => { await refresh(copy); setStatus("Workspace refreshed."); })}>Refresh workspace</Button>
      </div>}
    </section>

    {tab === "history" ? <section className="panel state-panel">
      <div className="listing-panel-head"><span className="listing-icon"><History size={20} aria-hidden="true" /></span>
        <div><h2>Version history</h2><p>Restoration creates a draft and keeps the original records.</p></div></div>
      {data.history.length ? <div className="table-scroll" role="region" aria-label="Listing versions" tabIndex={0}>
        <table><thead><tr><th>Version</th><th>Source</th><th>Recorded in IST</th><th>Actions</th></tr></thead>
          <tbody>{data.history.map((item) => <tr key={item.version}>
            <th scope="row">v{item.version} · {labelForKind[item.kind] ?? item.kind}</th>
            <td>{item.source ?? "Existing listing"}{item.parent ? " · from v" + item.parent : ""}</td>
            <td>{new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata" }).format(new Date(item.created_at.endsWith("Z") || /[+-]\d\d:\d\d$/.test(item.created_at) ? item.created_at : item.created_at + "Z"))}</td>
            <td><div className="listing-history-actions">
              {item.digest && <a className="button button-outline" href={base + path + "/versions/" + item.version + "/source"}>Download source v{item.version}</a>}
              {!["settings", "definition"].includes(item.kind) && <Button variant="outline" disabled={busy || dirty || inputsDirty}
                onClick={() => work(async () => { await post("restore/" + item.version, {}); await refresh(); setTab("copy"); setStatus("Version restored as a new draft."); })}>Restore v{item.version}</Button>}
            </div></td>
          </tr>)}</tbody></table>
      </div> : <p>Saved drafts, imports and approvals appear here.</p>}
    </section> : <div className="listing-workbench">
      <section className="panel state-panel listing-editor" aria-label="Side-by-side listing editor">
        <div className="listing-compare-heading"><div><h2>Existing copy</h2><p>{data.current_version ? "Imported version " + data.current_version : "No listing imported"}</p></div>
          <div><h2>Proposed copy</h2><p>{dirty ? "Unsaved edits" : data.proposed_version ? "Version " + data.proposed_version : "Draft workspace"}</p></div>
        </div>
        {chosenFields.map((key) => <div className="listing-copy-row" key={key}>
          <div className="listing-existing">
            <h3>{fields[key]}</h3><p>{existing[key] || "—"}</p>
          </div>
          <label className="profit-field">{fields[key]}<textarea rows={key === "title" ? 2 : 4} value={copy[key]} disabled={busy}
            onChange={(event) => { setCopy({ ...copy, [key]: event.target.value }); setStale(true); setApproved(false); }} />
            {key === "search_terms" && <span>{new TextEncoder().encode(copy[key]).length} UTF-8 bytes</span>}
          </label>
        </div>)}
      </section>
      <AuditPanel result={result} stale={stale} existing={data.current_audit ? { audit: data.current_audit,
        official: data.current_official ?? { state: "unavailable", errors: [], message: "The existing copy has no Listings Items attribute snapshot." } } : null} />
    </div>}

    <section className="panel state-panel listing-approval">
      <div className="listing-panel-head"><span className="listing-icon"><ClipboardCheck size={20} aria-hidden="true" /></span>
        <div><h2>Review and approve</h2><p>Approval creates an SP-API proposal locally. Amazon publishing is unconnected.</p></div>
      </div>
      {data.proposal && !dirty ? <>
        {data.proposal.status === "stale_local_proposal" ? <p>Records changed since approval. Reopen the proposal and review it again.</p> :
          <p>Approved local proposal · SP-API unconnected</p>}
        <Button variant="outline" disabled={busy || inputsDirty} onClick={() => work(async () => {
          await post("restore/" + data.proposed_version, {}); await refresh(); setTab("copy"); setStatus("Proposal reopened as a new draft.");
        })}>Reopen as draft</Button>
        {data.proposal.request_preview && <details className="listing-details"><summary>View SP-API request preview</summary>
          <pre>{JSON.stringify(data.proposal.request_preview, null, 2)}</pre></details>}
      </> : <>
        {!readyForApproval && <p>Save the current draft and resolve blocking findings to enable approval.</p>}
        <label className="listing-confirm"><input type="checkbox" checked={approved} disabled={busy || !readyForApproval}
          onChange={(event) => setApproved(event.target.checked)} />I checked the proposed copy against the verified product records.</label>
        <Button disabled={busy || !approved || !readyForApproval} onClick={() => work(async () => {
          await post("approve", { version: data.proposed_version, confirmed_facts: true });
          await refresh(); setStatus("Listing proposal approved and saved locally.");
        })}>Approve local proposal</Button>
      </>}
    </section>
  </>;
}

export function ListingBuilder() {
  const [catalog, setCatalog] = useState<Catalog>();
  const [product, setProduct] = useState<Product>();
  const [query, setQuery] = useState("");
  const [sku, setSku] = useState("");
  const [asin, setAsin] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(() => {
      api<Catalog>("?q=" + encodeURIComponent(query.trim()), "GET", undefined, controller.signal)
        .then((data) => { setCatalog(data); setError(""); })
        .catch((failure: Error) => { if (failure.name !== "AbortError") setError(failure.message); });
    }, query ? 250 : 0);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [query, reload]);

  return <div className="listing-layout">
    <section className="panel state-panel listing-hero">
      <div className="listing-panel-head"><span className="listing-icon"><Sparkles size={22} aria-hidden="true" /></span>
        <div><h2>Listing workspace</h2><p>Draft from your product facts, compare copy, and review changes before approval.</p></div>
        {catalog && <span className="data-chip">{catalog.mode === "demo" ? "Demo mode" : "Manual mode"}</span>}
      </div>
      {catalog && <div className="listing-selector">
        <label className="profit-field"><span><Search size={14} aria-hidden="true" /> Find by SKU or ASIN</span>
          <input value={query} maxLength={80} onChange={(event) => setQuery(event.target.value)} placeholder="Search catalog" /></label>
        <label className="profit-field">Product<select value={product?.id ?? ""} onChange={(event) => {
          setProduct(catalog.products.find((item) => item.id === Number(event.target.value)));
        }}><option value="">Choose a product</option>
          {product && !catalog.products.some((item) => item.id === product.id) && <option value={product.id}>{product.sku}</option>}
          {catalog.products.map((item) => <option key={item.id} value={item.id}>{item.sku}{item.asin ? " · " + item.asin : ""}</option>)}
        </select></label>
      </div>}
      {catalog && <p>{catalog.ollama_enabled ? "Local Ollama requested · templates available if the model is offline" : "Verified-facts drafting templates · local Ollama optional"}</p>}
      {!catalog && !error && <p role="status">Loading catalog…</p>}
      {error && <><p role="alert">{error}</p><Button variant="outline" onClick={() => setReload(reload + 1)}>Retry catalog</Button></>}
      {catalog && !catalog.products.length && <p>No matching SKUs. {catalog.mode === "manual" && <Link href="/imports">Open Import Centre</Link>}</p>}
      {catalog?.mode === "manual" && <details className="listing-details">
        <summary>Register an existing seller SKU</summary>
        <div className="listing-selector">
          <label className="profit-field">Seller SKU<input value={sku} maxLength={80} onChange={(event) => setSku(event.target.value)} /></label>
          <label className="profit-field">Owned ASIN (optional)<input value={asin} maxLength={10} onChange={(event) => setAsin(event.target.value.toUpperCase())} /></label>
        </div>
        <Button variant="outline" disabled={!sku.trim() || busy} onClick={async () => {
          setBusy(true); setError("");
          try {
            const created = await api<Product>("/products", "POST", { sku: sku.trim(), asin });
            setProduct(created); setSku(""); setAsin(""); setReload(reload + 1);
          } catch (failure) {
            setError((failure as Error).message);
          } finally {
            setBusy(false);
          }
        }}>Register SKU</Button>
      </details>}
    </section>
    {catalog && product && <ProductEditor key={product.id} product={product} aiEnabled={catalog.ollama_enabled} />}
  </div>;
}
