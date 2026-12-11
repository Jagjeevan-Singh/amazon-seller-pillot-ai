from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from pydantic import BaseModel

PAISE = Decimal(100)
PRECISION = Decimal("0.01")


@dataclass(frozen=True)
class Fact:
    spend_minor: int | Decimal | None
    sales_minor: int | Decimal | None
    impressions: int | None
    clicks: int | None
    orders: int | None


@dataclass(frozen=True)
class CampaignFact(Fact):
    day: date
    campaign_id: str
    campaign_name: str
    campaign_type: str


class Metrics(BaseModel):
    spend: Decimal | None
    ad_sales: Decimal | None
    impressions: int | None
    clicks: int | None
    orders: int | None
    acos_pct: Decimal | None
    roas: Decimal | None
    ctr_pct: Decimal | None
    cpc: Decimal | None
    cvr_pct: Decimal | None


def money(paise: int | Decimal | None) -> Decimal | None:
    return (Decimal(paise) / PAISE).quantize(PRECISION, rounding=ROUND_HALF_UP) if paise is not None else None


def ratio(numerator, denominator, scale: int = 1) -> Decimal | None:
    if numerator is None or not denominator:
        return None
    return (Decimal(numerator) * scale / Decimal(denominator)).quantize(
        PRECISION, rounding=ROUND_HALF_UP
    )


def complete_total(values):
    items = list(values)
    return sum(items) if items and all(item is not None for item in items) else None


def tacos(spend, total_sales) -> Decimal | None:
    return ratio(spend, total_sales, 100)


def summarize(facts: Sequence[Fact]) -> Metrics:
    spend = complete_total(item.spend_minor for item in facts)
    sales = complete_total(item.sales_minor for item in facts)
    impressions = complete_total(item.impressions for item in facts)
    clicks = complete_total(item.clicks for item in facts)
    orders = complete_total(item.orders for item in facts)
    return Metrics(
        spend=money(spend),
        ad_sales=money(sales),
        impressions=impressions,
        clicks=clicks,
        orders=orders,
        acos_pct=ratio(spend, sales, 100),
        roas=ratio(sales, spend),
        ctr_pct=ratio(clicks, impressions, 100),
        cpc=ratio(Decimal(spend) / PAISE if spend is not None else None, clicks),
        cvr_pct=ratio(orders, clicks, 100),
    )
