from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, Field

from sellerpilot.domain.profit import (
    ADJUSTMENTS, HUNDRED, Amount, Component, CostProfile, CostRule,
    Observation, Percent, calculate, divide, tax_exclusive,
)


class Scenario(BaseModel):
    model_config = {"extra": "forbid"}

    unit_price: Annotated[Amount, Field(le=100_000_000)]
    orders_without_incremental_ads: Annotated[Amount, Field(le=1_000_000_000)]
    units_per_order: Annotated[Amount, Field(gt=0, le=1000)]
    ad_clicks: Annotated[Amount, Field(le=10_000_000_000)]
    conversion_pct: Percent
    ad_spend: Amount
    incrementality_pct: Percent
    manufacturing_per_unit: Amount | None = None
    referral_pct: Percent | None = None
    fulfillment_per_order: Amount | None = None
    closing_per_order: Amount | None = None


def simulate(profile: CostProfile, baseline: Observation, scenario: Scenario):
    attributed_orders = scenario.ad_clicks * scenario.conversion_pct / HUNDRED
    incremental_orders = attributed_orders * scenario.incrementality_pct / HUNDRED
    orders = scenario.orders_without_incremental_ads + incremental_orders
    units = orders * scenario.units_per_order
    costs = {}
    unavailable = []
    for component, rule in profile.costs.items():
        if rule.method != "settlement":
            costs[component] = rule
            continue
        total = baseline.settled.get(component)
        if component in ADJUSTMENTS:
            total = tax_exclusive(total, profile.settlement_adjustment_tax_basis, profile.sales_gst_rate_pct)
        per_order = divide(total, baseline.orders)
        if per_order is None or per_order < 0:
            unavailable.append(component.value)
            continue
        costs[component] = CostRule(method="per_order", amount=per_order.quantize(Decimal("0.0001")), tax=rule.tax)

    for component, method, amount in (
        (Component.MANUFACTURING, "per_unit", scenario.manufacturing_per_unit),
        (Component.REFERRAL, "percent_sales", scenario.referral_pct),
        (Component.FULFILLMENT, "per_order", scenario.fulfillment_per_order),
        (Component.CLOSING, "per_order", scenario.closing_per_order),
    ):
        if amount is not None:
            costs[component] = CostRule(method=method, amount=amount)
            if component.value in unavailable:
                unavailable.remove(component.value)

    simulated_profile = profile.model_copy(update={
        "costs": costs,
        "revenue_basis": "gross",
        "incrementality_pct": scenario.incrementality_pct,
        "attributed_sales_tax_basis": profile.sales_tax_basis,
        "sku_attribution_confirmed": True,
    })
    observation = Observation(
        days=baseline.days, revenue=scenario.unit_price * units, orders=orders, units=units, ad_spend=scenario.ad_spend,
        ad_attributed_sales=scenario.unit_price * scenario.units_per_order * attributed_orders,
        ad_attributed_orders=attributed_orders, ad_clicks=scenario.ad_clicks,
        sales_source="scenario", ads_source="scenario", imported_unit=baseline.imported_unit,
    )
    result = calculate(observation, simulated_profile, estimated_source="scenario")
    if unavailable:
        result.warnings.append("Historical settlement amounts could not be converted to a scenario unit cost for: " + ", ".join(unavailable))
    return {
        "observation": observation, "metrics": result,
        "estimated_incremental_orders": incremental_orders,
        "estimated_total_orders": orders,
    }
