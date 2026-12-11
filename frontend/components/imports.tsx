"use client";

import { useCallback, useEffect, useRef, useState, type ChangeEvent, type DragEvent } from "react";
import { CheckCircle2, CloudUpload, FileSpreadsheet, History, LockKeyhole, RotateCcw, TriangleAlert } from "lucide-react";
import { localGet } from "@/lib/api";
import { istTime, shortDate } from "@/lib/format";
import { Button } from "./ui/button";
import { useShell } from "./shell";
import "./imports.css";

type Field = { id: string; label: string; kind: string };
type Report = { id: string; label: string; default_channel: string | null; required_groups: string[][]; fields: Field[] };
type Catalog = { maximum_bytes: number; reports: Report[] };
type Issue = { row_no: number | null; field: string | null; message: string };
type Options = {
  kind: string;
  sheet?: string;
  header_row: number;
  mapping: Record<string, number | null>;
  date_format: "dmy" | "mdy";
  fixed_start?: string;
  fixed_end?: string;
  attribution_days?: number;
  attribution_basis?: string;
  ad_type?: string;
  profile?: string;
};
type Preview = {
  headers: string[]; sheets: string[]; sheet: string | null; mapping: Options["mapping"];
  rows: { row_no: number; cells: unknown[] }[]; row_count: number; valid_rows: number;
  date_start: string | null; date_end: string | null; duplicate_of: number | null; error_count: number;
  issues: Issue[]; unavailable_fields: string[]; partial_fields: Record<string, number>; reported_periods: number;
};
type Job = {
  id: number; kind: string; filename: string; sha256: string; status: string; row_count: number;
  created_at: string; rolled_back_at: string | null; coverage_start: string | null; coverage_end: string | null;
};
type Detail = Job & { options: Options & { error_count: number; projected_rows: number; headers: string[]; reported_periods?: number }; issues: Issue[] };
const initial: Options = { kind: "sp_search_terms", header_row: 1, mapping: {}, date_format: "dmy" };
const PAGE_SIZE = 15;
const endpoint = "/local-api/api/v1/imports";

function coverage(start: string | null, end: string | null) {
  if (!start || !end) return "Undated";
  if (start === end) return shortDate(start) + " " + start.slice(0, 4);
  const first = shortDate(start) + (start.slice(0, 4) === end.slice(0, 4) ? "" : " " + start.slice(0, 4));
  return first + " – " + shortDate(end) + " " + end.slice(0, 4);
}

async function write<T>(path: string, body?: FormData) {
  const result = await fetch(endpoint + path, { method: "POST", headers: { "X-SellerPilot-Import": "1" }, body });
  const payload = await result.json().catch(() => null);
  if (!result.ok) {
    const detail = payload?.detail;
    throw new Error(typeof detail === "string" ? detail : detail?.message ?? "The local import request failed.");
  }
  return payload as T;
}

function IssueList({ issues, total }: { issues: Issue[]; total: number }) {
  if (!total) return null;
  return <div className="import-issues"><strong><TriangleAlert size={16} /> {total} validation {total === 1 ? "issue" : "issues"}</strong>
    <ul>{issues.slice(0, 25).map((issue, index) => <li key={index}>
      {issue.row_no !== null ? "Row " + issue.row_no + " · " : ""}{issue.field ? issue.field + " · " : ""}{issue.message}
    </li>)}</ul>{total > 25 && <small>Showing the first 25 issues.</small>}</div>;
}

function ReportPreview({ preview, report, options, changeMapping }: {
  preview: Preview; report: Report; options: Options; changeMapping: (key: string, value: number | null) => void;
}) {
  const missingLabels = preview.unavailable_fields.map((key) => report.fields.find((field) => field.id === key)?.label ?? key);
  const partialLabels = Object.entries(preview.partial_fields).map(([key, rows]) =>
    (report.fields.find((field) => field.id === key)?.label ?? key) + " (" + rows + " rows)");
  const groupNames = report.required_groups.map((group) => group.map(
    (key) => report.fields.find((field) => field.id === key)?.label ?? key
  ).join(" or "));
  return <>
    <div className="import-summary" aria-label="Report coverage"><span><strong>{preview.row_count}</strong> source rows</span>
      <span><strong>{preview.valid_rows}</strong> valid rows</span><span>{coverage(preview.date_start, preview.date_end)}</span>
      {preview.reported_periods > 0 && <span>{preview.reported_periods} reported {preview.reported_periods === 1 ? "period" : "periods"}</span>}
      {preview.sheet && <span>Worksheet {preview.sheet}</span>}</div>
    {preview.duplicate_of !== null && <p className="import-message risk-text" role="status">Already committed as import #{preview.duplicate_of}. Roll back that job before importing a replacement.</p>}
    {missingLabels.length > 0 && <p className="import-message muted"><strong>Unavailable metrics</strong> · {missingLabels.join(", ")}</p>}
    {partialLabels.length > 0 && <p className="import-message muted"><strong>Partially reported metrics</strong> · {partialLabels.join(", ")}</p>}
    <IssueList issues={preview.issues} total={preview.error_count} />
    {preview.headers.length > 0 && <><details className="import-details" open><summary>Column mapping</summary>
      <p className="dialog-copy">Required groups · {groupNames.join(" · ")}. A blank mapping leaves the value unavailable.</p>
      <div className="import-grid mapping-grid">{report.fields.map((field) => <div className="import-field" key={field.id}>
        <label htmlFor={"map-" + field.id}>{field.label}</label>
        <select id={"map-" + field.id} value={options.mapping[field.id] ?? ""} onChange={(e) => changeMapping(field.id, e.target.value === "" ? null : Number(e.target.value))}>
          <option value="">Unavailable / unmapped</option>
          {preview.headers.map((header, index) => <option key={index} value={index}>{index + 1}. {header || "Unnamed column"}</option>)}
        </select>
      </div>)}</div>
    </details>
    <details className="import-details" open><summary>Source preview</summary>
      <div className="table-scroll" tabIndex={0} role="region" aria-label="Report source preview">
        <table><thead><tr><th scope="col">Row</th>{preview.headers.map((header, index) => <th scope="col" key={index}>{header || "Column " + (index + 1)}</th>)}</tr></thead>
          <tbody>{preview.rows.map(({ row_no, cells }) => <tr key={row_no}><th scope="row">{row_no}</th>
            {preview.headers.map((_, index) => <td key={index}>{cells[index] == null ? "—" : String(cells[index]).slice(0, 160)}</td>)}</tr>)}</tbody>
        </table>
      </div>
    </details></>}
  </>;
}

function ImportHistory({ revision, catalog, refresh }: { revision: number; catalog: Catalog | undefined; refresh: () => void }) {
  const [offset, setOffset] = useState(0);
  const [jobs, setJobs] = useState<Job[]>();
  const [detail, setDetail] = useState<Detail>();
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const savedReport = catalog?.reports.find((item) => item.id === detail?.kind);
  const detailRequest = useRef<AbortController>(null);

  useEffect(() => {
    const controller = new AbortController();
    localGet<{ jobs: Job[] }>("api/v1/imports?limit=" + (PAGE_SIZE + 1) + "&offset=" + offset, controller.signal)
      .then(({ jobs }) => { if (!controller.signal.aborted) setJobs(jobs); })
      .catch((err: Error) => { if (!controller.signal.aborted) setError(err.message); });
    return () => controller.abort();
  }, [offset, revision]);

  useEffect(() => () => detailRequest.current?.abort(), []);

  const load = useCallback((id: number) => {
    detailRequest.current?.abort();
    const controller = new AbortController();
    detailRequest.current = controller;
    setConfirm(false);
    localGet<Detail>("api/v1/imports/" + id, controller.signal)
      .then((value) => { if (!controller.signal.aborted) setDetail(value); })
      .catch((err: Error) => { if (!controller.signal.aborted) setError(err.message); });
  }, []);

  async function rollback() {
    if (!detail) return;
    setBusy(true);
    setError("");
    try {
      await write("/" + detail.id + "/rollback");
      load(detail.id);
      refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Rollback failed.");
    } finally { setBusy(false); }
  }

  return <section className="panel import-panel" aria-label="Import history">
    <div className="panel-heading"><div><h2>Import history</h2><p>Manual workspace · original files and validation outcomes</p></div><History size={19} className="muted" /></div>
    <div className="import-content">
      {error && <p className="risk-text" role="alert">{error} <Button variant="outline" onClick={() => { setError(""); refresh(); }}>Retry history</Button></p>}
      {jobs === undefined && !error && <p role="status">Loading import history…</p>}
      {jobs?.length === 0 && <p className="muted">No reports have been committed or rejected in this workspace.</p>}
      {jobs && jobs.length > 0 && <div className="table-scroll" role="region" aria-label="Imported reports" tabIndex={0}>
        <table><thead><tr>{["File", "Status", "Coverage", "Rows", "Imported"].map((column) => <th key={column} scope="col">{column}</th>)}</tr></thead>
          <tbody>{jobs.slice(0, PAGE_SIZE).map((job) => <tr key={job.id}><td>
            <button className="import-link" type="button" onClick={() => { setError(""); load(job.id); }}>{job.filename}</button>
            <small className="import-job-kind">{catalog?.reports.find((r) => r.id === job.kind)?.label ?? job.kind}</small>
          </td><td><span className={"data-chip import-" + job.status}>{job.status.replaceAll("_", " ")}</span></td>
            <td>{coverage(job.coverage_start, job.coverage_end)}</td><td>{job.row_count}</td><td>{istTime(job.created_at)}</td></tr>)}</tbody>
        </table>
      </div>}
      {jobs && (offset > 0 || jobs.length > PAGE_SIZE) && <div className="dialog-actions">
        <Button variant="outline" disabled={offset === 0} onClick={() => setOffset(offset - PAGE_SIZE)}>Previous page</Button>
        <Button variant="outline" disabled={jobs.length <= PAGE_SIZE} onClick={() => setOffset(offset + PAGE_SIZE)}>Next page</Button>
      </div>}
      {detail && <section className="import-job-detail" aria-label={"Import " + detail.id + " details"}>
        <h3>Import #{detail.id} · {detail.filename}</h3>
        <p>{detail.status.replaceAll("_", " ")} · {detail.options.projected_rows} originally projected rows</p>
        {Boolean(detail.options.reported_periods) && <p className="muted">{detail.options.reported_periods} distinct reporting periods in source rows</p>}
        {detail.rolled_back_at && <p className="muted">Rolled back {istTime(detail.rolled_back_at)}</p>}
        <p className="muted">SHA-256 <code>{detail.sha256}</code></p>
        <details className="import-details"><summary>Saved column mapping</summary>
          {detail.options.sheet && <p>Worksheet {detail.options.sheet} · header row {detail.options.header_row}</p>}
          <dl className="details-list">{Object.entries(detail.options.mapping).filter((entry): entry is [string, number] => entry[1] !== null).map(([key, index]) =>
            <div key={key}><dt>{savedReport?.fields.find((field) => field.id === key)?.label ?? key}</dt>
              <dd>Column {index + 1} · {detail.options.headers[index] || "Unnamed column"}</dd></div>)}</dl>
        </details>
        <IssueList issues={detail.issues} total={detail.options.error_count} />
        <div className="dialog-actions">
          <a className="button button-outline" href={endpoint + "/" + detail.id + "/original"} download>Download original</a>
          {detail.status === "committed" && !confirm && <Button variant="outline" onClick={() => setConfirm(true)}><RotateCcw size={14} /> Roll back import</Button>}
          {confirm && <><p className="risk-text">Remove active facts for this file? Its original and audit history will be retained.</p>
            <Button disabled={busy} onClick={rollback}>Confirm rollback</Button>
            <Button variant="outline" disabled={busy} onClick={() => setConfirm(false)}>Cancel</Button></>}
        </div>
      </section>}
    </div>
  </section>;
}

export function ImportCentre() {
  const { data, loading, error: connectionError, refresh } = useShell();
  const mode = data?.current.mode;
  const [catalog, setCatalog] = useState<Catalog>();
  const [catalogAttempt, setCatalogAttempt] = useState(0);
  const [options, setOptions] = useState<Options>(initial);
  const [file, setFile] = useState<File>();
  const [preview, setPreview] = useState<Preview>();
  const [fresh, setFresh] = useState(false);
  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [catalogError, setCatalogError] = useState("");
  const [history, setHistory] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const report = catalog?.reports.find((item) => item.id === options.kind);
  const advertising = report?.fields.some((field) => field.id === "ad_type");
  const attribution = report?.fields.some((field) => field.id === "ad_sales");

  useEffect(() => {
    if (mode !== "manual") return;
    const controller = new AbortController();
    localGet<Catalog>("api/v1/imports/types", controller.signal).then((value) => {
      if (!controller.signal.aborted) setCatalog(value);
    }).catch((err: Error) => { if (!controller.signal.aborted) setCatalogError(err.message); });
    return () => controller.abort();
  }, [mode, catalogAttempt]);

  function option(patch: Partial<Options>, clearPreview = false) {
    setOptions((current) => ({ ...current, ...patch }));
    setFresh(false);
    setMessage("");
    if (clearPreview) setPreview(undefined);
  }

  function select(candidate: File | undefined) {
    setError("");
    setMessage("");
    if (candidate && !/\.(csv|tsv|txt|xlsx)$/i.test(candidate.name)) { setError("Choose a CSV, TSV, text report, or XLSX workbook."); return; }
    if (candidate && candidate.size > (catalog?.maximum_bytes ?? 8_388_608)) { setError("Maximum file size is 8 MiB."); return; }
    setFile(candidate);
    setOptions((current) => ({ ...current, sheet: undefined, mapping: {} }));
    setPreview(undefined);
    setFresh(false);
  }

  function onDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragging(false);
    if (busy) return;
    if (event.dataTransfer.files.length !== 1) { setError("Drop one report at a time."); return; }
    select(event.dataTransfer.files[0]);
  }

  function updateHistory() {
    setHistory((value) => value + 1);
    refresh();
  }

  async function submit(path: "/preview" | "/commit") {
    if (!file || !report) return;
    setBusy(true);
    setError("");
    setMessage("");
    if (path === "/preview") setFresh(false);
    const body = new FormData();
    body.set("file", file);
    body.set("options", JSON.stringify(options));
    try {
      if (path === "/preview") {
        const result = await write<Preview>(path, body);
        setPreview(result);
        setOptions((current) => ({ ...current, mapping: result.mapping, sheet: result.sheet ?? undefined }));
        setFresh(true);
      } else {
        const result = await write<{ id: number; status: string; projected_rows: number }>(path, body);
        setMessage(result.status === "committed"
          ? "Import #" + result.id + " committed · " + result.projected_rows + " rows."
          : "Import #" + result.id + " rejected. Open its history entry for validation details.");
        setFresh(false);
        updateHistory();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "The local import request failed.");
    } finally { setBusy(false); }
  }

  if (!mode && loading) return <div className="panel state-panel" role="status">Checking the operating mode…</div>;
  if (mode !== "manual") return <section className="panel state-panel">
    <span className="state-icon"><LockKeyhole size={22} /></span><h2>Manual mode required</h2>
    <p>Set <code>SELLERPILOT_MODE=manual</code> in <code>.env</code> and restart the local API to import owner reports for Bold &amp; Brew.</p>
    {connectionError && <Button variant="outline" onClick={refresh}>Retry connection</Button>}
  </section>;
  if (!catalog && !catalogError) return <div className="panel state-panel" role="status">Loading report templates…</div>;

  return <>
    <section className="panel import-panel" aria-label="New report import">
      <div className="panel-heading"><div><h2>New report import</h2><p>One file or worksheet at a time · Amazon India · INR</p></div><FileSpreadsheet size={20} className="muted" /></div>
      <div className="import-content">
        {catalogError && <div className="import-message risk-text" role="alert">{catalogError}
          <Button variant="outline" onClick={() => { setCatalogError(""); setCatalogAttempt(catalogAttempt + 1); }}>Retry templates</Button></div>}
        <fieldset disabled={busy || !catalog}>
          <legend className="sr-only">Report options</legend>
          <div className="import-grid">
            <label>Report type<select value={options.kind} onChange={(event) => option({
              kind: event.target.value, mapping: {}, ad_type: undefined, attribution_days: undefined,
              attribution_basis: undefined, fixed_start: undefined, fixed_end: undefined,
            }, true)}>{catalog?.reports.map((item) => <option value={item.id} key={item.id}>{item.label}</option>)}</select></label>
            <label>Header row<input type="number" min={1} max={50} value={options.header_row} onChange={(event) =>
              option({ header_row: Number(event.target.value), mapping: {} })} /></label>
            {preview?.sheets.length ? <label>Worksheet<select value={options.sheet ?? ""} onChange={(event) =>
              option({ sheet: event.target.value, mapping: {} })}>{preview.sheets.map((sheet) => <option value={sheet} key={sheet}>{sheet}</option>)}</select></label> : null}
            <label>Numeric date convention<select value={options.date_format} onChange={(event) =>
              option({ date_format: event.target.value as Options["date_format"] })}><option value="dmy">Day / month / year</option><option value="mdy">Month / day / year</option></select></label>
            <label>Fallback start or snapshot date<input type="date" value={options.fixed_start ?? ""} onChange={(event) =>
              option({ fixed_start: event.target.value || undefined })} /></label>
            {report?.fields.some((field) => field.id === "end_day") && <label>Fallback end date<input type="date" value={options.fixed_end ?? ""} onChange={(event) =>
              option({ fixed_end: event.target.value || undefined })} /></label>}
            {advertising && !report?.default_channel && <label>Ad channel when absent<select value={options.ad_type ?? ""} onChange={(event) =>
              option({ ad_type: event.target.value || undefined })}><option value="">Use source column</option><option value="SP">Sponsored Products</option><option value="SB">Sponsored Brands</option><option value="SD">Display</option></select></label>}
            {advertising && <label>Profile when absent<input value={options.profile ?? ""} maxLength={180} placeholder="Optional account profile key"
              onChange={(event) => option({ profile: event.target.value || undefined })} /></label>}
            {attribution && <>
              <label>Attribution window (days)<input type="number" min={1} max={30} placeholder="From source report" value={options.attribution_days ?? ""}
                onChange={(event) => option({ attribution_days: event.target.value ? Number(event.target.value) : undefined, mapping: {} })} /></label>
              <label>Attribution basis<select value={options.attribution_basis ?? "unspecified"} onChange={(event) =>
                option({ attribution_basis: event.target.value })}><option value="unspecified">Unspecified</option><option value="click">Click</option><option value="view">View</option><option value="mixed">Click and view</option></select></label>
            </>}
          </div>
          <div className={"import-drop " + (dragging ? "import-dragging" : "")} onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
            onDragLeave={() => setDragging(false)} onDrop={onDrop}>
            <CloudUpload size={26} /><div><strong>{file ? file.name : "Drop a report here"}</strong>
              <p>{file ? (file.size / 1024).toFixed(1) + " KiB · Ready for preview" : "CSV, TSV or XLSX · up to 8 MiB"}</p></div>
            <input ref={input} className="sr-only" tabIndex={-1} type="file" aria-label="Report file" accept=".csv,.xlsx,.tsv,.txt" onChange={(event: ChangeEvent<HTMLInputElement>) => {
              select(event.target.files?.[0]);
              event.target.value = "";
            }} />
            <Button type="button" variant="outline" onClick={() => input.current?.click()}>{file ? "Replace file" : "Choose file"}</Button>
          </div>
          {preview && report && <ReportPreview preview={preview} report={report} options={options} changeMapping={(key, value) =>
            option({ mapping: { ...options.mapping, [key]: value } })} />}
          <div className="dialog-actions">
            <Button type="button" variant="outline" disabled={!file} onClick={() => submit("/preview")}>{preview ? "Validate mapping" : "Preview report"}</Button>
            <Button type="button" disabled={!fresh || !preview || !!preview.error_count || preview.duplicate_of !== null}
              onClick={() => submit("/commit")}><CheckCircle2 size={15} /> Commit import</Button>
          </div>
        </fieldset>
        {busy && <p role="status" className="import-message">Processing report…</p>}
        {preview && !fresh && !busy && !message && <p className="import-message muted">Validate the current mapping and options before committing.</p>}
        {error && <p role="alert" className="import-message risk-text">{error}</p>}
        {message && <p role="status" className="import-message">{message}</p>}
      </div>
    </section>
    <ImportHistory revision={history} catalog={catalog} refresh={updateHistory} />
  </>;
}
