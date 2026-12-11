"""Campaign allocation under explicit account and campaign constraints."""
from dataclasses import dataclass
from datetime import date, timedelta
from math import ceil, floor
from typing import Literal
from warnings import catch_warnings, filterwarnings

from pydantic import BaseModel, Field, model_validator
from scipy.optimize import OptimizeWarning, linprog

from sellerpilot.domain.autopilot import Row, posterior
from sellerpilot.domain.metrics import complete_total


class CampaignLimits(BaseModel):
    model_config = {"extra": "forbid"}
    current: int = Field(gt=0, le=100_000_000)
    minimum: int = Field(gt=0, le=100_000_000)
    maximum: int = Field(gt=0, le=100_000_000)
    commitment: int = Field(0, ge=0, le=100_000_000)
    priority: int = Field(1, ge=1, le=5)
    goal: Literal["profit", "launch", "awareness"] = "profit"
    updated_on: date
    locked: bool = False

    @model_validator(mode="after")
    def bounds(self):
        if not self.minimum <= self.current <= self.maximum or self.commitment > self.current:
            raise ValueError("Current budget must be inside the bounds and cover commitments")
        return self


class BudgetSettings(BaseModel):
    model_config = {"extra": "forbid"}
    daily_limit: int = Field(gt=0, le=100_000_000_000)
    monthly_target: int = Field(gt=0, le=100_000_000_000)
    launch_reserve: int = Field(0, ge=0, le=100_000_000_000)
    awareness_reserve: int = Field(0, ge=0, le=100_000_000_000)
    max_change_pct: int = Field(10, ge=1, le=30)
    outside_daily_commitment: int = Field(0, ge=0, le=100_000_000_000)
    outside_month_spend: int = Field(0, ge=0, le=100_000_000_000)
    pacing_confirmed_on: date | None = None
    campaigns: dict[int, CampaignLimits] = Field(default_factory=dict, max_length=300)


@dataclass
class CampaignEvidence:
    identifier: int
    label: str
    rows: list[Row]
    budgets: dict[date, int]
    stock: int | None
    target_cpa: int | None
    campaign_key: str
    ad_type: str
    inventory_risk: str | None = None


def period(rows, start, end):
    return sorted((r for r in rows if start <= r.day <= end), key=lambda r: r.day)


def signal(e, today, delay, limits):
    end = today - timedelta(days=delay + 1)
    recent = period(e.rows, end - timedelta(days=13), end)
    prior = period(e.rows, end - timedelta(days=27), end - timedelta(days=14))
    delivery = period(e.rows, today - timedelta(days=7), today - timedelta(days=1))
    paired = [r for r in delivery if r.spend is not None and e.budgets.get(r.day)]
    utilized = [r.spend / e.budgets[r.day] for r in paired]
    saturated = sum(v >= .9 for v in utilized)
    clicks = complete_total(r.clicks for r in recent)
    orders = complete_total(r.orders for r in recent)
    spend = complete_total(r.spend for r in recent)
    comparable = (len(recent) == 14 and clicks is not None and clicks >= 40 and orders is not None
                  and orders <= clicks and spend is not None and spend > 0)
    cv = posterior(orders, clicks, 4) if comparable else None
    old_orders = complete_total(r.orders for r in prior)
    old_clicks = complete_total(r.clicks for r in prior)
    prior_cv = old_orders / old_clicks if len(prior) == 14 and old_orders is not None and old_clicks else None
    margin = [e.target_cpa * probability / (spend / clicks) - 1 for probability in cv] if cv and e.target_cpa else None
    observed_peak = max((r.spend for r in paired), default=None)
    # Evidence of delivery beyond the current limit supplies an empirical upper bound, not attributed lost sales.
    higher_delivery = [r.spend for r in paired if e.budgets[r.day] > limits.current and r.spend > limits.current]
    matched_headroom = sorted(higher_delivery)[len(higher_delivery) // 2] - limits.current if len(higher_delivery) >= 2 else 0
    return {"mature_start": (end - timedelta(days=13)).isoformat(), "mature_end": end.isoformat(),
            "recent_days": len(recent), "clicks": clicks, "orders": orders, "spend_paise": spend,
            "observed_cpc_paise": spend / clicks if comparable else None,
            "conversion_interval": list(cv) if cv else None, "previous_conversion_rate": prior_cv,
            "observed_utilization": round(sum(utilized) / len(utilized), 4) if utilized else None,
            "delivery_days": len(paired), "saturated_days": saturated, "observed_peak_paise": observed_peak,
            "higher_delivery_headroom_paise": matched_headroom, "stock": e.stock,
            "target_cpa_paise": e.target_cpa, "target_surplus_per_spend": margin}


def budget_plan(evidence, config, today, delay, spent, remaining_days, autopilot_limit=None, eligible=None):
    missing = [e.label for e in evidence if e.identifier not in config.campaigns]
    reserve = config.outside_daily_commitment
    if missing:
        return {"error": "Record commitments and current budgets for every campaign in this account.", "missing": missing}
    if spent is None:
        return {"error": "Complete recent account spend is required for monthly pacing."}
    spent += config.outside_month_spend
    cap = min(config.daily_limit, autopilot_limit or config.daily_limit,
              max(0, (config.monthly_target - spent) // max(1, remaining_days))) - reserve
    if not evidence:
        return {"error": "Import daily campaign and budget reports or start in Demo mode."}
    limits, base, segments, assessments = [], [], [], []
    for i, e in enumerate(evidence):
        rule = config.campaigns[e.identifier]
        metrics = signal(e, today, delay, rule)
        movement = rule.current * config.max_change_pct // 100
        low = max(rule.minimum, rule.commitment, rule.current - movement)
        high = min(rule.maximum, rule.current + movement)
        stale = not today - timedelta(days=7) <= rule.updated_on <= today
        margin = metrics["target_surplus_per_spend"]
        reliably_profit = margin is not None and margin[1] > 0
        trend = metrics["previous_conversion_rate"]
        healthy_trend = margin is not None and (trend is None or metrics["conversion_interval"][2] >= trend * .75)
        stock_floor = max(1, ceil((metrics["orders"] or 0) * 3 / 14))
        metrics["ad_order_stock_floor"] = stock_floor
        reasons = []
        if eligible and e.identifier not in eligible:
            low = high = rule.current
            reasons.append("AutoPilot campaign eligibility excludes changes.")
        elif rule.locked or stale:
            low = high = rule.current
            reasons.append("Fixed commitment or stale budget observation.")
        elif e.inventory_risk in {"out_of_stock", "recovering"}:
            low = high = rule.current
            reasons.append("Hold campaign budget during an observed stock interruption. Review temporary delivery manually.")
        elif e.stock == 0:
            high = low
            reasons.append("Stock unavailable. Keep only the allowed minimum and commitments.")
        elif metrics["delivery_days"] < 5 or e.stock is None or margin is None:
            low = high = rule.current
            reasons.append("Hold while delivery, stock or profitability evidence is incomplete.")
        else:
            if e.inventory_risk == "critical" or e.stock < stock_floor:
                high = rule.current
                reasons.append("Stock is below the three-day advertising order buffer.")
            elif not (reliably_profit and healthy_trend and metrics["saturated_days"] >= 2
                    and metrics["higher_delivery_headroom_paise"] > 0):
                high = rule.current
                reasons.append("No verified basis for funding an increase.")
            else:
                high = min(high, rule.current + metrics["higher_delivery_headroom_paise"])
                reasons.append("Mature profitability and repeated higher-budget delivery support a bounded scenario.")
        keep = min(rule.current, high) - low
        extra = high - max(low, rule.current)
        # Prioritize preserving productive capacity. Extra capacity is valued more conservatively.
        if keep > 0:
            score = max(-1.0, min(10.0, margin[1])) if margin else 0
            weighted = score * rule.priority if score >= 0 else score / rule.priority
            segments.append((i, keep, weighted + .00001))
        if extra > 0:
            first = (extra + 1) // 2
            segments.append((i, first, min(10.0, margin[1]) * rule.priority * .5))
            if extra > first:
                segments.append((i, extra - first, min(10.0, margin[1]) * rule.priority * .25))
        limits.append(rule)
        base.append(low)
        assessments.append((e, metrics, reasons))
    usable = cap - sum(base)
    goals = (("launch", config.launch_reserve), ("awareness", config.awareness_reserve))
    if usable < 0:
        return {"error": "Daily or monthly headroom is below protected campaign commitments and adjustment floors.",
                "effective_daily_paise": cap + reserve, "minimum_required_paise": sum(base) + reserve}
    committed = {goal: sum(v for v, rule in zip(base, limits) if rule.goal == goal) for goal, _ in goals}
    solved = base.copy()
    if segments:
        matrix = [[1] * len(segments)]
        upper = [usable]
        for goal, amount in goals:
            matrix.append([-int(limits[i].goal == goal) for i, _, _ in segments])
            upper.append(committed[goal] - amount)
        # HiGHS accepts a native thread option. Limit its process-wide worker pool for small local portfolios.
        with catch_warnings():
            filterwarnings("ignore", message="Unrecognized options detected: .*threads", category=OptimizeWarning)
            result = linprog([-score for _, _, score in segments], A_ub=matrix, b_ub=upper,
                             bounds=[(0, capacity) for _, capacity, _ in segments], method="highs-ds",
                             options={"threads": 1})
        if not result.success:
            return {"error": "The account headroom, reserves and campaign bounds cannot be satisfied together."}
        for (i, capacity, _), value in zip(segments, result.x):
            solved[i] += min(capacity, floor(value + 1e-7))
    if sum(solved) > cap or any(sum(v for v, rule in zip(solved, limits) if rule.goal == goal) < amount
                               for goal, amount in goals):
        return {"error": "No integer-paise allocation satisfies the account and reserve constraints."}
    allocations = []
    for (e, metrics, reasons), rule, amount in zip(assessments, limits, solved):
        delta = amount - rule.current
        projection = None
        if metrics["target_surplus_per_spend"] is not None and delta:
            # Full delivery is an outer scenario; zero delivery change remains inside the interval.
            paths = [round(delta * value) for value in metrics["target_surplus_per_spend"]]
            converted = [round(delta * rate / metrics["observed_cpc_paise"], 2) for rate in metrics["conversion_interval"]]
            projection = {"spend_delta_range_paise": [min(delta, 0), max(delta, 0)],
                          "target_surplus_delta_range_paise": [min(0, *paths), max(0, *paths)],
                          "attributed_order_delta_range": [min(0, *converted), max(0, *converted)]}
        allocations.append({"campaign": e.identifier, "label": e.label, "campaign_key": e.campaign_key,
                            "ad_type": e.ad_type, "current": rule.current, "proposed": amount, "goal": rule.goal,
                            "metrics": metrics, "reasons": reasons, "conditional_effect": projection})
    return {"allocations": allocations, "approval_required": any(amount != rule.current for amount, rule in zip(solved, limits)),
            "before_paise": sum(x.current for x in limits) + reserve,
            "after_paise": sum(solved) + reserve, "effective_daily_paise": cap + reserve,
            "monthly_reported_paise": spent, "days_to_fund": remaining_days,
            "conditional_monthly_paise": spent + (sum(solved) + reserve) * remaining_days,
            "daily_outside_commitment_paise": reserve,
            "projection_basis": "Conditional budget and conversion scenarios. Delivery response and billed spend can differ."}
