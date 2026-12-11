"""Scoped local evidence for campaign budgets and search-term planning."""
from calendar import monthrange
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta

import sqlalchemy as sa
from sqlalchemy.orm import Session

from sellerpilot import schema as db
from sellerpilot.autopilot_provider import measurements, paise, preferred
from sellerpilot.config import Mode
from sellerpilot.domain.autopilot import Row
from sellerpilot.domain.budget import CampaignEvidence
from sellerpilot.domain.metrics import complete_total
from sellerpilot.domain.negation import TermEvidence, normalized
from sellerpilot.operations_repository import inventory
from sellerpilot.profit_api import Window, build_report
from sellerpilot.profit_repository import ProfitRepository


@dataclass
class PlanningEvidence:
    campaigns: list[CampaignEvidence]
    terms: list[TermEvidence]
    groups: dict
    existing_keywords: dict
    catalog: dict
    spent: int | None
    remaining_days: int


class PlanningProvider:
    def __init__(self, engine, settings):
        self.engine = engine
        self.settings = settings

    def load(self, session: Session, account, today, include_terms=True):
        delay = self.settings.attribution_days
        demo = self.settings.mode == Mode.DEMO
        earliest = today - timedelta(days=delay + 90)
        first = today.replace(day=1)
        remaining = monthrange(today.year, today.month)[1] - today.day + 1
        scope = lambda table: table.c.account_id == account
        campaign_list = session.execute(sa.select(db.campaigns).where(scope(db.campaigns)).order_by(db.campaigns.c.id)).all()
        if not campaign_list:
            return PlanningEvidence([], [], {}, {}, {}, None, remaining)
        campaigns = {c.id: c for c in campaign_list}
        groups = {g.id: g for g in session.execute(sa.select(db.ad_groups).where(scope(db.ad_groups)))}
        associated = defaultdict(set)
        group_skus = defaultdict(set)
        ad = db.advertised_products.c
        for group, sku in session.execute(sa.select(ad.ad_group_id, ad.sku_id).where(ad.account_id == account)):
            associated[groups[group].campaign_id].add(sku)
            group_skus[group].add(sku)

        sku, product = db.skus, db.products
        catalog = {p.id: {"sku": p.sku, "title": p.title} for p in session.execute(sa.select(
            sku.c.id, sku.c.sku, product.c.title).select_from(sku.outerjoin(product, sa.and_(
                sku.c.product_id == product.c.id, sku.c.account_id == product.c.account_id))).where(scope(sku)).order_by(sku.c.sku))}
        if demo and catalog:
            for index, item in enumerate(campaign_list):
                promoted = list(catalog)[index % len(catalog)]
                if not associated[item.id]:
                    associated[item.id].add(promoted)
                for group in groups.values():
                    if item.id == group.campaign_id and not group_skus[group.id]:
                        group_skus[group.id].add(promoted)
                catalog[promoted]["title"] = catalog[promoted]["title"] or "Bold & Brew Instant Coffee"
        inventory_rows = {row["id"]: row for row in inventory(session, account, today, include_history=False) if row["fresh"]}
        stocks = {sku_id: row["stock"]["available"] for sku_id, row in inventory_rows.items()}

        end = today - timedelta(days=delay + 1)
        finance = build_report(ProfitRepository(self.engine, self.settings), self.settings,
                               Window(start=end - timedelta(days=29), end=end))
        cpas = {item.sku_id: paise(item.metrics.signal.maximum_ad_cost_per_order)
                for item in finance.products if item.metrics.signal.eligible}
        def snapshots(table):
            return session.execute(sa.select(table).where(scope(table), table.c.currency == "INR",
                table.c.day == table.c.end_day, table.c.day.between(earliest, today)).order_by(table.c.id.desc()))

        history, budgets, closed_spend = defaultdict(list), defaultdict(dict), {}
        campaign_rows = preferred(snapshots(db.daily_ad_metrics), lambda r: (r.campaign_id, r.day), delay)
        for row in campaign_rows:
            observation = measurements(row, delay)
            history[row.campaign_id].append(observation)
            if first <= row.day < today:
                closed_spend[row.campaign_id, row.day] = observation.spend
        for row in snapshots(db.campaign_budgets):
            if row.daily_budget is not None:
                budgets[row.campaign_id].setdefault(row.day, paise(row.daily_budget))
        if demo:
            for item in campaign_list:
                typical = sorted(r.spend for r in history[item.id] if r.spend is not None)
                default = max(10_000, typical[len(typical) // 2]) if typical else 10_000
                for idx in range(14):
                    d = today - timedelta(days=idx)
                    budgets[item.id].setdefault(d, default if idx % 3 == 0 else default * 6 // 5)
        expected = [(c.id, first + timedelta(days=i)) for c in campaign_list for i in range(today.day - 1)]
        spent = complete_total(closed_spend.get(pair) for pair in expected) if expected else 0
        evidence = []
        for item in campaign_list:
            skus = associated[item.id]
            single = next(iter(skus)) if len(skus) == 1 else None
            stock = stocks.get(single)
            if any(stocks.get(sku_id) == 0 for sku_id in skus):
                stock = 0
            risks = {inventory_rows[sku_id]["inventory_risk"] for sku_id in skus if sku_id in inventory_rows}
            risk = next((flag for flag in ("out_of_stock", "recovering", "critical") if flag in risks), None)
            evidence.append(CampaignEvidence(item.id, item.campaign_key, history[item.id], budgets[item.id], stock,
                                             cpas.get(single), item.campaign_key, item.ad_type, risk))
        mapped = {}
        for group_id, group in groups.items():
            campaign = campaigns[group.campaign_id]
            if campaign.ad_type == "SP":
                promoted = group_skus[group_id]
                mapped[group_id] = {"campaign": campaign.id, "campaign_key": campaign.campaign_key,
                                    "group_key": group.group_key,
                                    "sku": next(iter(promoted)) if len(promoted) == 1 else None}
        terms, existing = self.search_terms(session, account, snapshots, mapped, catalog, cpas, stocks, delay) if include_terms else ([], {})
        return PlanningEvidence(evidence, terms, mapped, existing, catalog, spent, remaining)

    @staticmethod
    def search_terms(session, account, snapshots, groups, catalog, cpas, stocks, delay):
        labels = dict(session.execute(sa.select(db.search_terms.c.id, db.search_terms.c.term)
                                     .where(db.search_terms.c.account_id == account)).all())
        rows, targeted, names, daily = defaultdict(list), defaultdict(set), {}, defaultdict(dict)
        for row in preferred(snapshots(db.search_term_metrics),
                             lambda r: (r.ad_group_id, r.term_id, r.keyword_id, r.target_id, r.day), delay):
            if row.ad_group_id not in groups:
                continue
            label = labels[row.term_id]
            key = row.ad_group_id, normalized(label)
            names.setdefault(key, label)
            daily[key, row.day].setdefault((row.keyword_id, row.target_id), measurements(row, delay))
        for (key, _), facts in daily.items():
            summary = facts.get((None, None))
            if summary is not None:
                rows[key].append(summary)
            else:
                rows[key].extend(facts.values())
            targeted[key].update(target for target in facts if target != (None, None))
        existing = defaultdict(set)
        known_negatives = defaultdict(set)
        for t in (db.keywords, db.negative_keywords):
            query = sa.select(t).where(t.c.account_id == account)
            for item in session.execute(query):
                target_groups = [item.ad_group_id] if item.ad_group_id is not None else [
                    key for key, scope in groups.items() if scope["campaign"] == item.campaign_id]
                for g in target_groups:
                    existing[g].add(normalized(item.keyword))
                    if t is db.negative_keywords and "phrase" in item.match_type.casefold():
                        known_negatives[g].add(normalized(item.keyword))
        evidence = []
        for (group, term), items in sorted(rows.items()):
            scope = groups[group]
            sku_id = scope["sku"]
            existing[group].update(phrase for phrase in known_negatives[group] if f" {phrase} " in f" {term} ")
            if any(f" {phrase} " in f" {term} " for phrase in known_negatives[group]):
                existing[group].add(term)
            product = catalog.get(sku_id, {})
            evidence.append(TermEvidence(names[group, term], scope["campaign"], group, sku_id,
                                          product.get("title") or "", items, cpas.get(sku_id), stocks.get(sku_id),
                                          scope["campaign_key"], scope["group_key"], len(targeted[group, term])))
        return evidence, existing
