"""Deterministic bidding and observational replay. Money is in integer paise."""

from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import StrEnum
from math import ceil, floor, log
from typing import Annotated, Literal

from pydantic import BaseModel, Field
from scipy.stats import beta, linregress


class Strategy(StrEnum):
    PROFIT = "profit_maximization"
    ACOS = "acos_reduction"
    GROWTH = "profitable_sales_growth"
    LAUNCH = "product_launch"
    AWARENESS = "brand_awareness"
    DEFENSE = "brand_defense"
    CLEARANCE = "inventory_clearance"
    CUSTOM = "custom"


class Automation(StrEnum):
    OFF = "off"
    ANALYSIS = "analysis_only"
    RECOMMEND = "recommendation_only"
    APPROVAL = "approval_required"
    RESTRICTED = "restricted_automatic"


Pct = Annotated[int, Field(ge=1, le=50)]
Money = Annotated[int, Field(ge=1, le=100_000_000_000)]


class Rule(BaseModel):
    model_config = {"extra": "forbid"}

    strategy: Strategy = Strategy.PROFIT
    lookback_days: int = Field(30, ge=7, le=90)
    min_clicks: int = Field(40, ge=10, le=10_000)
    target_acos_pct: float = Field(25, gt=0, le=100)
    increase_pct: Pct = 10
    decrease_pct: Pct = 10
    min_bid: Money = 100
    max_bid: Money = 20_000
    cooldown_days: int = Field(3, ge=1, le=60)
    conversion_prior_pct: float = Field(4, gt=0, lt=100)
    exploration_daily_paise: int = Field(0, ge=0, le=100_000_000)
    custom_goal: Literal["profit", "efficiency", "reach"] = "profit"


# Objective, scale threshold as a fraction of the prudent CPC, and whether cold starts may explore.
OBJECTIVES = {
    Strategy.PROFIT: ("profit", .72, False), Strategy.ACOS: ("efficiency", .55, False),
    Strategy.GROWTH: ("profit", .88, False), Strategy.LAUNCH: ("reach", .90, True),
    Strategy.AWARENESS: ("reach", .85, True), Strategy.DEFENSE: ("reach", .80, True),
    Strategy.CLEARANCE: ("profit", .92, True), Strategy.CUSTOM: ("profit", .75, False),
}


@dataclass(frozen=True)
class Row:
    day: date
    impressions: int | None
    clicks: int | None
    orders: int | None
    spend: int | None
    sales: int | None


@dataclass(frozen=True)
class BidPoint:
    day: date
    bid: int


@dataclass
class Evidence:
    key: str
    label: str
    campaign: int
    sku: int | None = None
    match: str | None = None
    brand: bool = False
    rows: list[Row] = field(default_factory=list)
    placements: list[dict] = field(default_factory=list)
    bids: list[BidPoint] = field(default_factory=list)
    multiplier_bps: int | None = None
    stock: int | None = None
    excess_stock: bool = False
    stock_day: date | None = None
    target_cpa: int | None = None
    break_even_cpa: int | None = None
    contribution: int | None = None
    reported_sales_comparable: bool = False
    inventory_risk: str | None = None


def total(rows, attr):
    values = [getattr(row, attr) for row in rows]
    return sum(values) if values and all(value is not None for value in values) else None


def posterior(orders, clicks, prior_pct):
    prior = prior_pct / 100
    a = 20 * prior + orders
    b = 20 * (1 - prior) + clicks - orders
    low, high = beta.ppf([.05, .95], a, b)
    return a / (a + b), float(low), float(high)


def response_fit(rows, bids):
    """Fit click elasticity only on distinct, well-observed actual bid regimes."""
    points = []
    for i, point in enumerate(bids):
        end = bids[i + 1].day if i + 1 < len(bids) else date.max
        active = [row for row in rows if point.day <= row.day < end]
        clicks = total(active, "clicks")
        if len(active) >= 4 and clicks is not None and clicks >= 20:
            points.append((point.bid, clicks / len(active)))
    if len({bid for bid, _ in points}) < 3:
        return None
    fit = linregress([log(bid) for bid, _ in points], [log(clicks) for _, clicks in points])
    if not 0 < fit.slope <= 2 or fit.rvalue ** 2 < .5:
        return None
    return {"elasticity": round(fit.slope, 3), "r_squared": round(fit.rvalue ** 2, 3),
            "regimes": len(points), "diminishing_returns": fit.slope < 1}


def effects(current, proposed, cpc, clicks_per_day, model, cvr, cpa, ceiling):
    elasticity = model["elasticity"] if model else 0
    next_clicks = clicks_per_day * (proposed / current) ** elasticity
    change = next_clicks - clicks_per_day
    new_cpc = min(ceiling, cpc * proposed / current)
    spend = next_clicks * new_cpc - clicks_per_day * cpc
    values = [round(change * probability * cpa - spend) for probability in cvr]
    return {"modeled_contribution_delta_paise_per_day": values[0],
            "lower_paise_per_day": min(values), "upper_paise_per_day": max(values),
            "spend_delta_paise_per_day": round(spend),
            "expected_click_delta_per_day": round(change, 2),
            "basis": "Conditional scenario. Interval reflects CVR uncertainty only; bid effects are unproven."}


def recommend(e, rule, today, delay, spent, budget, blocked=None):
    end = today - timedelta(days=delay + 1)
    start = end - timedelta(days=rule.lookback_days - 1)
    rows = [row for row in e.rows if start <= row.day <= end]
    bids = sorted((point for point in e.bids if point.day <= today), key=lambda point: point.day)
    current = bids[-1].bid if bids else None
    impressions, clicks, orders, spend, sales = [total(rows, metric) for metric in (
        "impressions", "clicks", "orders", "spend", "sales")]
    cv = None if clicks is None or orders is None or orders > clicks else posterior(orders, clicks, rule.conversion_prior_pct)
    cpc = spend / clicks if clicks and spend is not None else None
    acos = spend / sales * 100 if sales and spend is not None else None
    fit = response_fit(rows, bids)
    objective, throttle, can_explore = OBJECTIVES[rule.strategy]
    if rule.strategy == Strategy.CUSTOM:
        objective = rule.custom_goal
        can_explore = objective == "reach"
    # ACoS objective uses tax-aligned ad sales per attributed order only when confirmed.
    cpa = e.target_cpa
    if objective == "efficiency":
        cpa = min(cpa, floor(sales / orders * rule.target_acos_pct / 100)) if (
            cpa is not None and sales and orders and e.reported_sales_comparable) else None
    cap = floor(cpa * cv[1] * 10_000 / e.multiplier_bps) if cpa is not None and cv and e.multiplier_bps else None
    safety = {
        "minimum_bid_paise": rule.min_bid, "maximum_bid_paise": rule.max_bid,
        "maximum_increase_pct": rule.increase_pct, "maximum_reduction_pct": rule.decrease_pct,
        "cooldown_days": rule.cooldown_days, "max_effective_bid_multiplier_bps": e.multiplier_bps,
        "daily_account_limit_paise": budget, "account_spend_plus_reserved_paise": spent,
        "max_profitable_cpc_paise": floor(cpa * cv[1]) if cpa is not None and cv else None,
        "profitable_base_cap_paise": cap, "exploration_daily_paise": rule.exploration_daily_paise,
    }
    result = {
        "target": e.key, "label": e.label, "campaign": e.campaign, "sku": e.sku, "strategy": rule.strategy.value,
        "action": "hold", "current_paise": current, "proposed_paise": current, "reason": "",
        "period": {"start": start.isoformat(), "end": end.isoformat(), "delay_days": delay},
        "evidence": {"days": len(rows), "clicks": clicks, "conversions": orders, "impressions": impressions,
                     "spend_paise": spend, "attributed_sales_paise": sales, "acos_pct": acos, "cpc_paise": cpc,
                     "stock": e.stock, "stock_day": e.stock_day.isoformat() if e.stock_day else None,
                     "inventory_risk": e.inventory_risk,
                     "match_type": e.match, "placement_context": e.placements,
                     "bid_regimes": len(bids), "contribution_per_order_paise": e.contribution,
                     "target_cpa_paise": cpa, "response_fit": fit},
        "conversion_posterior": dict(zip(("mean", "low", "high"), cv)) if cv else None,
        "confidence": "insufficient", "effect": None, "safety": safety, "approval_required": False,
    }
    def hold(reason):
        result["reason"] = reason
        return result

    if blocked:
        return hold(blocked)
    if rule.min_bid > rule.max_bid:
        return hold("The minimum bid exceeds the maximum bid.")
    if e.stock == 0:
        return hold("Stock shortage. Review pausing this target; bid changes are withheld.")
    if e.inventory_risk == "recovering":
        return hold("Hold bid changes while the product recovers from a recent stock interruption.")
    if spent is not None and budget is not None and spent >= budget:
        return hold("The daily account limit is reached. Review account spend before changing bids.")
    if e.contribution is not None and e.contribution <= 0:
        return hold("Contribution before advertising is nonpositive. Review pricing and costs.")
    if cpa is None or cpa <= 0 or e.break_even_cpa is None:
        return hold("Reliable product costs, a positive target CPA and matching attribution are required.")
    if current is None or not e.multiplier_bps:
        return hold("Record the current bid and maximum effective placement/dynamic multiplier.")
    if (today - bids[-1].day).days < rule.cooldown_days:
        return hold("A bid observation or change is inside the cooldown period.")
    unknown_stock = e.stock is None or e.stock_day is None or (today - e.stock_day).days > 7
    if rule.strategy == Strategy.DEFENSE and not e.brand:
        return hold("Brand Defense requires an operator-classified branded target.")
    if rule.strategy == Strategy.CLEARANCE and not e.excess_stock:
        return hold("Inventory Clearance requires operator-confirmed excess stock.")
    sparse = clicks is None or clicks < rule.min_clicks or cv is None or len(rows) < 3 or cpc is None
    # An explicit experimental cap never consumes the optimistic end of the posterior.
    if sparse:
        if e.inventory_risk == "critical":
            return hold("Critical inventory cover blocks bid growth and exploration.")
        if (not can_explore or not rule.exploration_daily_paise or clicks is None or clicks >= rule.min_clicks
                or cv is None or unknown_stock or not cap or cap <= current
                or spent is None or budget is None):
            return hold("Collect more mature, complete click and conversion evidence before changing the bid.")
        upper = min(rule.max_bid, cap, floor(current * (100 + min(5, rule.increase_pct)) / 100))
        reserve = max(1, (clicks + max(1, len(rows)) - 1) // max(1, len(rows))) * ((upper * e.multiplier_bps + 9999) // 10_000)
        if upper <= current or reserve > min(rule.exploration_daily_paise, budget - spent):
            return hold("The experimental traffic reserve exceeds the available exploration or account allowance.")
        if upper < rule.min_bid or current < rule.min_bid:
            return hold("There is no experiment bid within configured bounds.")
        result.update(action="experiment", proposed_paise=upper, confidence="low", approval_required=True,
                      effect={"max_reserved_spend_paise_per_day": reserve,
                              "conversion_rate_interval": [cv[1], cv[2]],
                              "basis": "Advisory experiment only. Volume and contribution cannot be estimated from sparse data."},
                      reason="Collect mature evidence in a separately capped experiment with a small bid increase.")
        safety["daily_reserve_paise"] = reserve
        return result
    result["confidence"] = "high" if clicks >= max(200, rule.min_clicks * 3) and cv[2] - cv[1] <= .08 else "moderate"
    low = max(rule.min_bid, (current * (100 - rule.decrease_pct) + 99) // 100)
    high = min(rule.max_bid, current * (100 + rule.increase_pct) // 100, cap if cap is not None else 0)
    if high < low:
        return hold("No bid satisfies both the profitable ceiling and the permitted movement range.")
    if current > high or cpc > cpa * cv[0] or (objective == "efficiency" and acos is not None and acos > rule.target_acos_pct):
        proposed = max(low, min(high, current * (100 - rule.decrease_pct) // 100))
        reason = "Current price or observed efficiency exceeds the prudent profit/ACoS threshold."
    elif cpc < cpa * cv[1] * throttle and (not fit or not fit["diminishing_returns"]) and objective != "efficiency":
        proposed = high
        reason = "Mature traffic is below the conservative CPC threshold with room for a bounded bid increase."
    else:
        return hold("Keep the bid stable. Evidence does not support a material improvement.")
    if proposed == current:
        return hold("The rounded safe bid is already in effect.")
    if proposed > current and e.inventory_risk == "critical":
        return hold("Critical inventory cover blocks bid growth.")
    if proposed > current and (unknown_stock or spent is None or budget is None):
        return hold("An increase requires fresh stock and observed account spend against a daily limit.")
    effect = effects(current, proposed, cpc, clicks / len(rows), fit, cv, e.break_even_cpa,
                     proposed * e.multiplier_bps / 10_000)
    if proposed > current and (not fit or effect["lower_paise_per_day"] <= 0):
        return hold("The observational response does not support a positive lower-bound contribution scenario.")
    reserve = 0
    if proposed > current:
        # Reserve a full modeled day at the effective ceiling, rounded upward.
        reserve = ceil(ceil(clicks / len(rows) * (proposed / current) ** (fit["elasticity"] if fit else 0))
                       * proposed * e.multiplier_bps / 10_000)
        if reserve > budget - spent:
            return hold("The projected daily reserve exceeds remaining account headroom.")
    result.update(action="increase" if proposed > current else "decrease", proposed_paise=proposed,
                  reason=reason, effect=effect, approval_required=True)
    result["safety"]["daily_reserve_paise"] = reserve
    return result


def replay(e, rule, today, delay):
    """Walk-forward predictive validation, with a maturity gap at each forecast origin."""
    end = today - timedelta(days=delay + 1)
    mature = sorted((r for r in e.rows if r.day <= end and r.clicks and r.orders is not None
                     and r.orders <= r.clicks), key=lambda r: r.day)
    squared = trials = folds = 0
    for row in mature:
        training = [old for old in mature if row.day - timedelta(days=rule.lookback_days + delay + 1)
                    <= old.day < row.day - timedelta(days=delay)]
        if sum(old.clicks for old in training) < rule.min_clicks:
            continue
        predicted, _, _ = posterior(sum(old.orders for old in training), sum(old.clicks for old in training),
                                    rule.conversion_prior_pct)
        squared += row.orders * (1 - predicted) ** 2 + (row.clicks - row.orders) * predicted ** 2
        trials += row.clicks
        folds += 1
    return {"target": e.key, "folds": folds, "clicks": trials,
            "brier_score": round(squared / trials, 5) if trials else None,
            "basis": "Walk-forward observed conversion predictions. Historical data cannot prove what another bid would have caused."}

