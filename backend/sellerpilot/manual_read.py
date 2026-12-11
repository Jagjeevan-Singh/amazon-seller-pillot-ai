"""Owner reporting reads from the normalized Manual dataset."""

from collections import defaultdict
from datetime import timedelta

import sqlalchemy as sa
from sqlalchemy.orm import Session

import sellerpilot.schema as db
from sellerpilot.config import Mode
from sellerpilot.dashboard import Business, BusinessDay, InventoryItem
from sellerpilot.domain.metrics import CampaignFact, complete_total, tacos
from sellerpilot.import_repository import find_account


CHANNELS = {"SP": "Sponsored Products", "SB": "Sponsored Brands", "SD": "Sponsored Display"}


class ManualRepository:
    def __init__(self, engine):
        self.engine = engine

    def daily_rows(self, start, end, attribution_days):
        facts, campaigns = db.daily_ad_metrics.c, db.campaigns.c
        joined = db.daily_ad_metrics.join(db.campaigns, sa.and_(
            campaigns.account_id == facts.account_id, campaigns.id == facts.campaign_id,
        ))
        with Session(self.engine) as session:
            account = find_account(session, Mode.MANUAL)
            rows = session.execute(sa.select(
                facts.day, facts.campaign_id, facts.campaign_name, campaigns.campaign_key, campaigns.ad_type,
                facts.spend, facts.sales, facts.impressions, facts.clicks, facts.orders,
                facts.attribution_days, facts.attribution_basis,
            ).select_from(joined).where(
                facts.account_id == account, facts.day.between(start, end), facts.day == facts.end_day,
            ).order_by(facts.day, facts.campaign_id, facts.id.desc()))
            chosen = {}
            for row in rows:
                key = (row.day, row.campaign_id)
                comparable = row.attribution_days == attribution_days and row.attribution_basis == "click"
                if key not in chosen or (comparable and not chosen[key][0]):
                    chosen[key] = (comparable, row)

        return [
            CampaignFact(
                spend_minor=row.spend * 100 if row.spend is not None else None,
                sales_minor=row.sales * 100 if comparable and row.sales is not None else None,
                impressions=row.impressions, clicks=row.clicks,
                orders=row.orders if comparable else None, day=row.day,
                campaign_id=str(row.campaign_id), campaign_name=row.campaign_name or row.campaign_key,
                campaign_type=CHANNELS[row.ad_type],
            )
            for comparable, row in chosen.values()
        ]

    def latest_fact_day(self):
        with Session(self.engine) as session:
            account = find_account(session, Mode.MANUAL)
            jobs = db.import_jobs.c
            return session.scalar(sa.select(sa.func.max(jobs.coverage_end)).where(
                jobs.account_id == account, jobs.status == "committed",
            ))

    def business(self, start, end, ad_rows):
        with Session(self.engine) as session:
            account = find_account(session, Mode.MANUAL)
            sales = db.sales_metrics.c
            selected = session.execute(sa.select(sales.day, sales.end_day, sales.sales, sales.orders).where(
                sales.account_id == account, sales.sku_id.is_(None), sales.asin_id.is_(None),
                sales.day >= start, sales.end_day <= end,
                sa.or_(sales.day == sales.end_day, sa.and_(sales.day == start, sales.end_day == end)),
            ).order_by(sales.day)).all()
        if not selected:
            return None
        daily = [row for row in selected if row.day == row.end_day]
        expected = (end - start).days + 1
        exact = next((row for row in selected if row.day != row.end_day), None)
        sales_total = exact.sales if exact else complete_total(row.sales for row in daily) if len(daily) == expected else None
        orders = exact.orders if exact else complete_total(row.orders for row in daily) if len(daily) == expected else None
        grouped = defaultdict(list)
        for row in ad_rows:
            grouped[row.day].append(row.spend_minor)
        spend = complete_total(row.spend_minor for row in ad_rows) if len(grouped) == expected else None
        return Business(
            total_sales=sales_total, contribution_profit=None, orders=orders, products=[],
            tacos_pct=tacos(spend, sales_total * 100 if sales_total is not None else None),
            series=[
                BusinessDay(
                    day=row.day, total_sales=row.sales, contribution_profit=None, orders=row.orders,
                    tacos_pct=tacos(complete_total(grouped[row.day]), row.sales * 100 if row.sales is not None else None),
                ) for row in daily
            ],
        )

    def inventory(self, as_of):
        stock, sku = db.inventory_levels.c, db.skus.c
        with Session(self.engine) as session:
            account = find_account(session, Mode.MANUAL)
            date = session.scalar(sa.select(sa.func.max(stock.day)).where(stock.account_id == account, stock.day <= as_of))
            if date is None:
                return [], None
            rows = session.execute(sa.select(sku.sku, stock.location, stock.available).select_from(
                db.inventory_levels.join(db.skus, sa.and_(sku.id == stock.sku_id, sku.account_id == stock.account_id))
            ).where(stock.account_id == account, stock.day == date).order_by(sku.sku)).all()
        by_sku = defaultdict(list)
        for row in rows:
            by_sku[row.sku].append(row)
        items = []
        for code, locations in by_sku.items():
            # A SKU total takes precedence. Warehouse/condition grain may overlap,
            # so only a single specific location is projected without a declared total.
            aggregate = next((row for row in locations if row.location == "Unspecified"), None)
            unique = locations[0] if len(locations) == 1 else None
            selected = aggregate or unique
            items.append(InventoryItem(
                sku=code, name=code, units=selected.available if selected else None, days_cover=None, status="unknown"
            ))
        return items, date

    def add_business(self, result, rows, start, end):
        prior_end = start - timedelta(days=1)
        prior_start = prior_end - (end - start)
        current = self.business(start, end, [row for row in rows if row.day >= start])
        previous = self.business(prior_start, prior_end, [row for row in rows if row.day < start])
        inventory, stock_date = self.inventory(end)
        return result.model_copy(update={
            "business": current,
            "previous_business": previous if current and current.total_sales is not None else None,
            "inventory": inventory,
            "inventory_date": stock_date,
        })
