"""Local campaign catalogue and reporting adapter for owned Amazon data."""
from collections import defaultdict
from datetime import timedelta
from typing import Protocol

import sqlalchemy as sa

from sellerpilot import schema as db
from sellerpilot.autopilot_provider import paise
from sellerpilot.config import Mode
from sellerpilot.domain.metrics import Fact, summarize
from sellerpilot.domain.negation import normalized
from sellerpilot.profit_api import Window, build_report
from sellerpilot.profit_repository import ProfitRepository


CHANNELS = {
    "SP": {"label": "Sponsored Products", "drafts": True, "bulk": True, "audiences": False,
           "detail": "Local hierarchy, planning and template exports."},
    "SB": {"label": "Sponsored Brands", "drafts": False, "bulk": False, "audiences": False,
           "detail": "Imported hierarchy and metrics. Creative and asset validation needs an authorized adapter."},
    "SD": {"label": "Sponsored Display", "drafts": False, "bulk": False, "audiences": False,
           "detail": "Imported hierarchy and metrics. Audience eligibility and creative management are unavailable."},
}


class CampaignReadProvider(Protocol):
    def load(self, session, account, start, end, today, *, performance=True): ...


def facts(rows, start, end, attribution, *, complete=False):
    selected = {}
    for r in rows:
        if start <= r.day <= r.end_day <= end:
            key = (r.day, r.end_day)
            matched = r.attribution_basis == "click" and r.attribution_days == attribution
            if key not in selected or (matched and not selected[key][0]):
                selected[key] = matched, r
    daily = [item for (day, last), item in selected.items() if day == last]
    if len(daily) == (end - start).days + 1:
        source = daily
    elif (start, end) in selected:
        source = [selected[start, end]]
    else:
        source = [] if complete else daily
    return summarize([Fact(r.spend * 100 if r.spend is not None else None,
                           r.sales * 100 if matched and r.sales is not None else None, r.impressions,
                           r.clicks, r.orders if matched else None) for matched, r in source]).model_dump(mode="json")


class LocalCampaignProvider:
    def __init__(self, engine, settings):
        self.engine = engine
        self.settings = settings

    def load(self, session, account, start, end, today, *, performance=True):
        demo = self.settings.mode is Mode.DEMO
        attr = self.settings.attribution_days
        size = (end - start).days + 1
        prior_start, prior_end = start - timedelta(days=size), start - timedelta(days=1)

        def scoped(table):
            return sa.select(table).where(table.c.account_id == account)

        def rows_by(table, key):
            result = defaultdict(list)
            if performance:
                for r in session.execute(scoped(table).where(table.c.day >= prior_start, table.c.end_day <= end,
                                                              table.c.currency == "INR").order_by(table.c.id.desc())):
                    result[key(r)].append(r)
            return result

        current = rows_by(db.daily_ad_metrics, lambda r: r.campaign_id)
        target_stats = rows_by(db.target_metrics, lambda r: ("keyword", r.keyword_id) if r.keyword_id else ("product", r.target_id))
        product_stats = rows_by(db.advertised_product_metrics, lambda r: r.advertised_id)
        budget_rows = defaultdict(list)
        for r in session.execute(scoped(db.campaign_budgets).where(db.campaign_budgets.c.day <= today,
            db.campaign_budgets.c.currency == "INR").order_by(db.campaign_budgets.c.day.desc(), db.campaign_budgets.c.id.desc())):
            budget_rows[r.campaign_id].append(r)

        bulk = db.bulk_operations
        # Draft imports are evidence of intent. Only rows without an Operation are read as state snapshots.
        snapshots = session.execute(scoped(bulk).where(bulk.c.currency == "INR", bulk.c.operation.is_(None),
            sa.or_(bulk.c.day.is_(None), bulk.c.day <= today))
            .order_by(bulk.c.day.desc().nulls_last(), bulk.c.id.desc())).all()
        snapshot = {}
        for r in snapshots:
            entity = r.entity.casefold()
            if entity == "campaign":
                key = ("campaign", r.campaign_id)
            elif entity == "ad group":
                key = ("group", r.ad_group_id)
            elif r.keyword_id:
                key = ("keyword", r.keyword_id)
            elif r.target_id:
                key = ("product", r.target_id)
            elif r.negative_keyword_id:
                key = ("negative", r.negative_keyword_id)
            else:
                continue
            snapshot.setdefault(key, r)

        asin = db.asins
        sku = db.skus
        catalog = {r.id: {"id": r.id, "sku": r.sku, "asin": r.asin} for r in session.execute(sa.select(
            sku.c.id, sku.c.sku, asin.c.asin).select_from(sku.outerjoin(asin, sa.and_(sku.c.asin_id == asin.c.id,
            sku.c.account_id == asin.c.account_id))).where(sku.c.account_id == account).order_by(sku.c.sku))}
        if demo:
            for number, item in enumerate(catalog.values(), 1):
                if item["asin"] is None:
                    item["asin"] = f"DEMO{number:06d}"
        economics_end = today - timedelta(days=attr + 1)
        finance_window = Window(start=economics_end - timedelta(days=29), end=economics_end)
        repo = ProfitRepository(self.engine, self.settings)
        finance = build_report(repo, self.settings, finance_window) if catalog else None
        for item in finance.products if finance else []:
            catalog[item.sku_id]["max_cpc_paise"] = item.metrics.signal.maximum_cpc_paise if item.metrics.signal.eligible else None
            catalog[item.sku_id]["target_margin_pct"] = str(item.profile.target_margin_pct)
        stock = defaultdict(list)
        inventory = db.inventory_levels
        for r in session.execute(scoped(inventory).where(inventory.c.day.between(today - timedelta(days=7), today))
                                 .order_by(inventory.c.day.desc(), inventory.c.id.desc())):
            if r.sku_id not in stock or r.day == stock[r.sku_id][0].day:
                stock[r.sku_id].append(r)
        for key, product in catalog.items():
            locations = {}
            for r in stock[key]:
                locations.setdefault(r.location, r.available)
            product["stock"] = locations.get("Unspecified") if "Unspecified" in locations else (
                next(iter(locations.values())) if len(locations) == 1 else None)

        groups = {}
        groups_by_campaign = defaultdict(list)
        for r in session.execute(scoped(db.ad_groups).order_by(db.ad_groups.c.id)):
            seen = snapshot.get(("group", r.id))
            group = {"id": r.id, "name": r.group_key, "external_id": r.group_key, "status": seen.state if seen else None,
                     "targets": [], "products": []}
            groups[r.id] = group
            groups_by_campaign[r.campaign_id].append(group)
        for table, kind, label, group_aware in (
            (db.keywords, "keyword", "keyword", True), (db.product_targets, "product", "expression", True),
            (db.negative_keywords, "negative", "keyword", False)
        ):
            for r in session.execute(scoped(table).order_by(table.c.id)):
                seen = snapshot.get((kind, r.id))
                target = {"id": r.id, "kind": kind, "name": getattr(r, label),
                          "match": getattr(r, "match_type", "product"), "status": seen.state if seen else None,
                          "external_id": seen.record_id if seen else None,
                          "bid_paise": paise(seen.bid) if seen else None,
                          "metrics": facts(target_stats[kind, r.id], start, end, attr)}
                if r.ad_group_id in groups:
                    groups[r.ad_group_id]["targets"].append(target)
                elif not group_aware:
                    target.update(campaign_level=True)
                    groups_by_campaign[r.campaign_id].append({"id": "negative-" + str(r.id), "name": "Campaign exclusions",
                        "external_id": None, "status": None, "targets": [target], "products": []})
        for a in session.execute(scoped(db.advertised_products).order_by(db.advertised_products.c.id)):
            product = catalog.get(a.sku_id, {})
            groups[a.ad_group_id]["products"].append({"id": a.id, "sku_id": a.sku_id, "sku": product.get("sku"),
                "asin": product.get("asin"), "metrics": facts(product_stats[a.id], start, end, attr)})
        prof_by_sku = {}
        if performance and catalog:
            view = build_report(repo, self.settings, Window(start=start, end=end))
            prof_by_sku = {p.sku_id: p.metrics.contribution_after_ads for p in view.products}
        campaigns = []
        for c in session.execute(scoped(db.campaigns).order_by(db.campaigns.c.id)):
            source = current[c.id]
            names = sorted((r for r in source if r.campaign_name), key=lambda r: (r.day, r.id), reverse=True)
            seen = snapshot.get(("campaign", c.id))
            budget = budget_rows[c.id][0] if budget_rows[c.id] else None
            amount = paise(budget.daily_budget) if budget else None
            if seen and seen.daily_budget is not None and (not budget or seen.day and seen.day >= budget.day):
                amount = paise(seen.daily_budget)
            if demo and amount is None and source:
                observations = sorted(r.spend for r in source if r.spend is not None)
                amount = paise(observations[len(observations) // 2]) if observations else None
            children = groups_by_campaign[c.id]
            for group in children:
                group["metrics"] = None  # Reports currently omit ad-group totals. Child measures have different grains.
            skus = {p["sku_id"] for group in children for p in group["products"] if p["sku_id"] is not None}
            product_id = next(iter(skus)) if len(skus) == 1 else None
            contribution = prof_by_sku.get(product_id)
            campaigns.append({"id": c.id, "external_id": c.campaign_key, "ad_type": c.ad_type,
                "name": names[0].campaign_name if names else c.campaign_key,
                "status": seen.state if seen else "enabled" if demo else None,
                "daily_paise": amount, "groups": children, "sku_ids": sorted(skus),
                "sku_contribution": str(contribution) if contribution is not None else None,
                "sku_contribution_scope": "All-channel contribution for the linked SKU" if contribution is not None else None,
                "metrics": facts(source, start, end, attr),
                "prior": facts(source, prior_start, prior_end, attr, complete=True)
                if any(value is not None for value in facts(source, start, end, attr, complete=True).values())
                else facts([], prior_start, prior_end, attr),
                "observed_day": seen.day.isoformat() if seen and seen.day else None})
        return {"campaigns": campaigns, "catalog": list(catalog.values()), "snapshot": snapshot,
                "attribution_days": attr, "start": start, "end": end}
