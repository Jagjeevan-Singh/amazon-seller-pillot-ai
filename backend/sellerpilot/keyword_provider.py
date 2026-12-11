"""Read authorized, account-scoped keyword evidence and its original report lineage."""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
import re

import sqlalchemy as sa

from sellerpilot import schema as db
from sellerpilot.domain.autopilot import posterior
from sellerpilot.domain.keywords import evidence
from sellerpilot.domain.metrics import Fact, summarize, complete_total
from sellerpilot.domain.negation import normalized
from sellerpilot.profit_api import Window, build_report
from sellerpilot.profit_repository import ProfitRepository

SOURCES = {
    "sp_search_terms": "Amazon Ads search terms", "brand_analytics": "Brand Analytics",
    "search_query_performance": "Search Query Performance", "search_catalog_performance": "Search Catalog Performance",
    "keyword_recommendations": "Amazon Ads keyword recommendations", "research_catalog": "Authorized catalog import",
}


def refs(rows):
    return list(dict.fromkeys((r.job_id, r.row_no) for r in rows))


def reported(value, kind, rows, confidence="Reported"):
    return evidence(value, SOURCES.get(kind, kind), min((r.day for r in rows), default=None),
                    max((r.end_day for r in rows), default=None), confidence, refs(rows))


def catalog(session, account, demo):
    s, a, p = db.skus.c, db.asins.c, db.products.c
    source = db.skus.outerjoin(db.asins, sa.and_(s.asin_id == a.id, s.account_id == a.account_id)).outerjoin(
        db.products, sa.and_(s.product_id == p.id, s.account_id == p.account_id))
    return [{"id": r.id, "sku": r.sku, "asin": r.asin or (f"DEMO{i:06d}" if demo else None), "title": r.title}
            for i, r in enumerate(session.execute(sa.select(s.id, s.sku, a.asin, p.title).select_from(source)
                                                        .where(s.account_id == account).order_by(s.sku)), 1)]


def listing_text(session, account, sku_id):
    t = db.listing_versions.c
    kind = t.attributes["kind"].as_string()
    row = session.execute(sa.select(t.title, t.attributes, t.created_at).where(t.account_id == account,
                          t.sku_id == sku_id, sa.or_(kind.is_(None), kind == "existing"))
                          .order_by(t.version.desc()).limit(1)).one_or_none()
    if row is None:
        return "", None
    def flatten(value):
        if isinstance(value, str):
            return [value]
        if isinstance(value, (list, tuple)):
            return [line for item in value for line in flatten(item)]
        if isinstance(value, dict):
            return [line for item in value.values() for line in flatten(item)]
        return []
    attrs = row.attributes or {}
    attrs = attrs.get("content", attrs)
    return " ".join(flatten([row.title, attrs.get("bullets"), attrs.get("bullet_point"), attrs.get("description"),
                            attrs.get("product_description"), attrs.get("generic_keyword"), attrs.get("search_terms")])).strip()[:6000], row.created_at


def sources(session, account, start, end):
    data = defaultdict(list)
    for table, kinds in [(db.brand_queries, ["brand_analytics"]), (
            db.keyword_source_facts, [name for name in SOURCES if name not in {"sp_search_terms", "brand_analytics"}])]:
        a, t, job = db.asins.c, db.search_terms.c, db.import_jobs.c
        c = table.c
        source = table.join(db.import_jobs, sa.and_(c.job_id == job.id, c.account_id == job.account_id)).outerjoin(
            db.asins, sa.and_(c.asin_id == a.id, c.account_id == a.account_id)).outerjoin(
            db.search_terms, sa.and_(c.term_id == t.id, c.account_id == t.account_id))
        query = sa.select(table, a.asin, t.term, job.kind).select_from(source).where(c.account_id == account,
            job.kind.in_(kinds), job.status == "committed", c.day >= start, c.end_day <= end).order_by(c.end_day.desc(), c.id.desc())
        for r in session.execute(query):
            data[r.kind].append(r)
    return data


def ads(session, account, start, end, delay, sku_id=None, demo_skus=()):
    c, t, products = db.search_term_metrics.c, db.search_terms.c, db.advertised_products.c
    scope = db.search_term_metrics.join(db.search_terms, sa.and_(c.term_id == t.id, c.account_id == t.account_id))
    group_skus = defaultdict(set)
    if sku_id is not None:
        for group, sku in session.execute(sa.select(products.ad_group_id, products.sku_id).where(products.account_id == account)):
            group_skus[group].add(sku)
        if demo_skus:
            campaigns = list(session.scalars(sa.select(db.campaigns.c.id).where(db.campaigns.c.account_id == account)
                                                     .order_by(db.campaigns.c.id)))
            sample = {campaign: demo_skus[i % len(demo_skus)] for i, campaign in enumerate(campaigns)}
            for group, campaign in session.execute(sa.select(db.ad_groups.c.id, db.ad_groups.c.campaign_id)
                                                  .where(db.ad_groups.c.account_id == account)):
                if not group_skus[group]:
                    group_skus[group].add(sample.get(campaign))
    selected = defaultdict(dict)
    query = sa.select(db.search_term_metrics, t.term).select_from(scope).where(c.account_id == account,
        c.currency == "INR", c.day >= start, c.end_day <= end).order_by(c.id.desc())
    for r in session.execute(query):
        if sku_id is not None and group_skus[r.ad_group_id] != {sku_id}:
            continue
        term = normalized(r.term)
        if not term:
            continue
        grain = (r.campaign_id, r.ad_group_id, r.keyword_id, r.target_id)
        key = (grain, r.day, r.end_day)
        match = r.attribution_days == delay and r.attribution_basis == "click"
        existing = selected[term].get(key)
        if existing is None or (match and not existing[0]):
            selected[term][key] = match, r
    output = {}
    for term, items in selected.items():
        by_grain = defaultdict(list)
        summarized_groups = {(grain[0], grain[1], day, final) for (grain, day, final) in items if not (grain[2] or grain[3])}
        for (grain, day, final), fact in items.items():
            if (grain[2] or grain[3]) and (grain[0], grain[1], day, final) in summarized_groups:
                continue
            by_grain[grain].append(fact)
        output[term] = []
        for observations in by_grain.values():
            covered = set()
            # Prefer a non-overlapping partition. Never add a total to its component days.
            for matched, r in sorted(observations, key=lambda pair: (pair[1].end_day - pair[1].day, pair[1].day)):
                span = {(r.day + timedelta(days=i)) for i in range((r.end_day - r.day).days + 1)}
                if not covered & span:
                    output[term].append((matched, r))
                    covered |= span
    return output


def ad_metrics(rows, cutoff):
    observed = [r for _, r in rows]
    mature = [(matched, r) for matched, r in rows if r.end_day <= cutoff]
    def fact(matched, r):
        return Fact(r.spend * 100 if r.spend is not None else None, r.sales * 100 if matched and r.sales is not None else None,
                    r.impressions, r.clicks, r.orders if matched else None)
    completeness = "Reported rows only"
    costs = summarize([fact(False, r) for r in observed])
    conversions = summarize([fact(matched, r) for matched, r in mature])
    mature_rows = [r for _, r in mature]
    metrics = {"cpc": reported(costs.cpc, "sp_search_terms", observed, completeness),
               "clicks": reported(costs.clicks, "sp_search_terms", observed, completeness),
               "orders": reported(conversions.orders, "sp_search_terms", mature_rows, "Mature attribution"),
               "cvr": reported(conversions.cvr_pct, "sp_search_terms", mature_rows, "Mature attribution")}
    return metrics, mature, conversions


def profit_signals(engine, settings, today):
    end = today - timedelta(days=settings.attribution_days + 1)
    window = Window(start=end - timedelta(days=29), end=end)
    report = build_report(ProfitRepository(engine, settings), settings, window)
    return {item.sku_id: item.metrics.signal.maximum_ad_cost_per_order for item in report.products
            if item.metrics.signal.eligible and item.metrics.signal.maximum_ad_cost_per_order is not None}, window


def economics(metrics, mature, conversions, cpa, window):
    rows = [r for _, r in mature]
    if cpa is None or not conversions.clicks or conversions.clicks < 30 or conversions.orders is None or (
          conversions.orders > conversions.clicks) or conversions.cpc is None:
        return evidence(None, "Profit Intelligence + mature SKU-linked Ads"), False
    mean, low, high = posterior(conversions.orders, conversions.clicks, 4)
    cpc = sum((r.spend for r in rows), Decimal(0)) / conversions.clicks
    surplus = [round(cpa * Decimal(str(p)) - cpc, 2) for p in (mean, low, high)]
    measure = evidence({"estimate": str(surplus[0]), "lower": str(surplus[1]), "upper": str(surplus[2]),
                        "profile_start": window.start, "profile_end": window.end}, "Profit Intelligence + mature SKU-linked Ads",
                       min(r.day for r in rows), max(r.end_day for r in rows), "Estimate · 90% CVR interval", refs(rows))
    return measure, conversions.orders >= 3 and surplus[1] > 0


def targeting(session, account, asin):
    p, g, c = db.product_targets.c, db.ad_groups.c, db.campaigns.c
    joined = db.product_targets.join(db.ad_groups, sa.and_(p.ad_group_id == g.id, p.account_id == g.account_id)).join(
        db.campaigns, sa.and_(g.campaign_id == c.id, g.account_id == c.account_id))
    query = sa.select(p.id, p.expression, c.campaign_key, g.group_key).select_from(joined).where(
        p.account_id == account, p.expression.ilike("%" + asin + "%"))
    return [dict(r) for r in session.execute(query).mappings() if re.fullmatch(
        r'(?:asin\s*=\s*["\']?)?' + re.escape(asin) + r'["\']?', r["expression"].strip(), flags=re.I)]
