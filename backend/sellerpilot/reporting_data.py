"""Report reads reuse seller-scoped facts and shared ratio and profit calculations."""
from collections import Counter, defaultdict
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Session
from pydantic import Field

from sellerpilot import schema as db
from sellerpilot.assistant_tools import EvidenceLimit, ReadTools
from sellerpilot.autopilot_provider import preferred
from sellerpilot.config import IST, Mode
from sellerpilot.dashboard import demo_business
from sellerpilot.domain.assistant import Period, Question
from sellerpilot.domain.metrics import Fact, complete_total, ratio, summarize
from sellerpilot.domain.negation import contains, normalized
from sellerpilot.domain.reporting import Dataset, DEFINITIONS, DIMENSION_LABELS, METRIC_LABELS, Model, window
from sellerpilot.import_repository import find_account
from sellerpilot.keyword_provider import ads
from sellerpilot.operations_repository import committed, inventory

MAX_ROWS = 300
Money = str | int | Decimal | None


class ReportTable(Model):
    title: str
    dimension: str
    metrics: list[str]
    chart: str
    source: str
    caveat: str = ""
    start: str
    end: str
    rows: list[dict[str, Money]] = Field(max_length=MAX_ROWS)


class ReportResult(Model):
    title: str
    mode: Mode
    tables: list[ReportTable]
    comparison: list[ReportTable]


def ads_values(m):
    return dict(spend=m.spend, sales=m.ad_sales, orders=m.orders, clicks=m.clicks, impressions=m.impressions,
                acos=m.acos_pct, roas=m.roas, cpc=m.cpc, ctr=m.ctr_pct, cvr=m.cvr_pct)


def ad_fact(row, attribution):
    matched = row.attribution_days == attribution and row.attribution_basis == "click"
    return Fact(row.spend * 100 if row.spend is not None else None,
                row.sales * 100 if matched and row.sales is not None else None,
                row.impressions, row.clicks, row.orders if matched else None)


def scoped_campaign(widget, *names):
    return not widget.campaign or any(widget.campaign.casefold() == str(name).casefold() for name in names if name is not None)


def scoped_product(widget, *names):
    return not widget.sku or any(widget.sku.casefold() == str(name).casefold() for name in names if name is not None)


def build(engine, settings, spec, today):
    start, end, prior = window(spec, today)
    readers = ReadTools(engine, settings, today)
    primary = [table(readers, widget, start, end) for widget in spec.widgets]
    previous = [table(readers, widget, *prior) for widget in spec.widgets] if prior else []
    return ReportResult(title=spec.title, mode=settings.mode, tables=primary, comparison=previous)


def table(readers, widget, start, end):
    handlers = {
        Dataset.BUSINESS: business, Dataset.CAMPAIGN: campaigns, Dataset.AD_GROUP: ad_breakdown,
        Dataset.KEYWORD: ad_breakdown, Dataset.TERM: terms, Dataset.BRAND: terms, Dataset.PLACEMENT: ad_breakdown,
        Dataset.SKU: profitability, Dataset.ASIN: profitability, Dataset.INVENTORY: stock, Dataset.ACTIVITY: activity,
        Dataset.BUDGET: budgets, Dataset.WASTE: waste,
    }
    try:
        source, rows, caveat = handlers[widget.dataset](readers, widget, start, end)
    except EvidenceLimit:
        source, rows, caveat = "Scoped local reports", [], "The evidence limit was reached. Narrow the date range."
    if len(rows) > MAX_ROWS:
        caveat = (caveat + f" Showing the first {MAX_ROWS} rows in the current order.").strip()
    if not rows:
        caveat = (caveat + " No eligible observations in this scope.").strip()
    return ReportTable(
        title=DEFINITIONS[widget.dataset][0], dimension=DIMENSION_LABELS[widget.dimension],
        metrics=widget.metrics, chart=widget.chart, source=source, caveat=caveat,
        start=start.isoformat(), end=end.isoformat(),
        rows=[{"label": key[:180], **{metric: values.get(metric) for metric in widget.metrics}}
              for key, values in rows[:MAX_ROWS]],
    )


def business(readers, widget, start, end):
    facts = readers.facts(start, end)
    report = readers.repository.business(start, end, facts) if readers.manual else demo_business(facts)
    if not report:
        return "Account business reports", [], "Account-level sales are separate from ad-attributed sales."
    by_day = {row.day: row for row in report.series}
    buckets = defaultdict(list)
    days_total = (end - start).days + 1
    if report.total_sales is not None and not report.series:
        return "Exact account report period", [(f"{start} to {end}", {"sales": report.total_sales, "orders": report.orders})], "This source contains one aggregate without a daily breakdown."
    for offset in range(days_total):
        day = start + timedelta(days=offset)
        key = day if widget.dimension == "day" else (
            day - timedelta(days=day.weekday()) if widget.dimension == "week" else day.replace(day=1))
        buckets[key].append(by_day.get(day))
    rows = [(str(key), {"sales": complete_total(row.total_sales if row else None for row in values),
                       "orders": complete_total(row.orders if row else None for row in values)}) for key, values in sorted(buckets.items())]
    return "Account business reports", rows, "Buckets cover the selected dates only. Missing daily values leave the bucket unavailable."


def campaigns(readers, widget, start, end):
    grouped = defaultdict(list)
    names = {}
    for row in readers.facts(start, end):
        if scoped_campaign(widget, row.campaign_id, row.campaign_name):
            grouped[row.campaign_id].append(row)
            names[row.campaign_id] = row.campaign_name
    return "Daily campaign reports", [(names[k], ads_values(summarize(rows))) for k, rows in grouped.items()], (
        f"Reported campaign days only. Sales and orders use the configured {readers.delay}-day click window and may mature after import.")


def ad_breakdown(readers, widget, start, end):
    placement = widget.dataset is Dataset.PLACEMENT
    keyword = widget.dataset is Dataset.KEYWORD
    table = db.placement_metrics if placement else db.target_metrics
    c, campaign = table.c, db.campaigns.c
    if placement:
        dim, dim_key = db.placements, c.placement_id
        title = dim.c.placement
    elif keyword:
        dim, dim_key = db.keywords, c.keyword_id
        title = dim.c.keyword
    else:
        dim, dim_key = db.ad_groups, c.ad_group_id
        title = dim.c.group_key
    source, active = committed(table)
    source = source.join(db.campaigns, sa.and_(campaign.id == c.campaign_id, campaign.account_id == c.account_id)).join(
        dim, sa.and_(dim.c.id == dim_key, dim.c.account_id == c.account_id))
    stmt = sa.select(table, title.label("display_name"), campaign.campaign_key).select_from(source).where(
        c.currency == "INR", active, c.day >= start, c.end_day <= end, c.day == c.end_day)
    with Session(readers.engine) as session:
        account = find_account(session, readers.settings.mode)
        stmt = stmt.where(c.account_id == account)
        readers.guard(session, stmt)
        chosen = preferred(session.execute(stmt.order_by(c.id.desc())),
             lambda r: (r.campaign_id, r.placement_id, r.day) if placement else
                       (r.campaign_id, r.ad_group_id, r.keyword_id, r.target_id, r.day), readers.delay)
    grouped = defaultdict(list)
    aggregates = {(r.campaign_id, r.ad_group_id, r.day) for r in chosen if not placement and not keyword
                  and r.target_id is None and r.keyword_id is None}
    for row in chosen:
        if not scoped_campaign(widget, row.campaign_id, row.campaign_key):
            continue
        if not placement and not keyword and (row.campaign_id, row.ad_group_id, row.day) in aggregates and (
                row.keyword_id is not None or row.target_id is not None):
            continue
        key = row.display_name if placement else f"{row.campaign_key} / {row.display_name}"
        grouped[key].append(ad_fact(row, readers.delay))
    return ("Placement reports" if placement else "Daily targeting reports",
            [(key, ads_values(summarize(rows))) for key, rows in sorted(grouped.items())],
            "Only observed daily rows at this grain. Ratios use summed underlying measures.")


def terms(readers, widget, start, end):
    with Session(readers.engine) as session:
        account = find_account(session, readers.settings.mode)
        c = db.search_term_metrics.c
        readers.guard(session, sa.select(c.id).where(c.account_id == account, c.day >= start, c.end_day <= end))
        campaign = db.campaigns.c
        allowed = {r.id for r in session.execute(sa.select(campaign.id, campaign.campaign_key).where(campaign.account_id == account))
                   if scoped_campaign(widget, r.id, r.campaign_key)}
        observed = ads(session, account, start, end, readers.delay)
    grouped = defaultdict(list)
    for term, observations in observed.items():
        key = term
        if widget.dataset is Dataset.BRAND:
            key = "Branded" if any(contains(normalized(term), normalized(brand)) for brand in widget.brand_terms) else "Non-branded"
        for _, row in observations:
            if row.campaign_id in allowed:
                grouped[key].append(ad_fact(row, readers.delay))
    rows = [(key, ads_values(summarize(items))) for key, items in grouped.items()]
    rows.sort(key=lambda item: (-(item[1]["spend"] or 0), item[0]))
    note = "Search term grouping uses non-overlapping imported periods with no extrapolation."
    if widget.dataset is Dataset.BRAND:
        note += " Branded status uses the configured phrases against customer search terms."
    return "Search-term reports", rows, note


def profitability(readers, widget, start, end):
    report = readers.profit_report(start, end)
    rows = []
    if widget.dataset is Dataset.ASIN:
        for item in report.asins:
            if scoped_product(widget, item.asin, *item.skus):
                m = item.metrics
                rows.append((item.asin, {"net": m.get("net_sales"), "contribution": m.get("contribution_after_ads"),
                                        "spend": m.get("ads_spend"), "tacos": m.get("tacos_pct")}))
    else:
        for item in report.products:
            if scoped_product(widget, item.sku, item.asin):
                m = item.metrics
                rows.append((item.sku, {"net": m.net_sales, "contribution": m.contribution_after_ads,
                                       "spend": m.ads_spend, "tacos": m.tacos_pct}))
    rows.sort(key=lambda row: (row[1]["contribution"] is None, -(row[1]["contribution"] or 0)))
    return "Profit Intelligence", rows, "Contribution depends on recorded costs, refunds and GST treatment. Missing inputs stay unavailable."


def stock(readers, widget, start, end):
    with Session(readers.engine) as session:
        account = find_account(session, readers.settings.mode)
        products = inventory(session, account, end, include_history=False)
    rows = []
    for item in products:
        if not scoped_product(widget, item["sku"], item["asin"]) or not item["stock"] or not item["fresh"]:
            continue
        values = {k: item["stock"][k] for k in ("available", "reserved", "inbound")}
        values["cover"] = Decimal(str(item["coverage_days"])) if item["coverage_days"] is not None else None
        rows.append((item["sku"], values))
    return "Inventory Intelligence", rows, "Latest fresh snapshot on or before the period end. Stock cover is an estimate."


def budgets(readers, widget, start, end):
    source, active = committed(db.campaign_budgets)
    c, a = db.campaign_budgets.c, db.campaigns.c
    source = source.join(db.campaigns, sa.and_(a.account_id == c.account_id, a.id == c.campaign_id))
    facts = {(r.campaign_id, r.day): r for r in readers.facts(start, end)}
    with Session(readers.engine) as session:
        account = find_account(session, readers.settings.mode)
        query = sa.select(c.day, c.daily_budget, a.id, a.campaign_key).select_from(source).where(
            c.account_id == account, active, c.currency == "INR", c.day == c.end_day,
            c.day.between(start, end), c.daily_budget > 0).order_by(c.id.desc())
        readers.guard(session, query)
        matched = defaultdict(dict)
        for day, budget, identifier, key in session.execute(query):
            fact = facts.get((str(identifier) if readers.manual else key, day))
            if fact and fact.spend_minor is not None and scoped_campaign(widget, identifier, key, fact.campaign_name):
                matched[fact.campaign_name, identifier].setdefault(day, (budget, Decimal(fact.spend_minor) / 100))
    rows = []
    for (name, _), values in matched.items():
        total = sum(item[0] for item in values.values())
        spend = sum(item[1] for item in values.values())
        rows.append((name, {"budget": total, "spend": spend, "usage": ratio(spend, total, 100), "days": len(values)}))
    return "Daily spend and reported budgets", rows, "Only matched dates with a positive budget are included. Utilization is observational."


def waste(readers, widget, start, end):
    period = Period(start, end, start, end, False)
    evidence = readers.waste(period, Question(question="Review waste", campaign=widget.campaign or None))
    return evidence.source, [(item["name"], item) for item in evidence.rows], evidence.summary + " " + evidence.caveat


def activity(readers, widget, start, end):
    first = datetime.combine(start, time.min, IST).astimezone(timezone.utc)
    last = datetime.combine(end + timedelta(days=1), time.min, IST).astimezone(timezone.utc)
    counts = Counter()
    with Session(readers.engine) as session:
        account = find_account(session, readers.settings.mode)
        for table, timestamp, status, name in (
            (db.approval_requests, "requested_at", "state", "Approval"),
            (db.execution_records, "created_at", "state", "Execution"),
            (db.daypart_jobs, "slot", "status", "Dayparting"),
            (db.report_runs, "slot", "status", "Scheduled report"),
        ):
            c = table.c
            query = sa.select(c[status], sa.func.count(c.id)).where(
                c.account_id == account, c[timestamp] >= first, c[timestamp] < last).group_by(c[status])
            for state, amount in session.execute(query):
                counts[name + " · " + state.replace("_", " ")] = amount
    return "Scoped automation and report ledgers", [(key, {"count": amount}) for key, amount in sorted(counts.items())], (
        "Each workflow counts its own records. Local approval, simulation and execution history are shown separately.")
