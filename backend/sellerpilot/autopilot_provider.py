"""Read provider for normalized Demo and Manual evidence. There is no network adapter."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from typing import Protocol

import sqlalchemy as sa
from sqlalchemy.orm import Session

from sellerpilot import schema as db
from sellerpilot.operations_repository import inventory
from sellerpilot.config import Mode
from sellerpilot.domain.autopilot import BidPoint, Evidence, Row
from sellerpilot.domain.metrics import complete_total
from sellerpilot.import_repository import find_account
from sellerpilot.manual_read import ManualRepository
from sellerpilot.profit_api import Window, build_report
from sellerpilot.profit_repository import ProfitRepository


class OptimizationProvider(Protocol):
    def load(self, today, observations, simulations, spend_verified) -> tuple[list[Evidence], list[dict], list[dict], int | None]:
        """Return account-scoped evidence, campaigns, SKUs, and observed today spend."""


def paise(value, rounding=ROUND_FLOOR):
    return int((Decimal(value) * 100).to_integral_value(rounding=rounding)) if value is not None else None


def measurements(row, attribution):
    matched = row.attribution_days == attribution and row.attribution_basis == "click"
    return Row(row.day, row.impressions, row.clicks, row.orders if matched else None,
               paise(row.spend, ROUND_CEILING), paise(row.sales) if matched else None)


def preferred(records, key, attribution):
    """Select a single attribution version per source grain and date."""
    selected = {}
    for row in records:  # sorted newest first
        identity = key(row)
        confidence = row.attribution_days == attribution and row.attribution_basis == "click"
        if identity not in selected or (confidence and not selected[identity][0]):
            selected[identity] = (confidence, row)
    return [row for _, row in selected.values()]


class LocalOptimizationProvider:
    def __init__(self, engine, settings):
        self.engine = engine
        self.settings = settings

    def load(self, today, observations, simulations, spend_verified):
        mode, window = self.settings.mode, self.settings.attribution_days
        demo = mode == Mode.DEMO
        first = today - timedelta(days=179)
        with Session(self.engine) as session:
            account = find_account(session, mode)
            campaigns = [dict(row) for row in session.execute(sa.select(
                db.campaigns.c.id, db.campaigns.c.campaign_key.label("label"), db.campaigns.c.ad_type
            ).where(db.campaigns.c.account_id == account).order_by(db.campaigns.c.id)).mappings()]
            skus = [dict(row) for row in session.execute(sa.select(db.skus.c.id, db.skus.c.sku).where(
                db.skus.c.account_id == account).order_by(db.skus.c.sku)).mappings()]
            catalog = {row["id"] for row in skus}
            if not campaigns:
                return [], campaigns, skus, None

            placement = db.placement_metrics
            placements = defaultdict(list)
            facts = preferred(session.execute(sa.select(placement, db.placements.c.placement).select_from(
                placement.join(db.placements, sa.and_(placement.c.account_id == db.placements.c.account_id,
                                                      placement.c.placement_id == db.placements.c.id))
            ).where(placement.c.account_id == account, placement.c.day == placement.c.end_day,
                    placement.c.day.between(today - timedelta(days=window + 30), today - timedelta(days=window + 1)))
              .order_by(placement.c.id.desc())), lambda row: (row.campaign_id, row.placement_id, row.day), window)
            placement_rows = defaultdict(list)
            for row in facts:
                placement_rows[(row.campaign_id, row.placement)].append(measurements(row, window))
            for (campaign, label), history in placement_rows.items():
                spend = complete_total(row.spend for row in history)
                sales = complete_total(row.sales for row in history)
                placements[campaign].append({"placement": label, "clicks": complete_total(row.clicks for row in history),
                                             "spend_paise": spend, "attributed_sales_paise": sales})

            stocks = {item["id"]: item for item in inventory(session, account, today, include_history=False) if item["fresh"]}

            if demo:
                candidates, today_spend = self._demo(session, account, campaigns, skus, first, today, window)
            else:
                candidates = self._manual(session, account, first, today, window)
                daily = ManualRepository(self.engine).daily_rows(today, today, window) if spend_verified else []
                today_spend = complete_total(row.spend_minor for row in daily)
        finance_end = today - timedelta(days=window + 1)
        finance = build_report(ProfitRepository(self.engine, self.settings), self.settings,
                               Window(start=finance_end - timedelta(days=29), end=finance_end))
        profit = {item.sku_id: item for item in finance.products}
        for e in candidates:
            manual = observations.get(e.key)
            if manual:
                e.bids = [BidPoint(point.day, point.bid) for point in manual.bids]
                e.multiplier_bps = manual.multiplier_bps
                e.brand = manual.brand
                e.excess_stock = manual.excess_stock
                if manual.sku_id in catalog:
                    e.sku = manual.sku_id
            if e.key in simulations:
                point = simulations[e.key]
                e.bids = [old for old in e.bids if old.day < point.day] + [BidPoint(point.day, point.bid)]
            e.placements = placements[e.campaign]
            if e.sku in stocks:
                item = stocks[e.sku]
                e.stock, e.stock_day = item["stock"]["available"], item["stock"]["day"]
                e.inventory_risk = item["inventory_risk"]
            economics = profit.get(e.sku)
            if economics:
                signal = economics.metrics.signal
                e.target_cpa = paise(signal.maximum_ad_cost_per_order)
                e.contribution = paise(signal.contribution_per_order_before_ads)
                if e.contribution is not None and economics.profile.sku_attribution_confirmed and economics.profile.incrementality_pct is not None:
                    e.break_even_cpa = int(e.contribution * economics.profile.incrementality_pct / 100)
                e.reported_sales_comparable = (
                    economics.profile.sku_attribution_confirmed and economics.profile.attributed_sales_tax_basis == "exclusive"
                    and not economics.profile.ad_cost_tax.recoverable_pct
                )
        return candidates, campaigns, skus, int(today_spend) if today_spend is not None else None

    def _manual(self, session, account, first, today, attribution):
        groups, products = db.ad_groups.c, db.advertised_products.c
        mappings = defaultdict(set)
        for group, sku in session.execute(sa.select(products.ad_group_id, products.sku_id).where(products.account_id == account)):
            mappings[group].add(sku)
        items = {}
        for table, field, prefix in ((db.keywords, "keyword", "keyword"), (db.product_targets, "expression", "target")):
            fields = table.c
            query = sa.select(fields.id, fields[field], groups.campaign_id, fields.ad_group_id)
            if "match_type" in fields:
                query = query.add_columns(fields.match_type)
            else:
                query = query.add_columns(sa.literal(None))
            for identifier, label, campaign, group, match in session.execute(query.select_from(
                table.join(db.ad_groups, sa.and_(fields.account_id == groups.account_id, fields.ad_group_id == groups.id))
            ).where(fields.account_id == account)):
                key = f"{prefix}:{identifier}"
                sku = next(iter(mappings[group])) if len(mappings[group]) == 1 else None
                items[key] = Evidence(key, label, campaign, sku, match)
        facts = db.target_metrics.c
        records = preferred(session.execute(sa.select(facts).where(facts.account_id == account, facts.day == facts.end_day,
                                                facts.day.between(first, today)).order_by(facts.id.desc())),
                            lambda row: (row.keyword_id or 0, row.target_id or 0, row.day), attribution)
        daily = defaultdict(list)
        for row in records:
            key = f"keyword:{row.keyword_id}" if row.keyword_id else f"target:{row.target_id}"
            if key in items:
                daily[(key, row.day)].append(measurements(row, attribution))
        for (key, day), entries in daily.items():
            items[key].rows.append(Row(day, *(complete_total(getattr(row, k) for row in entries)
                                              for k in ("impressions", "clicks", "orders", "spend", "sales"))))
        return list(items.values())

    def _demo(self, session, account, campaigns, skus, first, today, attribution):
        stats = db.daily_ad_metrics.c
        records = preferred(session.execute(sa.select(stats).where(stats.account_id == account, stats.day == stats.end_day,
                                              stats.day.between(first, today)).order_by(stats.id.desc())),
                            lambda row: (row.campaign_id, row.day), attribution)
        history = defaultdict(list)
        for row in records:
            history[row.campaign_id].append(measurements(row, attribution))
        result = []
        for i, campaign in enumerate(campaigns):
            identifier = campaign["id"]
            sku = skus[i % len(skus)]["id"] if skus else None
            for strategy, share in (("exact", 65), ("broad", 35)):
                key = f"demo:{identifier}:{strategy}"
                e = Evidence(key, f'{campaign["label"]} · {strategy}', identifier, sku, strategy,
                             brand="brand" in campaign["label"].lower(), multiplier_bps=11_500, excess_stock=(i % 2 == 0))
                e.bids = [BidPoint(today - timedelta(days=age), bid) for age, bid in ((110, 350), (78, 475), (46, 575))]
                for row in history[identifier]:
                    def allocate(value):
                        return value * share // 100 if value is not None else None
                    e.rows.append(Row(row.day, allocate(row.impressions), allocate(row.clicks),
                                      allocate(row.orders), allocate(row.spend), allocate(row.sales)))
                result.append(e)
        spent = complete_total(row.spend for entries in history.values() for row in entries if row.day == today)
        return result, spent
