from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import blake2s

from pydantic import BaseModel

from sellerpilot.config import Mode
from sellerpilot.domain.metrics import CampaignFact, money, tacos
from sellerpilot.service import Overview, overview


class BusinessTotals(BaseModel):
    total_sales: Decimal | None
    contribution_profit: Decimal | None
    orders: int | None
    tacos_pct: Decimal | None


class BusinessDay(BusinessTotals):
    day: date


class Product(BaseModel):
    sku: str
    name: str
    pack: str
    revenue: Decimal
    orders: int


class InventoryItem(BaseModel):
    sku: str
    name: str
    units: int | None
    days_cover: int | None
    status: str


class Business(BusinessTotals):
    series: list[BusinessDay]
    products: list[Product]


class Dashboard(BaseModel):
    current: Overview
    previous: Overview | None
    business: Business | None
    previous_business: Business | None
    inventory: list[InventoryItem]
    inventory_date: date | None = None
    latest_fact_day: date | None
    last_sync_at: datetime | None = None


# Fixtures model a fictional assortment. Cover is a synthetic snapshot, independent of the report window.
ASSORTMENT = (
    ("BB-CL100", "Classic Roast", "100 g · Instant coffee", 43, 575, 684, 27),
    ("BB-HZ100", "Hazelnut", "100 g · Instant coffee", 27, 645, 192, 12),
    ("BB-VA100", "French Vanilla", "100 g · Instant coffee", 18, 625, 54, 5),
    ("BB-DR200", "Dark Roast", "200 g · Instant coffee", 12, 1050, 360, 23),
)


def demo_business(rows: list[CampaignFact]) -> Business | None:
    if not rows:
        return None
    groups: dict[date, list[CampaignFact]] = defaultdict(list)
    for row in rows:
        groups[row.day].append(row)

    daily = []
    total_sales = total_profit = total_orders = product_spend = 0
    revenue = defaultdict(int)
    orders = defaultdict(int)
    for day, facts in sorted(groups.items()):
        invested = sum(fact.spend_minor for fact in facts)
        attributed = sum(fact.sales_minor for fact in facts)
        acquired = sum(fact.orders for fact in facts)
        extra = int.from_bytes(blake2s(day.isoformat().encode(), digest_size=2).digest(), "big") % 18
        daily_sales = daily_orders = 0
        allocated_ad_sales = allocated_ad_orders = 0
        for index, (sku, _, _, share, price, _, _) in enumerate(ASSORTMENT):
            organic_orders = (42 + extra + day.toordinal() % 13) * share // 100
            last = index == len(ASSORTMENT) - 1
            ad_sales = attributed - allocated_ad_sales if last else attributed * share // 100
            ad_orders = acquired - allocated_ad_orders if last else acquired * share // 100
            allocated_ad_sales += ad_sales
            allocated_ad_orders += ad_orders
            sales = ad_sales + organic_orders * price * 100
            units = ad_orders + organic_orders
            revenue[sku] += sales
            orders[sku] += units
            daily_sales += sales
            daily_orders += units
        # Sample COGS, marketplace fees, fulfilment and returns consume 57% of sales.
        contribution = daily_sales - (daily_sales * 57 // 100) - invested
        total_sales += daily_sales
        total_profit += contribution
        total_orders += daily_orders
        product_spend += invested
        daily.append(BusinessDay(
            day=day, total_sales=money(daily_sales), contribution_profit=money(contribution),
            orders=daily_orders, tacos_pct=tacos(invested, daily_sales),
        ))

    products = [
        Product(sku=sku, name=name, pack=pack, revenue=money(revenue[sku]), orders=orders[sku])
        for sku, name, pack, *_ in ASSORTMENT
    ]
    return Business(
        total_sales=money(total_sales), contribution_profit=money(total_profit),
        orders=total_orders, tacos_pct=tacos(product_spend, total_sales),
        series=daily, products=sorted(products, key=lambda p: p.revenue, reverse=True),
    )


def dashboard(
    rows: list[CampaignFact], mode: Mode, start: date, end: date,
    attribution: int, latest_fact_day: date | None,
) -> Dashboard:
    previous_end = start - timedelta(days=1)
    previous_start = previous_end - (end - start)
    current_rows = [row for row in rows if row.day >= start]
    previous_rows = [row for row in rows if row.day < start]
    expected_days = (end - start).days + 1
    comparable = (
        len({row.day for row in current_rows}) == expected_days
        and len({row.day for row in previous_rows}) == expected_days
    )
    inventory = [
        InventoryItem(sku=sku, name=name, units=units, days_cover=cover,
                      status="critical" if cover < 7 else "watch" if cover < 14 else "healthy")
        for sku, name, _, _, _, units, cover in ASSORTMENT
    ] if mode is Mode.DEMO and latest_fact_day else []
    return Dashboard(
        current=overview(current_rows, mode, start, end, attribution),
        previous=overview(previous_rows, mode, previous_start, previous_end, attribution) if comparable else None,
        business=demo_business(current_rows) if mode is Mode.DEMO else None,
        previous_business=demo_business(previous_rows) if comparable and mode is Mode.DEMO else None,
        inventory=inventory, inventory_date=latest_fact_day if inventory else None, latest_fact_day=latest_fact_day,
    )
