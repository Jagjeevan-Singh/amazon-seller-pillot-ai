"""Decimal-based product economics and advisory advertising limits."""

from decimal import Decimal, ROUND_FLOOR, ROUND_HALF_UP
from datetime import date
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

from sellerpilot.config import Mode
from sellerpilot.domain.metrics import ratio, tacos

ZERO = Decimal(0)
HUNDRED = Decimal(100)
CENT = Decimal("0.01")
Amount = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=4)]
Percent = Annotated[Decimal, Field(ge=0, le=100, decimal_places=4)]


class Component(StrEnum):
    MANUFACTURING = "manufacturing"
    PACKAGING = "packaging"
    SHIPPING = "shipping"
    REFERRAL = "referral"
    CLOSING = "closing"
    FULFILLMENT = "fulfillment"
    STORAGE = "storage"
    DISCOUNTS = "discounts"
    REFUNDS = "refunds"
    RETURNS = "returns_handling"
    OTHER = "other_variable"
    OVERHEAD = "overhead"


ADJUSTMENTS = {Component.DISCOUNTS, Component.REFUNDS}
VARIABLE = tuple(item for item in Component if item not in ADJUSTMENTS | {Component.OVERHEAD})
RevenueBasis = Literal["gross", "after_discounts", "net"]
TaxBasis = Literal["exclusive", "inclusive"]
Method = Literal["per_unit", "per_order", "per_day", "percent_sales", "imported_unit", "settlement"]
Source = Literal["entered_estimate", "imported_cost", "settlement_actual", "demo_fixture", "scenario", "included_in_revenue", "unavailable"]


class InputTax(BaseModel):
    model_config = {"extra": "forbid"}

    gst_rate_pct: Percent | None = None
    recoverable_pct: Percent = ZERO

    @model_validator(mode="after")
    def verify_recovery(self):
        if self.recoverable_pct > 0 and self.gst_rate_pct is None:
            raise ValueError("Recoverable GST requires the actual GST rate on the entered amount")
        return self

    def cost(self, gross: Decimal) -> Decimal:
        if self.gst_rate_pct is None or not self.recoverable_pct:
            return gross
        return gross - (gross * self.gst_rate_pct / (HUNDRED + self.gst_rate_pct)) * self.recoverable_pct / HUNDRED


class CostRule(BaseModel):
    model_config = {"extra": "forbid"}

    method: Method
    amount: Amount | None = None
    component_name: Annotated[str, Field(min_length=1, max_length=150)] | None = None
    tax: InputTax = Field(default_factory=InputTax)

    @model_validator(mode="after")
    def method_inputs(self):
        if self.method in {"settlement", "imported_unit"}:
            if not self.component_name or not self.component_name.strip() or self.amount is not None:
                raise ValueError("Mapped costs require an exact component name and no amount override")
        elif self.amount is None or self.component_name is not None:
            raise ValueError("Entered costs require an amount")
        if self.method == "percent_sales" and self.amount > HUNDRED:
            raise ValueError("A percentage cost must be between 0 and 100")
        return self


class CostProfile(BaseModel):
    model_config = {"extra": "forbid"}

    revenue_basis: RevenueBasis | None = None
    sales_tax_basis: TaxBasis | None = None
    sales_gst_rate_pct: Percent | None = None
    settlement_adjustment_tax_basis: TaxBasis | None = None
    attributed_sales_tax_basis: TaxBasis | None = None
    ad_cost_tax: InputTax = Field(default_factory=InputTax)
    incrementality_pct: Percent | None = None
    target_margin_pct: Percent | None = None
    confirm_no_ads: bool = False
    sku_attribution_confirmed: bool = False
    costs: dict[Component, CostRule] = Field(default_factory=dict, max_length=12)

    @model_validator(mode="after")
    def check_cost_sources(self):
        mapped_names = set()
        for component, rule in self.costs.items():
            if component in ADJUSTMENTS and (rule.tax.recoverable_pct or rule.tax.gst_rate_pct is not None):
                raise ValueError("Revenue adjustments use the sales tax basis")
            if rule.method in {"settlement", "imported_unit"}:
                name = rule.component_name.strip().casefold()
                source_group = ("refund" if component == Component.REFUNDS else "discount" if component == Component.DISCOUNTS else "expense") if rule.method == "settlement" else "cost_sheet"
                group = (source_group, name)
                if group in mapped_names:
                    raise ValueError("A source cost component can only be allocated once")
                mapped_names.add(group)
        return self


class Observation(BaseModel):
    days: int | None = None
    revenue: Decimal | None = None
    orders: Decimal | None = None
    units: Decimal | None = None
    ad_spend: Decimal | None = None
    ad_attributed_sales: Decimal | None = None
    ad_attributed_orders: Decimal | None = None
    ad_clicks: Decimal | None = None
    sales_source: str = "unavailable"
    ads_source: str = "unavailable"
    imported_unit: dict[Component, Decimal] = Field(default_factory=dict)
    settled: dict[Component, Decimal] = Field(default_factory=dict)


class CostLine(BaseModel):
    component: Component
    amount: Decimal | None
    source: Source


class ProfitSignal(BaseModel):
    eligible: bool = False
    maximum_cpc_paise: int | None = None
    maximum_ad_cost_per_order: Decimal | None = None
    break_even_acos_pct: Decimal | None = None
    target_acos_pct: Decimal | None = None
    contribution_per_order_before_ads: Decimal | None = None
    mode: Mode | None = None
    sku_id: int | None = None
    start: date | None = None
    end: date | None = None
    attribution_days: int | None = None
    reason: str
    objective: Literal["sustainable_contribution_profit"] = "sustainable_contribution_profit"


class ProfitResult(BaseModel):
    gross_revenue: Decimal | None
    net_sales: Decimal | None
    ads_spend: Decimal | None
    ad_attributed_sales: Decimal | None
    incremental_sales_estimate: Decimal | None
    contribution_before_ads: Decimal | None
    contribution_after_ads: Decimal | None
    operating_profit: Decimal | None
    profit_per_order: Decimal | None
    break_even_acos_pct: Decimal | None
    target_acos_pct: Decimal | None
    maximum_ad_cost_per_order: Decimal | None
    profitable_cpc: Decimal | None
    acos_pct: Decimal | None
    tacos_pct: Decimal | None
    observed_cvr_pct: Decimal | None
    refund_amount: Decimal | None
    return_impact: Decimal | None
    return_adjusted_margin_pct: Decimal | None
    costs: list[CostLine]
    warnings: list[str]
    signal: ProfitSignal


def tax_exclusive(value: Decimal | None, basis: TaxBasis | None, rate: Decimal | None) -> Decimal | None:
    if value is None or basis is None:
        return None
    if basis == "exclusive" or value == 0:
        return value
    return value * HUNDRED / (HUNDRED + rate) if rate is not None else None


def display(value: Decimal | None) -> Decimal | None:
    return value.quantize(CENT, rounding=ROUND_HALF_UP) if value is not None else None


def divide(numerator: Decimal | None, denominator: Decimal | None) -> Decimal | None:
    return numerator / denominator if numerator is not None and denominator is not None and denominator > ZERO else None


def difference(first: Decimal | None, second: Decimal | None) -> Decimal | None:
    return first - second if first is not None and second is not None else None


def resolve_cost(component: Component, profile: CostProfile, observation: Observation, sales: Decimal | None,
                 estimated_source: Source) -> CostLine:
    rule = profile.costs.get(component)
    if rule is None:
        return CostLine(component=component, amount=None, source="unavailable")
    source = estimated_source
    if rule.method == "settlement":
        amount = observation.settled.get(component)
        source = "settlement_actual"
        if component in ADJUSTMENTS:
            amount = tax_exclusive(amount, profile.settlement_adjustment_tax_basis, profile.sales_gst_rate_pct)
    elif rule.method == "imported_unit":
        unit_cost = observation.imported_unit.get(component)
        amount = unit_cost * observation.units if unit_cost is not None and observation.units is not None else None
        source = "imported_cost"
    elif rule.amount == 0:
        amount = ZERO
    else:
        driver = {
            "per_order": observation.orders,
            "per_unit": observation.units,
            "per_day": observation.days,
            "percent_sales": max(ZERO, sales) / HUNDRED if sales is not None else None,
        }[rule.method]
        amount = rule.amount * driver if driver is not None else None
    if amount is not None and component not in ADJUSTMENTS:
        amount = rule.tax.cost(amount)
    return CostLine(component=component, amount=amount, source=source if amount is not None else "unavailable")


def calculate(observation: Observation, profile: CostProfile, *, estimated_source: Source = "entered_estimate") -> ProfitResult:
    warnings = []
    source_sales = tax_exclusive(observation.revenue, profile.sales_tax_basis, profile.sales_gst_rate_pct)
    if observation.revenue is None:
        warnings.append("Product sales are missing or the selected period is incomplete.")
    elif source_sales is None or profile.revenue_basis is None:
        warnings.append("Confirm the reported sales and GST basis.")
    gross = source_sales if profile.revenue_basis == "gross" else None
    discounts_included = profile.revenue_basis in {"after_discounts", "net"}
    refunds_included = profile.revenue_basis == "net"
    discount = resolve_cost(Component.DISCOUNTS, profile, observation, source_sales, estimated_source)
    if discounts_included:
        discount = CostLine(component=Component.DISCOUNTS, amount=None, source="included_in_revenue")
    post_discount = source_sales if discounts_included else difference(gross, discount.amount)
    refund = resolve_cost(Component.REFUNDS, profile, observation, post_discount, estimated_source)
    if refunds_included and refund.amount is None:
        refund = CostLine(component=Component.REFUNDS, amount=None, source="included_in_revenue")
    net = post_discount if refunds_included else difference(post_discount, refund.amount)
    variable = [resolve_cost(component, profile, observation, net, estimated_source) for component in VARIABLE]
    overhead = resolve_cost(Component.OVERHEAD, profile, observation, net, estimated_source)
    if Component.OVERHEAD in profile.costs and overhead.amount is None:
        warnings.append("Allocated overhead was configured but is unavailable.")
    missing = [line.component.value for line in [discount, refund, *variable] if line.source == "unavailable"]
    if missing:
        warnings.append("Missing costs or source coverage: " + ", ".join(missing) + ". Enter zero for costs that do not apply.")
    costs = [discount, refund, *variable, overhead]
    before = difference(net, sum((line.amount for line in variable), ZERO)) if all(line.amount is not None for line in variable) else None
    spend = profile.ad_cost_tax.cost(observation.ad_spend) if observation.ad_spend is not None else None
    if spend is None:
        warnings.append("Advertising spend is unavailable. Confirm a zero if this SKU had no advertising charge.")
    after = difference(before, spend)
    operating = difference(after, overhead.amount)
    attributed = tax_exclusive(observation.ad_attributed_sales, profile.attributed_sales_tax_basis, profile.sales_gst_rate_pct)
    if observation.ad_attributed_sales is not None and attributed is None:
        warnings.append("Confirm the advertising report's sales GST basis.")
    incremental_share = profile.incrementality_pct / HUNDRED if profile.incrementality_pct is not None and profile.sku_attribution_confirmed else None
    if profile.incrementality_pct is None:
        warnings.append("An incrementality assumption is required for advertising cost limits.")
    if not profile.sku_attribution_confirmed and observation.ad_attributed_sales is not None:
        warnings.append("Confirm SKU-only attributed purchases before using incremental estimates or advertising cost limits.")
    cvr = divide(observation.ad_attributed_orders, observation.ad_clicks)
    if cvr is not None and cvr > 1:
        warnings.append("Attributed purchases exceed clicks. Advertising CPC limits are withheld.")
        cvr = None
    per_order = divide(before, observation.orders)
    net_per_order = divide(net, observation.orders)
    attributed_per_order = divide(attributed, observation.ad_attributed_orders)
    break_even = max(ZERO, per_order * incremental_share) if per_order is not None and incremental_share is not None else None
    desired = None
    if per_order is not None and net_per_order is not None and profile.target_margin_pct is not None:
        desired = per_order - max(ZERO, net_per_order) * profile.target_margin_pct / HUNDRED
        if desired < ZERO:
            warnings.append("The desired contribution margin is impossible even with zero advertising spend.")
    maximum_ad_cost = max(ZERO, desired) * incremental_share if desired is not None and incremental_share is not None else None
    cpc = maximum_ad_cost * cvr if maximum_ad_cost is not None and cvr is not None else None
    cap = int((cpc * HUNDRED).to_integral_value(rounding=ROUND_FLOOR)) if cpc is not None else None
    if before is not None and (before < 0 or (after is not None and after < 0)):
        warnings.append("Contribution margin is negative for the selected period.")
    if observation.orders == ZERO:
        warnings.append("No orders were reported. Per-order metrics and advertising limits are unavailable.")
    if estimated_source == "scenario":
        signal = ProfitSignal(reason="Scenario values are planning estimates")
    elif cap and cap > 0 and spend is not None and attributed_per_order is not None and attributed_per_order > 0:
        signal = ProfitSignal(eligible=True, maximum_cpc_paise=cap, reason="Estimated ceiling from matched advertising and product economics")
    else:
        signal = ProfitSignal(reason="Complete economics, matched attribution and a positive target CPC are required")
    break_even_acos = ratio(break_even, attributed_per_order, 100)
    target_acos = ratio(maximum_ad_cost, attributed_per_order, 100)
    safe_cpa = maximum_ad_cost.quantize(CENT, rounding=ROUND_FLOOR) if maximum_ad_cost is not None else None
    signal = signal.model_copy(update={
        "maximum_ad_cost_per_order": safe_cpa,
        "break_even_acos_pct": break_even_acos,
        "target_acos_pct": target_acos,
        "contribution_per_order_before_ads": display(per_order),
    })
    return_cost = next(line.amount for line in variable if line.component == Component.RETURNS)
    return ProfitResult(
        gross_revenue=display(gross), net_sales=display(net), ads_spend=display(spend),
        ad_attributed_sales=display(attributed),
        incremental_sales_estimate=display(attributed * incremental_share if attributed is not None and incremental_share is not None else None),
        contribution_before_ads=display(before), contribution_after_ads=display(after),
        operating_profit=display(operating), profit_per_order=display(divide(after, observation.orders)),
        break_even_acos_pct=break_even_acos, target_acos_pct=target_acos,
        maximum_ad_cost_per_order=safe_cpa, profitable_cpc=Decimal(cap) / HUNDRED if cap is not None else None,
        acos_pct=ratio(spend, attributed, 100) if attributed is not None and attributed > 0 else None,
        tacos_pct=tacos(spend, net) if net is not None and net > 0 else None,
        observed_cvr_pct=ratio(cvr, 1, 100), refund_amount=display(refund.amount),
        return_impact=display(refund.amount + return_cost if refund.amount is not None and return_cost is not None else None),
        return_adjusted_margin_pct=ratio(after, net, 100) if net is not None and net > 0 else None,
        costs=[line.model_copy(update={"amount": display(line.amount)}) for line in costs],
        warnings=warnings, signal=signal,
    )
