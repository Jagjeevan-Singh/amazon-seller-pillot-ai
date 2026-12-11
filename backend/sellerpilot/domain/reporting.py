"""Validated report specifications, relative windows, and local schedules."""
from datetime import date, datetime, time, timedelta
from enum import StrEnum
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from sellerpilot.config import IST
from sellerpilot.domain.assistant import Tool, deterministic, resolve_period


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class UnknownReportDataset(ValueError):
    pass


class Dataset(StrEnum):
    BUSINESS = "business"
    CAMPAIGN = "campaign"
    AD_GROUP = "ad_group"
    TERM = "search_term"
    KEYWORD = "keyword"
    BRAND = "brand"
    PLACEMENT = "placement"
    SKU = "sku_profit"
    ASIN = "asin_profit"
    INVENTORY = "inventory"
    WASTE = "waste"
    BUDGET = "budget"
    ACTIVITY = "activity"


ADS = {"spend": "sum", "sales": "sum", "orders": "sum", "clicks": "sum",
       "impressions": "sum", "acos": "ratio", "roas": "ratio", "cpc": "ratio", "ctr": "ratio", "cvr": "ratio"}
PROFIT = {"net": "sum", "contribution": "sum", "spend": "sum", "tacos": "ratio"}
DEFINITIONS = {
    Dataset.BUSINESS: ("Business performance", ("day", "week", "month"),
                      {"sales": "sum", "orders": "sum"}, ["sales", "orders"]),
    Dataset.CAMPAIGN: ("Campaign performance", ("campaign",), ADS, ["spend", "sales", "acos"]),
    Dataset.AD_GROUP: ("Ad group performance", ("ad_group",), ADS, ["spend", "sales", "acos"]),
    Dataset.TERM: ("Customer search terms", ("search_term",), ADS, ["clicks", "orders", "cpc"]),
    Dataset.KEYWORD: ("Keyword performance", ("keyword",), ADS, ["spend", "orders", "cpc"]),
    Dataset.BRAND: ("Branded vs non-branded", ("brand",), ADS, ["spend", "sales", "acos"]),
    Dataset.PLACEMENT: ("Placement performance", ("placement",), ADS, ["spend", "sales", "acos"]),
    Dataset.SKU: ("SKU profitability", ("sku",), PROFIT, ["net", "contribution", "spend"]),
    Dataset.ASIN: ("ASIN profitability", ("asin",), PROFIT, ["net", "contribution", "spend"]),
    Dataset.INVENTORY: ("Inventory position", ("sku",), {"available": "snapshot", "reserved": "snapshot",
                        "inbound": "snapshot", "cover": "estimate"}, ["available", "inbound", "cover"]),
    Dataset.WASTE: ("Potential inefficient spend", ("campaign",), {"spend": "sum", "clicks": "sum", "orders": "sum"}, ["spend", "clicks"]),
    Dataset.BUDGET: ("Budget utilization", ("campaign",), {"budget": "sum", "spend": "sum", "usage": "ratio", "days": "count"}, ["budget", "spend", "usage"]),
    Dataset.ACTIVITY: ("Automation activity", ("status",), {"count": "count"}, ["count"]),
}
METRIC_LABELS = {
    "sales": "Sales", "orders": "Orders", "spend": "Ad spend", "clicks": "Clicks", "impressions": "Impressions",
    "acos": "ACoS (%)", "roas": "ROAS (×)", "cpc": "CPC", "ctr": "CTR (%)", "cvr": "CVR (%)", "net": "Net sales",
    "contribution": "Contribution after ads", "tacos": "TACoS (%)", "available": "Available units", "reserved": "Reserved units",
    "inbound": "Inbound units", "cover": "Estimated days of cover", "budget": "Reported budget", "usage": "Utilization (%)",
    "days": "Matched days", "count": "Events",
}
DIMENSION_LABELS = {"day": "Period", "week": "Week starting", "month": "Month starting", "campaign": "Campaign", "ad_group": "Campaign / ad group",
                    "search_term": "Customer search term", "keyword": "Targeted keyword", "brand": "Search-term segment", "placement": "Placement",
                    "sku": "SKU", "asin": "ASIN", "status": "Recorded status"}


class Widget(Model):
    dataset: Dataset
    dimension: str
    metrics: list[str] = Field(min_length=1, max_length=5)
    aggregations: dict[str, Literal["sum", "ratio", "snapshot", "count", "estimate"]] = Field(default_factory=dict, max_length=5)
    chart: Literal["table", "line", "bar"] = "table"
    campaign: str = Field(default="", max_length=120)
    sku: str = Field(default="", max_length=80)
    brand_terms: list[str] = Field(default_factory=lambda: ["Bold & Brew", "Bold and Brew"], max_length=12)

    @model_validator(mode="after")
    def validate_fields(self):
        _, dimensions, allowed, _ = DEFINITIONS[self.dataset]
        if self.dimension not in dimensions or len(set(self.metrics)) != len(self.metrics) or not set(self.metrics) <= allowed.keys():
            raise ValueError("Select a supported dimension and distinct metrics for the selected dataset")
        expected = {key: allowed[key] for key in self.metrics}
        if self.aggregations and self.aggregations != expected:
            raise ValueError("Aggregation must match the approved metric definition")
        self.aggregations = expected
        if self.campaign and self.dataset not in {Dataset.CAMPAIGN, Dataset.AD_GROUP, Dataset.TERM, Dataset.KEYWORD,
                                                 Dataset.BRAND, Dataset.PLACEMENT, Dataset.WASTE, Dataset.BUDGET}:
            raise ValueError("This widget does not support campaign scope")
        if self.sku and self.dataset not in {Dataset.SKU, Dataset.ASIN, Dataset.INVENTORY}:
            raise ValueError("This widget does not support SKU or ASIN scope")
        if any(not term.strip() or len(term) > 80 for term in self.brand_terms):
            raise ValueError("Enter nonblank brand phrases up to 80 characters")
        if self.dataset is Dataset.BRAND and not self.brand_terms:
            raise ValueError("Brand classification requires at least one confirmed brand phrase")
        return self


class ReportSpec(Model):
    title: str = Field(min_length=1, max_length=100)
    period: Literal["last_7", "last_28", "this_week", "last_week", "this_month", "last_month", "custom"] = "last_28"
    start: date | None = None
    end: date | None = None
    comparison: Literal["none", "previous_period", "previous_week", "previous_month"] = "none"
    widgets: list[Widget] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def validate_scope(self):
        if self.period == "custom":
            if not self.start or not self.end or not date(2000, 4, 1) <= self.start <= self.end or (self.end - self.start).days >= 90:
                raise ValueError("Choose one to 90 inclusive custom dates")
        elif self.start or self.end:
            raise ValueError("Custom dates require the custom period")
        return self


class Schedule(Model):
    enabled: bool = False
    cadence: Literal["daily", "weekly", "monthly"] = "weekly"
    hour: int = Field(default=9, ge=0, le=23)
    minute: int = Field(default=0, ge=0, le=59)
    weekday: int = Field(default=0, ge=0, le=6)
    monthday: int = Field(default=1, ge=1, le=28)


ALERTS = {
    "abnormal_spend": "Abnormal ad spend",
    "increasing_acos": "Increasing ACoS",
    "sales_decline": "Sales decline",
    "negative_profit": "Negative contribution",
    "low_inventory": "Low inventory",
    "job_failure": "Failed or missed jobs",
    "authorization": "API authorization",
    "stale_data": "Stale source coverage",
    "unusual_campaign": "Unusual campaign activity",
    "report_ready": "Scheduled reports ready",
}


class AlertSettings(Model):
    enabled: list[Literal["abnormal_spend", "increasing_acos", "sales_decline", "negative_profit",
                          "low_inventory", "job_failure", "authorization", "stale_data",
                          "unusual_campaign", "report_ready"]] = Field(default_factory=lambda: list(ALERTS), max_length=10)
    cooldown_hours: int = Field(default=24, ge=1, le=168)
    spend_change_pct: int = Field(default=40, ge=5, le=500)
    acos_increase_points: int = Field(default=5, ge=1, le=100)
    sales_drop_pct: int = Field(default=20, ge=5, le=100)
    stale_days: int = Field(default=3, ge=1, le=90)
    campaign_cpc_rise_pct: int = Field(default=40, ge=5, le=500)
    email: bool = False
    telegram: bool = False
    disclosures_confirmed: bool = False

    @model_validator(mode="after")
    def validate_channels(self):
        if (self.email or self.telegram) and not self.disclosures_confirmed:
            raise ValueError("Confirm external notification permissions before enabling a channel")
        if len(set(self.enabled)) != len(self.enabled):
            raise ValueError("Select each alert once")
        return self


def widget(dataset, dimension=None, **values):
    _, dimensions, _, defaults = DEFINITIONS[dataset]
    return Widget(dataset=dataset, dimension=dimension or dimensions[0], metrics=values.pop("metrics", defaults), **values)


def latest_due(schedule, moment):
    now = moment.astimezone(IST)
    for days_back in range(32):
        day = now.date() - timedelta(days=days_back)
        if schedule.cadence == "weekly" and day.weekday() != schedule.weekday:
            continue
        if schedule.cadence == "monthly" and day.day != schedule.monthday:
            continue
        candidate = datetime.combine(day, time(schedule.hour, schedule.minute), IST)
        if candidate <= now:
            return candidate
    return None


def window(spec, today):
    if spec.period == "custom":
        dates = f"{spec.start.isoformat()} to {spec.end.isoformat()}"
    else:
        dates = {"last_7": "last 7 days", "last_28": "last 28 days", "this_week": "this week",
                 "last_week": "last week", "this_month": "this month", "last_month": "last month"}[spec.period]
    span = resolve_period(dates, today)
    prior_start, prior_end = span.prior_start, span.prior_end
    if spec.comparison == "previous_week":
        prior_start, prior_end = span.start - timedelta(days=7), span.end - timedelta(days=7)
    elif spec.comparison == "previous_month":
        def previous(day):
            last = day.replace(day=1) - timedelta(days=1)
            return last.replace(day=min(day.day, last.day))
        prior_start, prior_end = previous(span.start), previous(span.end)
    return span.start, span.end, (prior_start, prior_end) if spec.comparison != "none" else None


def draft_spec(question, selected=None, today=None):
    text = question.casefold().replace("’", "'")
    special = (
        (Dataset.AD_GROUP, r"\bad[ -]groups?\b"), (Dataset.BRAND, r"\bbranded\b|\bnon.brand(?:ed)?\b"),
        (Dataset.PLACEMENT, r"\bplacement"), (Dataset.ASIN, r"\basins?\b.*\bprofit|\bprofit.*\basins?\b"),
        (Dataset.TERM, r"\bsearch term"), (Dataset.KEYWORD, r"\bkeyword"),
        (Dataset.ACTIVITY, r"\bautomation\b|\baudit\b|\bjob history\b"),
    )
    datasets = [dataset for dataset, pattern in special if re.search(pattern, text)]
    mappings = {Tool.ACCOUNT: Dataset.BUSINESS, Tool.SALES: Dataset.BUSINESS, Tool.CAMPAIGN: Dataset.CAMPAIGN,
                Tool.PROFIT: Dataset.SKU, Tool.KEYWORD: Dataset.TERM, Tool.WASTE: Dataset.WASTE, Tool.BUDGET: Dataset.BUDGET,
                Tool.INVENTORY: Dataset.INVENTORY, Tool.HISTORY: Dataset.ACTIVITY}
    detected = deterministic(question)
    if re.search(r"\b(?:daily|weekly|monthly)\s+(?:report|business|performance)|\bbusiness report", text):
        datasets.append(Dataset.BUSINESS)
    for tool in detected or (selected.tools if selected else []):
        dataset = mappings.get(tool)
        if dataset and dataset not in datasets:
            replace = {Dataset.SKU: {Dataset.ASIN}, Dataset.CAMPAIGN: {Dataset.AD_GROUP, Dataset.PLACEMENT, Dataset.BRAND},
                       Dataset.TERM: {Dataset.KEYWORD}}
            if not any(other in datasets for other in replace.get(dataset, ())):
                datasets.append(dataset)
    if not datasets:
        raise UnknownReportDataset("Name a report dataset such as business sales, placements, ASIN profit or inventory.")
    end_month = bool(re.search(r"\bmonth.over.month\b|\bmom\b", text))
    end_week = bool(re.search(r"\bweek.over.week\b|\bwow\b", text))
    comparison = "previous_month" if end_month or "last month" in text and "this month" in text else "previous_week" if end_week else (
        "previous_period" if any(word in text for word in ("compare", "comparison", "versus")) else "none")
    period = "this_month" if "this month" in text or "month to date" in text else "last_month" if "last month" in text or end_month else (
        "this_week" if "this week" in text else "last_week" if "last week" in text or end_week else
        "last_7" if re.search(r"\b(?:last|past) 7 days\b", text) else
        "last_28" if re.search(r"\b(?:last|past) 28 days\b", text) else
        "last_month" if "monthly" in text else "last_7" if "weekly" in text or "daily" in text else "last_28")
    custom = bool(re.search(r"\b\d{4}-\d{2}-\d{2}\b|\b(?:last|past|previous) \d+ days?\b|\byesterday\b", text)) and today is not None
    dates = {}
    if custom and not re.search(r"\b(?:last|past|previous) (?:7|28) days\b", text):
        span = resolve_period(question, today)
        period = "custom"
        dates = {"start": span.start, "end": span.end}
    chart = "table" if "table" in text or "no chart" in text else "line" if "line" in text or "trend" in text else "bar"
    group = "month" if "monthly" in text else "week" if "weekly" in text else "day"
    campaign = re.search(r'\bcampaign\s+["“]([^"”]{1,120})["”]', question, re.I)
    sku = re.search(r'\b(?:sku|asin)\s+["“]([^"”]{1,80})["”]', question, re.I)
    output = []
    metric_phrases = {"spend": r"\b(?:spend|spending)\b", "sales": r"\bsales\b", "orders": r"\borders?\b",
                      "clicks": r"\bclicks\b", "impressions": r"\bimpressions\b", "acos": r"\bacos\b", "roas": r"\broas\b",
                      "cpc": r"\bcpc\b", "ctr": r"\bctr\b", "cvr": r"\bcvr\b", "contribution": r"\bcontribution\b",
                      "cover": r"\b(?:cover|coverage)\b", "available": r"\bavailable (?:stock|units)\b",
                      "reserved": r"\breserved\b", "inbound": r"\binbound\b", "usage": r"\butilization\b", "tacos": r"\btacos\b"}
    for dataset in dict.fromkeys(datasets[:8]):
        values = {"chart": chart}
        requested = [key for key, phrase in metric_phrases.items() if key in DEFINITIONS[dataset][2] and re.search(phrase, text)]
        if requested:
            values["metrics"] = requested[:5]
        if campaign and dataset in {Dataset.CAMPAIGN, Dataset.AD_GROUP, Dataset.TERM, Dataset.KEYWORD, Dataset.BRAND,
                                    Dataset.PLACEMENT, Dataset.WASTE, Dataset.BUDGET}:
            values["campaign"] = campaign.group(1)
        if sku and dataset in {Dataset.SKU, Dataset.ASIN, Dataset.INVENTORY}:
            values["sku"] = sku.group(1)
        output.append(widget(dataset, group if dataset is Dataset.BUSINESS else None, **values))
    return ReportSpec(title=question.strip()[:100], period=period, comparison=comparison, widgets=output, **dates)
