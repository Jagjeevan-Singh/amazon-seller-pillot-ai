"""Inventory forecasting and contribution-based price scenarios."""
from datetime import timedelta
from decimal import Decimal, ROUND_CEILING
from math import ceil, sqrt
from statistics import mean, stdev

from pydantic import BaseModel, ConfigDict, Field, model_validator
from scipy.stats import t

from sellerpilot.domain.profit import (
    Component, Observation, VARIABLE, difference, resolve_cost, tax_exclusive,
)

CENT = Decimal(".01")
HUNDRED = Decimal(100)
ZERO = Decimal(0)


class SettingsModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StockPolicy(SettingsModel):
    lead_days: int = Field(default=14, ge=1, le=120)
    review_days: int = Field(default=7, ge=1, le=60)
    confidence: int = Field(default=90, ge=80, le=99)
    critical_days: int = Field(default=7, ge=1, le=60)
    excess_days: int = Field(default=60, ge=10, le=365)
    critical_units: int = Field(default=5, ge=0, le=10000)
    recovery_days: int = Field(default=2, ge=0, le=7)

    @model_validator(mode="after")
    def thresholds(self):
        if self.excess_days <= self.critical_days:
            raise ValueError("Excess coverage must exceed critical coverage.")
        return self


class PriceScenario(SettingsModel):
    price: Decimal = Field(gt=0, le=1_000_000, decimal_places=2)
    target_margin: Decimal = Field(default=Decimal("15"), ge=0, lt=100, decimal_places=2)
    price_basis: str = Field(default="inclusive", pattern=r"^(inclusive|exclusive)$")
    planned_units: int | None = Field(default=None, ge=1, le=10_000_000)
    planned_orders: int | None = Field(default=None, ge=1, le=10_000_000)
    ad_cost_per_unit: Decimal | None = Field(default=None, ge=0, le=1_000_000, decimal_places=2)

    @model_validator(mode="after")
    def volume(self):
        if (self.planned_units is None) != (self.planned_orders is None):
            raise ValueError("Enter planned units and orders together.")
        if self.planned_units is not None and self.planned_orders > self.planned_units:
            raise ValueError("Planned orders cannot exceed units.")
        return self


def forecast(sales, stocks, as_of, policy):
    """Use only contiguous daily units and exclude observed stockouts from the fitted mean."""
    end = max((day for day, units in sales.items() if units is not None and day < as_of), default=as_of - timedelta(days=4))
    start = end - timedelta(days=27)
    training = []
    demand_day = end
    while (as_of - demand_day).days <= 3 and end >= start and sales.get(end) is not None:
        if not stocks.get(end) or stocks[end]["available"] != 0:
            training.append(sales[end])
        end -= timedelta(days=1)
    recent = sorted(stocks, reverse=True)
    latest = stocks[recent[0]] if recent else {}
    available, inbound = latest.get("available"), latest.get("inbound")
    fresh = bool(recent and (as_of - recent[0]).days <= 7)
    interrupted = any(stocks[day]["available"] == 0 and (as_of - day).days <= policy.recovery_days
                      for day in recent)
    result = {
        "velocity": None, "velocity_interval": None, "coverage_days": None, "coverage_interval": None,
        "reorder_point": None, "safety_stock": None, "replenishment": None, "forecast_days": len(training),
        "confidence": policy.confidence, "fresh": fresh, "inventory_risk": "unavailable",
        "demand_through": demand_day if sales else None,
        "method": "Trailing daily mean with Student-t predictive uncertainty through lead time",
    }
    if len(training) >= 14:
        velocity = mean(training)
        deviation = stdev(training)
        z = t.ppf(policy.confidence / 100, len(training) - 1)
        half = t.ppf((1 + policy.confidence / 100) / 2, len(training) - 1) * deviation / sqrt(len(training))
        low, high = max(0, velocity - half), velocity + half

        def buffer(days):
            return z * deviation * sqrt(days + days ** 2 / len(training))

        lead_buffer = buffer(policy.lead_days)
        target_days = policy.lead_days + policy.review_days
        result.update(
            velocity=round(velocity, 2), velocity_interval=[round(low, 2), round(high, 2)],
            safety_stock=ceil(lead_buffer), reorder_point=ceil(velocity * policy.lead_days + lead_buffer),
        )
        if available is not None and fresh:
            if velocity:
                result["coverage_days"] = round(available / velocity, 1)
                result["coverage_interval"] = [round(available / high, 1), round(available / low, 1) if low else None]
            if inbound is not None:
                result["replenishment"] = max(0, ceil(velocity * target_days + buffer(target_days)) - available - inbound)
    cover = result["coverage_days"]
    conservative_cover = result["coverage_interval"][0] if result["coverage_interval"] else None
    if fresh and available is not None:
        if available == 0:
            risk = "out_of_stock"
        elif interrupted:
            risk = "recovering"
        elif available <= policy.critical_units or (conservative_cover is not None and conservative_cover <= policy.critical_days):
            risk = "critical"
        elif cover is not None and cover >= policy.excess_days:
            risk = "excess"
        elif result["reorder_point"] is not None and available <= result["reorder_point"]:
            risk = "reorder"
        else:
            risk = "stable" if cover is not None else "limited_evidence"
        result["inventory_risk"] = risk
    return result


def cash(value):
    return value.quantize(CENT) if value is not None else None


def price_evaluation(scenario, observation, profile):
    """Hold volume/fee schedule fixed and solve for the lowest safe paise."""
    units = scenario.planned_units if scenario.planned_units is not None else observation.units
    orders = scenario.planned_orders if scenario.planned_orders is not None else observation.orders
    unavailable = {"minimum_price": None, "net_sales": None, "contribution": None, "margin_pct": None,
                   "qualified": False, "reason": None, "units": units, "orders": orders}
    if units is None or units <= 0 or orders is None or not ZERO < orders <= units:
        return {**unavailable, "reason": "Supply planning volumes or import complete SKU units and orders."}
    if scenario.price_basis == "inclusive" and profile.sales_gst_rate_pct is None:
        return {**unavailable, "reason": "Confirm the output GST rate in Profit Intelligence for tax-inclusive prices."}
    if scenario.ad_cost_per_unit is None:
        if observation.ad_spend is None or not observation.units:
            return {**unavailable, "reason": "Provide a tax-adjusted ad cost per unit or complete observed ad spend."}
        ads_per_unit = profile.ad_cost_tax.cost(observation.ad_spend) / observation.units
    else:
        ads_per_unit = scenario.ad_cost_per_unit

    planned = Observation(units=Decimal(units), orders=Decimal(orders), days=observation.days,
                          imported_unit=observation.imported_unit)
    used = (*VARIABLE, Component.DISCOUNTS, Component.REFUNDS)
    if any(profile.costs.get(component) is not None and profile.costs[component].method == "settlement" for component in used):
        return {**unavailable, "reason": "Settlement totals do not identify future unit cost behavior. Enter a forward cost profile."}

    def estimate(price):
        gross = tax_exclusive(price * planned.units, scenario.price_basis, profile.sales_gst_rate_pct)
        discount = resolve_cost(Component.DISCOUNTS, profile, planned, gross, "scenario").amount
        discounted = difference(gross, discount)
        refund = resolve_cost(Component.REFUNDS, profile, planned, discounted, "scenario").amount
        net = difference(discounted, refund)
        costs = [resolve_cost(component, profile, planned, net, "scenario").amount for component in VARIABLE]
        if net is None or any(cost is None for cost in costs):
            return None
        profit = net - sum(costs, ZERO) - ads_per_unit * planned.units
        return net, profit

    desired = scenario.target_margin / HUNDRED
    current = estimate(scenario.price)
    if current is None:
        return {**unavailable, "reason": "Forward product costs, discounts and refunds must be complete or explicitly zero."}

    def qualifies(computed):
        return computed[0] > ZERO and computed[1] >= computed[0] * desired

    low, high = 1, 100000000
    minimum = None
    if qualifies(estimate(Decimal(high) / HUNDRED)):
        while low < high:
            mid = (low + high) // 2
            if qualifies(estimate(Decimal(mid) / HUNDRED)):
                high = mid
            else:
                low = mid + 1
        minimum = (Decimal(low) / HUNDRED).quantize(CENT, rounding=ROUND_CEILING)
    net, profit = current
    return {**unavailable, "minimum_price": minimum, "net_sales": cash(net), "contribution": cash(profit),
            "margin_pct": cash(HUNDRED * profit / net) if net > 0 else None,
            "qualified": qualifies(current) and minimum is not None, "ad_cost_per_unit": cash(ads_per_unit),
            "reason": "Fixed planning volume. No demand or competitor response assumed." if minimum is not None
            else "The margin target is infeasible within the supported price range and recorded costs."}
