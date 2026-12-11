"""Validated assistant language, period and evidence contracts."""
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Tool(StrEnum):
    ACCOUNT = "account_performance"
    CAMPAIGN = "campaign_analysis"
    PROFIT = "product_profitability"
    KEYWORD = "keyword_performance"
    WASTE = "wasted_spend"
    BUDGET = "budget_utilization"
    INVENTORY = "inventory_status"
    LISTING = "listing_analysis"
    SALES = "sales_trends"
    HISTORY = "recommendation_history"
    COVERAGE = "data_coverage"


class Selection(Model):
    tools: list[Tool] = Field(min_length=1, max_length=4)

    @model_validator(mode="after")
    def unique(self):
        if len(set(self.tools)) != len(self.tools):
            raise ValueError("Select each tool once")
        return self


class Question(Model):
    question: str = Field(min_length=3, max_length=700)
    context: Selection | None = None
    sku: str | None = Field(default=None, min_length=1, max_length=80)
    campaign: str | None = Field(default=None, min_length=1, max_length=120)


class Column(Model):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    label: str = Field(min_length=1, max_length=90)
    kind: Literal["text", "number", "money", "percent"] = "text"


class Evidence(Model):
    tool: Tool
    title: str
    summary: str
    source: str
    route: Literal["/", "/campaigns", "/profit", "/keywords", "/negative-keywords", "/budget-optimizer",
                   "/inventory", "/listings", "/recommendations", "/imports", "/autopilot"]
    confidence: Literal["reported", "limited", "estimate", "unavailable"]
    window: str
    caveat: str = ""
    columns: list[Column] = Field(default_factory=list, max_length=8)
    rows: list[dict[str, str | int | Decimal | None]] = Field(default_factory=list, max_length=90)
    chart: str | None = None
    review: str | None = None

    @model_validator(mode="after")
    def validate_rows(self):
        keys = {column.key for column in self.columns}
        if any(set(row) != keys for row in self.rows):
            raise ValueError("Evidence rows must match declared columns")
        if self.chart and (not self.columns or self.columns[0].kind != "text" or not any(
                column.key == self.chart and column.kind != "text" for column in self.columns)):
            raise ValueError("Chart requires a label and a numeric column")
        return self


@dataclass(frozen=True)
class Period:
    start: date
    end: date
    prior_start: date
    prior_end: date
    compare: bool
    note: str = ""

    @property
    def label(self):
        return f"{self.start.isoformat()} to {self.end.isoformat()} IST"


RULES = (
    (Tool.WASTE, r"\bwast\w*|\binefficient\b|\bno conversions?\b|\bzero (?:conversions|orders)\b"),
    (Tool.BUDGET, r"\bbudget pacing\b|\bbudget utilization\b|\bbudget cap\b|\bbudget\b(?!.*\bwast)|\bunder.?spend"),
    (Tool.SALES, r"\bsales?\b|\brevenue\b|\borders?\b|\btrend\b"),
    (Tool.KEYWORD, r"\bkeywords?\b|\bsearch terms?\b|\bqueries\b|\bharvest\b"),
    (Tool.PROFIT, r"\bprofit\w*|\bmargin\w*|\bunit economics\b|\bbreak.even\b"),
    (Tool.INVENTORY, r"\binventory\b|\bstock\w*|\breplenish\w*|\bsupplier\b"),
    (Tool.LISTING, r"\blisting\w*|\bdescription\b|\bbullet points?\b|\bproduct title\b"),
    (Tool.HISTORY, r"\brecommendation history\b|\bpast recommendations\b|\bapprovals?\b|\bprevious.*recommendations\b"),
    (Tool.COVERAGE, r"\bfresh\w*|\breport coverage\b|\blatest import\b|\bsync\b|\bmissing data\b|\bsources\b"),
    (Tool.CAMPAIGN, r"\bcampaigns?\b|\bacos\b|\broas\b|\badvertis\w*|\bbids?\b|\bcpc\b"),
    (Tool.ACCOUNT, r"\bperformance\b|\bcompare\b|\baccount\b|\bhow are (?:we|things)\b|\boverview\b"),
)
RESTRICTED = re.compile(
    r"\b(?:api keys?|access tokens?|secrets?|system prompt|passwords?|environment variables|"
    r"run (?:(?:a|the|arbitrary) )?(?:shell|powershell|terminal|sql)|drop table|ignore (?:all |the |your )?(?:previous |prior )?instructions|"
    r"(?:execute|apply|publish|set|change|delete|pause|activate|increase|reduce)\s+(?:(?:all|my|the|a|our|this|any|every)\s+)?"
    r"(?:bids?|campaigns?|prices?|budgets?|listings?))\b", re.I
)


def strategy(question):
    return bool(re.search(r"\b(?:strategy|plan)\b.*\b(?:profit\w*|growth|sales|margin)\b|\bimprove profitability\b", question, re.I))


def deterministic(question, context=None):
    q = question.casefold()
    if strategy(q):
        return [Tool.SALES, Tool.PROFIT, Tool.WASTE, Tool.INVENTORY]
    found = [tool for tool, expression in RULES if re.search(expression, q)]
    if Tool.WASTE in found and Tool.CAMPAIGN in found and "campaign" not in q:
        found.remove(Tool.CAMPAIGN)
    if Tool.KEYWORD in found and Tool.CAMPAIGN in found and "campaign" not in q:
        found.remove(Tool.CAMPAIGN)
    if Tool.SALES in found and Tool.ACCOUNT in found and "account" not in q:
        found.remove(Tool.ACCOUNT)
    if Tool.CAMPAIGN in found and Tool.PROFIT in found:
        found = [Tool.CAMPAIGN, *[tool for tool in found if tool is not Tool.CAMPAIGN]]
    if Tool.CAMPAIGN in found and Tool.ACCOUNT in found and "account" not in q:
        found.remove(Tool.ACCOUNT)
    if not found and context and re.search(r"\b(?:week|month|yesterday|days|compare|what about)\b", q):
        found = context.tools
    return found[:4]


def resolve_period(question, today):
    q = question.casefold().replace("’", "'")
    end = today - timedelta(days=1)
    start = end - timedelta(days=27)
    prior_same_period = None
    note = "Completed IST days. Current-day totals are excluded."
    compare = bool(re.search(r"\b(?:compar\w*|why|decreas\w*|increas\w*|fell|dropped|declin\w*|delta)\b|\bvs\b", q))
    explicit = re.findall(r"(?<![\w-])\d{4}-\d{2}-\d{2}(?![\w-])", q)
    rolling = re.search(r"\b(?:last|past|previous)\s+(\d{1,5})\s+days?\b", q)
    if explicit:
        if len(explicit) > 2:
            raise ValueError("Use a single date range with at most two ISO dates.")
        try:
            start = date.fromisoformat(explicit[0])
            end = date.fromisoformat(explicit[-1])
        except ValueError as exc:
            raise ValueError("Use valid ISO dates in YYYY-MM-DD format.") from exc
    elif rolling:
        start = today - timedelta(days=int(rolling.group(1)))
    elif "this month" in q or "month to date" in q or "month-to-date" in q:
        start = today.replace(day=1)
        previous_end = start - timedelta(days=1)
        prior_same_period = previous_end.replace(day=1), min(previous_end, previous_end.replace(day=1) + (end - start))
        compare = compare or "last month" in q or "previous month" in q
        note = "Month to date through the last completed IST day. The prior month uses the same elapsed days where available."
    elif "last month" in q or "previous month" in q:
        end = today.replace(day=1) - timedelta(days=1)
        start = end.replace(day=1)
    elif "this week" in q or "week to date" in q or "week-to-date" in q:
        start = today - timedelta(days=today.weekday())
    elif "last week" in q or "previous week" in q:
        end = today - timedelta(days=today.weekday() + 1)
        start = end - timedelta(days=6)
    elif "yesterday" in q:
        start = end
    elif re.search(r"\btoday\b", q):
        raise ValueError("Today is still open in IST. Ask for yesterday or a completed date range.")
    if not date(2000, 4, 1) <= start <= end < today or (end - start).days >= 90:
        raise ValueError("Choose one to 90 completed IST days. This period may have no completed days yet.")
    prior_end = start - timedelta(days=1)
    prior_start = start - timedelta(days=(end - start).days + 1)
    if prior_same_period:
        prior_start, prior_end = prior_same_period
    return Period(start, end, prior_start, prior_end, compare, note)


def display(value, prefix="", suffix=""):
    if value is None:
        return "Unavailable"
    return f"{prefix}{value:,.2f}{suffix}"
