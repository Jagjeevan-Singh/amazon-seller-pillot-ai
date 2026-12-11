"""Stream checked local evidence and advisory text. There is no mutation dispatcher."""
from datetime import datetime
import json
import logging
import re
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import StreamingResponse

from sellerpilot.assistant_model import select_locally
from sellerpilot.assistant_tools import ReadTools, absent
from sellerpilot.config import IST, Mode
from sellerpilot.domain.assistant import Question, RESTRICTED, Selection, Tool, deterministic, display, resolve_period, strategy

log = logging.getLogger("uvicorn.error")
QUESTIONS = [
    "Why did my sales decrease this week?",
    "Which campaigns are wasting advertising budget?",
    "Which coffee SKU is most profitable?",
    "Which keywords should I consider scaling?",
    "Compare this month’s performance with last month.",
    "Which campaigns are at risk of becoming unprofitable?",
    "Which products are likely to run out of stock?",
    "Generate a strategy to improve profitability.",
]


def frame(event, **fields):
    return json.dumps({"event": event, **fields}, ensure_ascii=False, allow_nan=False) + "\n"


def query_scope(query):
    sku, campaign = query.sku, query.campaign
    if not sku:
        match = re.search(r'\b(?:SKU|ASIN)\s+["“]([^"”]{1,80})["”]', query.question, re.I) or re.search(
            r"\b(?:SKU|ASIN)\s+([A-Z0-9_-]*\d[A-Z0-9_-]*)\b", query.question, re.I)
        if not match:
            match = re.search(r"\b([A-Z]{2,8}-[A-Z0-9]*\d[A-Z0-9_-]*)\b", query.question)
        sku = match.group(1) if match else None
    if not campaign:
        match = re.search(r'\bcampaign\s+["“]([^"”]{1,120})["”]', query.question, re.I)
        campaign = match.group(1) if match else None
    return query.model_copy(update={"sku": sku, "campaign": campaign})


def query_plan(settings, query, selector):
    fallback = deterministic(query.question, query.context)
    if Tool.ACCOUNT in fallback and "compar" in query.question.casefold() and not query.campaign and Tool.SALES not in fallback:
        fallback = [*fallback[:3], Tool.SALES]
    if Tool.SALES in fallback and "why" in query.question.casefold() and Tool.ACCOUNT not in fallback and not query.sku:
        fallback = [*fallback[:3], Tool.ACCOUNT]
    selected = selector(settings, query.question, query.context)
    if not isinstance(selected, Selection):
        return fallback, "deterministic"
    if fallback:
        supported = [tool for tool in selected.tools if tool in fallback]
        if not supported:
            return fallback, "deterministic"
        return [*supported, *(tool for tool in fallback if tool not in supported)][:4], "ollama"
    return selected.tools, "ollama"


def strategy_priorities(sections):
    evidence = {item.tool: item for item in sections}
    notes = []
    stock = evidence.get(Tool.INVENTORY)
    if stock:
        blocked = next((r for r in stock.rows if r["status"] in {"out of stock", "critical", "recovering"}), None)
        if blocked:
            notes.append(f"Protect availability on {blocked['sku']}. Review replenishment before increasing ad exposure.")
    waste = evidence.get(Tool.WASTE)
    if waste and waste.rows:
        row = waste.rows[0]
        notes.append(f"Review {row['name']} first among the flagged campaigns. It spent {display(row['spend'], '₹')} with zero mature attributed orders.")
    profit = evidence.get(Tool.PROFIT)
    if profit and profit.rows:
        least = profit.rows[-1]
        best = profit.rows[0]
        if least["contribution"] < 0:
            notes.append(f"Review the fee, pricing and advertising inputs for {least['sku']}, with {display(least['contribution'], '₹')} observed contribution in the displayed comparison.")
        if best["contribution"] > 0:
            notes.append(f"Use {best['sku']} as a benchmark for unit economics. It led the comparable SKU set at {display(best['contribution'], '₹')} contribution after ads.")
    if profit and profit.confidence == "unavailable":
        notes.append("Complete matched product costs and sales coverage before choosing a margin-based growth plan.")
    return notes


def answer(engine, settings, query, selector=select_locally, clock=None):
    yield frame("status", text="Checking your question and reporting scope…")
    if RESTRICTED.search(query.question):
        yield frame("complete", engine="deterministic", tools=[],
                    text="This assistant can review local evidence. Review advertising, listing and pricing changes in their dedicated approval workflows.")
        return
    today = (clock or (lambda: datetime.now(IST).date()))()
    try:
        period = resolve_period(query.question, today)
    except ValueError as exc:
        yield frame("complete", engine="deterministic", tools=[], text=str(exc))
        return
    query = query_scope(query)
    plan, method = query_plan(settings, query, selector)
    allowed = {
        "sku": {Tool.PROFIT, Tool.KEYWORD, Tool.INVENTORY, Tool.LISTING, Tool.SALES},
        "campaign": {Tool.CAMPAIGN, Tool.WASTE, Tool.BUDGET, Tool.ACCOUNT},
    }
    if query.sku:
        plan = [kind for kind in plan if kind in allowed["sku"]]
    if query.campaign:
        plan = [kind for kind in plan if kind in allowed["campaign"]]
    if not plan:
        yield frame("complete", engine=method, tools=[],
                    text="Choose a supported business question that matches the selected scope. Try one of the suggested questions.")
        return
    yield frame("status", text="Reading local business evidence…", engine=method, window=period.label)
    tools = ReadTools(engine, settings, today)
    supported = 0
    sections = []
    for kind in plan:
        try:
            evidence = tools.run(kind, period, query)
        except Exception as exc:
            log.warning("assistant_tool_unavailable tool=%s error=%s", kind.value, type(exc).__name__)
            evidence = absent(kind, period.label, "The local evidence service could not verify this result.")
        if evidence.confidence != "unavailable":
            supported += 1
        sections.append(evidence)
        yield frame("evidence", item=evidence.model_dump(mode="json"))
    text = ("The evidence supports the review priorities above. Use the linked workspaces to evaluate changes through their approval controls."
            if strategy(query.question) and supported else
            "The sections above show what the local evidence supports. Open the linked workspaces for underlying records."
            if supported else "The requested conclusion is unavailable from the current local data.")
    yield frame("complete", engine=method, tools=[item.value for item in plan], window=period.label,
                text=text, scope={"sku": query.sku, "campaign": query.campaign},
                priorities=strategy_priorities(sections) if strategy(query.question) else [])


def create_assistant_router(engine, settings, selector=select_locally, clock=None):
    router = APIRouter(prefix="/api/v1/assistant", tags=["assistant"])

    def available():
        if settings.mode not in {Mode.DEMO, Mode.MANUAL}:
            raise HTTPException(409, "Use Demo or Manual mode for local business analysis.")

    @router.get("")
    def metadata():
        available()
        return {"mode": settings.mode, "ollama_enabled": settings.enable_assistant_ai, "questions": QUESTIONS}

    @router.post("/ask")
    def ask(query: Question, x_sellerpilot_assistant: Annotated[str | None, Header()] = None,
            sec_fetch_site: Annotated[str | None, Header()] = None):
        available()
        if x_sellerpilot_assistant != "1" or sec_fetch_site == "cross-site":
            raise HTTPException(403, "Use the local Business Assistant.")
        return StreamingResponse(answer(engine, settings, query, selector, clock), media_type="application/x-ndjson",
                                 headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"})

    return router
