"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { ArrowDown, ArrowRight, Bot, ChartNoAxesCombined, Clock3, Plus, Send, ShieldCheck, Square } from "lucide-react";
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Button } from "./ui/button";

const prefix = "/local-api/api/v1/assistant";
const historyKey = "sellerpilot-business-assistant-v1:";
const maxConversations = 10;
const maxTurns = 12;
type Mode = "demo" | "manual";
type Meta = { mode: Mode; ollama_enabled: boolean; questions: string[] };
type Column = { key: string; label: string; kind: "text" | "number" | "money" | "percent" };
type Value = string | number | null;
type Evidence = { tool: string; title: string; summary: string; source: string; route: string; confidence: string;
  window: string; caveat: string; review: string | null; columns: Column[]; rows: Record<string, Value>[]; chart: string | null };
type Turn = { id: string; question: string; evidence: Evidence[]; text: string; engine?: string; tools?: string[];
  scope?: { sku: string | null; campaign: string | null }; window?: string; error?: string; priorities?: string[] };
type Conversation = { id: string; title: string; updated: string; turns: Turn[] };
type Event =
  | { event: "status"; text: string; engine?: string; window?: string }
  | { event: "evidence"; item: Evidence }
  | { event: "complete"; text: string; engine: string; tools: string[]; window?: string; scope?: Turn["scope"]; priorities?: string[] };

const money = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 });
const number = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 });
const allowedRoutes = new Set(["/", "/campaigns", "/profit", "/keywords", "/negative-keywords", "/budget-optimizer",
  "/inventory", "/listings", "/recommendations", "/imports", "/autopilot"]);
const confidence = { reported: "Reported evidence", limited: "Limited evidence", estimate: "Estimate", unavailable: "Unavailable" } as const;

function format(value: Value, kind: Column["kind"]) {
  if (value == null) return "Unavailable";
  if (kind === "text") return String(value);
  const n = Number(value);
  return Number.isFinite(n) ? (kind === "money" ? money.format(n) : number.format(n) + (kind === "percent" ? "%" : "")) : "Unavailable";
}

function EvidenceChart({ item }: { item: Evidence }) {
  const [metric, setMetric] = useState(item.chart ?? "");
  const column = item.columns.find(({ key }) => key === metric);
  if (!item.chart || !column) return null;
  const key = item.columns[0].key;
  const isSeries = key === "day";
  const values = item.rows.map((row) => ({ name: String(row[key]), value: row[metric] == null ? null : Number(row[metric]) }));
  const width = column.kind === "money" ? 75 : 50;
  const styling = { background: "var(--panel-raised)", border: "1px solid var(--line-strong)", color: "var(--text)", borderRadius: 8 };
  const pieces = <>
    <CartesianGrid stroke="var(--line)" vertical={false} />
    <XAxis dataKey="name" minTickGap={20} tick={{ fill: "var(--muted)", fontSize: 11 }}
      tickFormatter={(text: string) => isSeries ? text.slice(5) : text.slice(0, 13)} />
    <YAxis width={width} tick={{ fill: "var(--muted)", fontSize: 11 }}
      tickFormatter={(n) => new Intl.NumberFormat("en-IN", { notation: "compact", maximumFractionDigits: 1 }).format(n)} />
    <Tooltip contentStyle={styling} labelStyle={{ color: "var(--text)" }}
      formatter={(val) => [format(Number(val), column.kind), column.label]} />
  </>;
  return <div className="assistant-chart-block">
    <label className="profit-field assistant-chart-picker">Chart metric
      <select value={metric} onChange={(event) => setMetric(event.target.value)}>
        {item.columns.filter((item) => item.kind !== "text").map((item) => <option key={item.key} value={item.key}>{item.label}</option>)}
      </select>
    </label>
    {values.some((point) => point.value !== null && Number.isFinite(point.value)) ?
      <div className="assistant-chart" role="img" aria-label={column.label + " for " + item.title}>
        <ResponsiveContainer width="100%" height="100%">
          {isSeries ? <LineChart data={values} accessibilityLayer={false} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            {pieces}<Line dataKey="value" name={column.label} stroke="var(--chart-primary)" strokeWidth={2.4}
              isAnimationActive={false} dot={values.length < 6} connectNulls={false} />
          </LineChart> : <BarChart data={values} accessibilityLayer={false} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            {pieces}<Bar dataKey="value" name={column.label} fill="var(--chart-primary)" isAnimationActive={false}
              radius={[4, 4, 0, 0]} maxBarSize={40} />
          </BarChart>}
        </ResponsiveContainer>
      </div> : <p>The selected metric has no chartable observations.</p>}
  </div>;
}

function EvidenceCard({ item }: { item: Evidence }) {
  return <article className="assistant-evidence panel">
    <header className="assistant-evidence-head">
      <div><h3>{item.title}</h3><p>{item.window}</p></div>
      <span className={"assistant-evidence-status " + item.confidence}>
        {confidence[item.confidence as keyof typeof confidence] ?? "Unavailable"}
      </span>
    </header>
    <p>{item.summary}</p>
    <EvidenceChart item={item} />
    {!!item.rows.length && <details className="assistant-source">
      <summary>Supporting data · {item.rows.length} rows</summary>
      <div className="table-scroll" tabIndex={0} role="region" aria-label={item.title + " supporting data"}>
        <table><thead><tr>{item.columns.map((col) => <th key={col.key} scope="col">{col.label}</th>)}</tr></thead>
          <tbody>{item.rows.map((row, index) => <tr key={index}>
            {item.columns.map((col, columnIndex) => columnIndex === 0 ?
              <th scope="row" key={col.key}>{format(row[col.key], col.kind)}</th> :
              <td key={col.key}>{format(row[col.key], col.kind)}</td>)}
          </tr>)}</tbody></table>
      </div>
    </details>}
    {item.review && <p className="assistant-review"><ShieldCheck aria-hidden="true" size={16} />{item.review}</p>}
    {item.caveat && <p className="assistant-caveat">{item.caveat}</p>}
    <footer><span>{item.source}</span>{allowedRoutes.has(item.route) &&
      <Link href={item.route} className="assistant-link">Open data workspace <ArrowRight size={14} aria-hidden="true" /></Link>}</footer>
  </article>;
}

function TurnView({ turn, pending }: { turn: Turn; pending?: boolean }) {
  return <article className="assistant-turn">
    <p className="assistant-question">{turn.question}</p>
    <div className="assistant-reply">
      <div className="assistant-reply-label"><Bot size={17} aria-hidden="true" /><strong>SellerPilot</strong>
        {turn.engine && <span className="data-chip">{turn.engine === "ollama" ? "Local Ollama routing" : "Deterministic analytics"}</span>}
      </div>
      {!!turn.priorities?.length && <section className="assistant-evidence panel"><h3>Review priorities</h3>
        <ol className="assistant-priorities">{turn.priorities.map((item) => <li key={item}>{item}</li>)}</ol></section>}
      {turn.evidence.map((item) => <EvidenceCard key={item.tool} item={item} />)}
      {turn.text && <p className="assistant-answer" role={pending ? "status" : undefined}>{turn.text}</p>}
      {turn.error && <p className="assistant-error" role="alert">{turn.error}</p>}
    </div>
  </article>;
}

function timeLabel(date: string) {
  return new Intl.DateTimeFormat("en-IN", { month: "short", day: "numeric", timeZone: "Asia/Kolkata" }).format(new Date(date));
}

function restore(mode: Mode): Conversation[] {
  try {
    const parsed: Conversation[] = JSON.parse(localStorage.getItem(historyKey + mode) ?? "[]");
    if (Array.isArray(parsed)) return parsed.filter((item) => item && typeof item.id === "string" && typeof item.title === "string" &&
      typeof item.updated === "string" && Array.isArray(item.turns)).slice(0, maxConversations);
  } catch { /* History is optional when browser storage is unavailable. */ }
  return [];
}

function Chat({ meta }: { meta: Meta }) {
  const [conversations, setConversations] = useState<Conversation[]>(() => restore(meta.mode));
  const [active, setActive] = useState("");
  const [input, setInput] = useState("");
  const [sku, setSku] = useState("");
  const [campaign, setCampaign] = useState("");
  const [pending, setPending] = useState<Turn>();
  const [busy, setBusy] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const controller = useRef<AbortController | null>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const current = conversations.find((item) => item.id === active);
  const turns = current?.turns ?? [];
  const questions = meta.questions;

  useEffect(() => () => controller.current?.abort(), []);
  function store(next: Conversation[]) {
    setConversations(next);
    try { localStorage.setItem(historyKey + meta.mode, JSON.stringify(next)); }
    catch { /* Preserve the current session if browser storage is full or disabled. */ }
  }

  async function ask(question: string) {
    const clean = question.trim();
    if (controller.current || clean.length < 3 || clean.length > 700) return;
    const request = new AbortController();
    controller.current = request;
    const conversation = active || crypto.randomUUID();
    const previous = turns.at(-1);
    const relativeFollowup = /^(?:and\b|how about\b|what about\b|same\b)/i.test(clean) &&
      !/\b(?:sku|asin|campaign)\s+["“#0-9]/i.test(clean) && !/\b[A-Z]{2,8}-[A-Z0-9_-]*\d[A-Z0-9_-]*\b/.test(clean);
    const skuScope = sku.trim() || (relativeFollowup ? previous?.scope?.sku : "");
    const campaignScope = campaign.trim() || (relativeFollowup ? previous?.scope?.campaign : "");
    const next: Turn = { id: crypto.randomUUID(), question: clean, evidence: [], text: "Preparing local evidence…" };
    setPending({ ...next }); setBusy(true); setInput(""); setHistoryOpen(false);
    try {
      const response = await fetch(prefix + "/ask", {
        method: "POST", signal: request.signal,
        headers: { "Content-Type": "application/json", "X-SellerPilot-Assistant": "1" },
        body: JSON.stringify({ question: clean,
          ...(previous?.tools?.length ? { context: { tools: previous.tools } } : {}),
          ...(skuScope ? { sku: skuScope } : {}),
          ...(campaignScope ? { campaign: campaignScope } : {}),
        }),
      });
      if (!response.ok || !response.body) throw new Error("The local assistant request failed. Check the connection and try again.");
      const stream = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let complete = false;
      function consume(line: string) {
        if (!line.trim()) return;
        const packet = JSON.parse(line) as Event;
        if (packet.event === "status") {
          next.text = packet.text;
          next.engine = packet.engine ?? next.engine;
          next.window = packet.window ?? next.window;
        } else if (packet.event === "evidence") {
          next.evidence = [...next.evidence, packet.item];
        } else if (packet.event === "complete") {
          next.text = packet.text;
          next.engine = packet.engine;
          next.tools = packet.tools;
          next.window = packet.window ?? next.window;
          next.scope = packet.scope;
          next.priorities = packet.priorities;
          complete = true;
        }
        setPending({ ...next });
      }
      try {
        for (;;) {
          const { value, done } = await stream.read();
          if (done) { buffer += decoder.decode(); break; }
          buffer += decoder.decode(value, { stream: true });
          const frames = buffer.split("\n");
          buffer = frames.pop() ?? "";
          frames.forEach(consume);
        }
        consume(buffer);
      } finally {
        stream.releaseLock();
      }
      if (!complete) throw new Error("The stream ended before the response was verified. Try the question again.");
      if (request.signal.aborted) return;
      const saved = { id: conversation, title: current?.title ?? clean.slice(0, 90), updated: new Date().toISOString(),
        turns: [...turns, next].slice(-maxTurns) };
      store([saved, ...conversations.filter((item) => item.id !== conversation)].slice(0, maxConversations));
      setActive(conversation);
      setPending(undefined);
    } catch (failure) {
      if (request.signal.aborted) {
        setPending({ ...next, text: "", error: "Response stopped. Ask again to run a fresh check." });
      } else {
        setPending({ ...next, text: "", error: failure instanceof Error ? failure.message : "The local assistant was unavailable." });
      }
      setInput(clean);
    } finally {
      controller.current = null;
      setBusy(false);
    }
  }

  function fresh() {
    setActive(""); setPending(undefined); setInput(""); setSku(""); setCampaign(""); setHistoryOpen(false);
    composer.current?.focus();
  }

  return <div className="assistant-workbench">
    <aside className="assistant-history panel">
      <div className="assistant-rail-head"><strong>Conversations</strong><Button variant="outline" onClick={fresh} disabled={busy}>
        <Plus size={15} aria-hidden="true" /> New chat</Button></div>
      <button type="button" className="assistant-mobile-history button button-outline" aria-expanded={historyOpen}
        onClick={() => setHistoryOpen(!historyOpen)}><Clock3 size={15} aria-hidden="true" /> {historyOpen ? "Hide history" : "Show history"}</button>
      <div className={"assistant-history-list " + (historyOpen ? "assistant-history-open" : "")}>
        {conversations.length ? conversations.map((item) => <button type="button" key={item.id}
          className="assistant-history-item" aria-pressed={active === item.id} disabled={busy} onClick={() => {
            setActive(item.id); setPending(undefined); setInput(""); setSku(""); setCampaign(""); setHistoryOpen(false);
          }}>
          <span>{item.title}</span><small>{timeLabel(item.updated)}</small>
        </button>) : <p>Completed conversations appear here.</p>}
        {!!conversations.length && <Button variant="outline" className="assistant-clear" disabled={busy} onClick={() => {
          if (window.confirm("Clear assistant history saved in this browser for this workspace?")) { store([]); fresh(); }
        }}>Clear history</Button>}
      </div>
      <div className="assistant-local"><ShieldCheck size={16} aria-hidden="true" /><span>Read-only analytics · history on this browser</span></div>
    </aside>

    <section className="assistant-chat panel" aria-label="Business assistant conversation">
      <header className="assistant-head">
        <span className="assistant-symbol"><Bot size={23} aria-hidden="true" /></span>
        <div><h2>Ask SellerPilot</h2><p>Analyze the reports and decisions in your local workspace.</p></div>
        <span className="data-chip">{meta.mode === "demo" ? "Demo mode" : "Manual mode"}</span>
      </header>
      {!turns.length && !pending ? <div className="assistant-welcome">
        <h3>What would you like to understand?</h3>
        <p>{meta.mode === "demo" ? "Answers use synthetic Bold & Brew data." : "Answers use authorized local records and report coverage."} Data stays on this system.</p>
        <div className="assistant-suggestions">{questions.map((question) => <button type="button" key={question}
          disabled={busy} onClick={() => void ask(question)}><ChartNoAxesCombined size={16} aria-hidden="true" />
          <span>{question}</span><ArrowRight size={15} aria-hidden="true" /></button>)}</div>
      </div> : <div className="assistant-thread">
        {turns.map((turn) => <TurnView key={turn.id} turn={turn} />)}
        {pending && <TurnView turn={pending} pending={busy} />}
        <div ref={end} />
        {turns.length > 1 && <Button className="assistant-jump" variant="outline"
          onClick={() => end.current?.scrollIntoView({ block: "end" })}><ArrowDown size={15} aria-hidden="true" /> Latest answer</Button>}
      </div>}
      <form className="assistant-composer" onSubmit={(event) => { event.preventDefault(); void ask(input); }}>
        <details className="assistant-scope"><summary>Optional evidence scope</summary>
          <div className="assistant-scope-fields">
            <label className="profit-field">SKU or ASIN <input value={sku} maxLength={80} disabled={busy} onChange={(event) => setSku(event.target.value)} /></label>
            <label className="profit-field">Exact campaign name or ID <input value={campaign} maxLength={120}
              disabled={busy} onChange={(event) => setCampaign(event.target.value)} /></label>
          </div>
          <p>Choose one scope that matches your question. You can also write a SKU or quote a campaign name in your message.</p>
        </details>
        <label htmlFor="assistant-question" className="sr-only">Business question</label>
        <div className="assistant-input">
          <textarea ref={composer} id="assistant-question" value={input} maxLength={700} rows={2} placeholder="Ask about your business…"
            disabled={busy} onChange={(event) => setInput(event.target.value)} />
          {busy ? <Button type="button" variant="outline" onClick={() => controller.current?.abort()}>
            <Square size={15} aria-hidden="true" /> Stop</Button> :
            <Button type="submit" disabled={input.trim().length < 3}><Send size={15} aria-hidden="true" /> Ask</Button>}
        </div>
        <p>Amazon India · IST dates · {meta.ollama_enabled ? "Ollama enabled with local fallback" : "Deterministic analytics · local Ollama optional"}</p>
      </form>
    </section>
  </div>;
}

export function BusinessAssistant() {
  const [meta, setMeta] = useState<Meta>();
  const [error, setError] = useState("");
  const [requestId, setRequestId] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    fetch(prefix, { cache: "no-store", signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error("The Business Assistant requires a connected local Demo or Manual workspace.");
        return response.json() as Promise<Meta>;
      }).then(setMeta)
      .catch((failure: Error) => { if (failure.name !== "AbortError") setError(failure.message); });
    return () => controller.abort();
  }, [requestId]);
  if (meta) return <Chat key={meta.mode} meta={meta} />;
  return <section className="panel state-panel">
    {error ? <><p role="alert">{error}</p><Button onClick={() => { setError(""); setRequestId(requestId + 1); }}>Retry connection</Button></> :
      <p role="status">Loading Business Assistant…</p>}
  </section>;
}
