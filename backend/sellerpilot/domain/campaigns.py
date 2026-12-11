"""Deterministic campaign drafting and edit validation."""
from datetime import date
from decimal import Decimal
from hashlib import sha256
import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from sellerpilot.domain.negation import contains, normalized


Strategy = Literal["discovery", "broad", "phrase", "exact", "competitor", "category", "defense", "launch", "retargeting"]
WEIGHTS = {
    "balanced": {"discovery": 25, "broad": 10, "phrase": 10, "exact": 25, "competitor": 8, "category": 7, "defense": 10, "launch": 5},
    "profit": {"discovery": 8, "broad": 5, "phrase": 12, "exact": 40, "competitor": 5, "category": 5, "defense": 20, "launch": 5},
    "launch": {"discovery": 15, "broad": 10, "phrase": 10, "exact": 15, "competitor": 10, "category": 5, "defense": 5, "launch": 30},
}
TITLES = {"discovery": "Automatic discovery", "broad": "Broad research", "phrase": "Phrase research",
          "exact": "Exact performance", "competitor": "Competitor products", "category": "Category targeting",
          "defense": "Brand defense", "launch": "Product launch"}
MIN_BUDGET = 1
ID_PATTERN = r"[0-9]{1,24}"


class LaunchRequest(BaseModel):
    model_config = {"extra": "forbid", "str_strip_whitespace": True}
    asin: str = Field(pattern=r"^[A-Z0-9]{10}$")
    sku: str = Field(min_length=1, max_length=180)
    objective: Literal["balanced", "profit", "launch"]
    category: str = Field(min_length=1, max_length=70)
    category_id: str | None = Field(default=None, pattern=r"^[0-9]{1,24}$")
    daily_budget: int = Field(ge=MIN_BUDGET, le=100_000_000)
    campaign_minimum: int = Field(ge=MIN_BUDGET, le=100_000_000)
    bid_ceiling: int = Field(gt=0, le=10_000_000)
    target_margin_pct: Decimal = Field(ge=0, le=100, max_digits=5, decimal_places=2)
    start: date
    strategies: set[Strategy] = Field(min_length=1, max_length=9)
    keywords: list[str] = Field(default_factory=list, max_length=40)
    brand_terms: list[str] = Field(default_factory=list, max_length=20)
    launch_terms: list[str] = Field(default_factory=list, max_length=20)
    negative_terms: list[str] = Field(default_factory=list, max_length=30)
    competitor_asins: set[str] = Field(default_factory=set, max_length=20)

    @field_validator("keywords", "brand_terms", "launch_terms", "negative_terms")
    @classmethod
    def terms(cls, values):
        if any(not normalized(term) or len(term) > 80 or len(normalized(term).split()) > 10 for term in values):
            raise ValueError("Use phrases up to 80 characters and ten words")
        result = {}
        for term in values:
            result.setdefault(normalized(term), term.strip())
        return list(result.values())

    @field_validator("competitor_asins")
    @classmethod
    def asins(cls, values):
        if any(not re.fullmatch(r"[A-Z0-9]{10}", value) for value in values):
            raise ValueError("Every competitor ASIN must contain ten uppercase letters or digits")
        return values


class BudgetEdit(BaseModel):
    model_config = {"extra": "forbid", "str_strip_whitespace": True}
    campaigns: set[int] = Field(min_length=1, max_length=100)
    operation: Literal["pause", "activate", "budget", "rename", "bid", "negative", "archive_negative"]
    value_paise: int | None = Field(default=None, ge=1, le=100_000_000)
    text: str | None = Field(default=None, max_length=80)
    entity_id: int | None = None
    entity_kind: Literal["keyword", "product", "negative"] | None = None
    existing_daily_paise: int | None = Field(default=None, ge=0, le=100_000_000_000)
    account_limit_paise: int | None = Field(default=None, gt=0, le=100_000_000_000)


def integer_allocations(total, minimum, strategies, objective):
    remainder = total - len(strategies) * minimum
    if remainder < 0:
        raise ValueError("Launch budget cannot cover the per-campaign minimum for the selected strategies")
    weight = sum(WEIGHTS[objective][strategy] for strategy in strategies)
    shares = {key: divmod(remainder * WEIGHTS[objective][key], weight) for key in strategies}
    deficit = remainder - sum(value[0] for value in shares.values())
    bonuses = sorted(strategies, key=lambda key: (-shares[key][1], key))[:deficit]
    return {key: minimum + shares[key][0] + int(key in bonuses) for key in strategies}


def row(entity, operation, **values):
    return {"product": "Sponsored Products", "entity": entity, "operation": operation, **{
        key.replace("_", " "): value for key, value in values.items() if value is not None}}


def build_launch(request, sku, today, names, existing_targets, control, demo):
    if request.start < today:
        raise ValueError("Select a start date on or after today in India")
    if request.asin != sku["asin"] or request.sku != sku["sku"]:
        raise ValueError("Choose an ASIN and SKU pair in this workspace's catalog")
    if request.asin in request.competitor_asins:
        raise ValueError("Your promoted ASIN cannot also be a competitor target")
    if control and request.daily_budget > control:
        raise ValueError("Launch budgets exceed the AutoPilot account planning limit")
    if "retargeting" in request.strategies:
        raise ValueError("Retargeting requires an eligible officially connected audience and is unavailable here")
    keys = [key for key in TITLES if key in request.strategies]
    brand = {normalized(x) for x in request.brand_terms}
    launch = {normalized(x) for x in request.launch_terms} if "launch" in keys else set()
    if launch & brand and "defense" in keys:
        raise ValueError("Use distinct launch and brand-defense keywords")
    researched = [term for term in request.keywords if normalized(term) not in brand | launch]
    if any(contains(normalized(term), normalized(negative)) for term in researched + request.brand_terms + request.launch_terms
           for negative in request.negative_terms):
        raise ValueError("An exclusion conflicts with a supplied positive keyword")
    budgets = integer_allocations(request.daily_budget, request.campaign_minimum, keys, request.objective)
    cpc = sku.get("max_cpc_paise")
    profile_margin = sku.get("target_margin_pct")
    if profile_margin is None or Decimal(profile_margin) < request.target_margin_pct:
        cpc = None
    issues = []
    if not cpc:
        issues.append("Profit Intelligence needs a supported CPC ceiling at or above the requested margin.")
    if not sku.get("stock"):
        issues.append("Fresh sellable stock evidence is required for approval.")
    # Missing economics may still be previewed at a stated operator ceiling. Approval remains blocked.
    cap = min(request.bid_ceiling, cpc) if cpc else request.bid_ceiling
    if cap < 1:
        raise ValueError("The supported bid ceiling is below one paisa")
    factors = {"discovery": 60, "broad": 55, "phrase": 70, "exact": 90, "competitor": 60, "category": 50, "defense": 85, "launch": 70}
    rows, summaries, overlaps = [], [], []
    for key in keys:
        label = f"BB IN SP {request.asin} {request.category} {TITLES[key]}"
        if normalized(label) in names:
            raise ValueError(f"A campaign named {label} already exists in the workspace")
        if key in {"broad", "phrase", "exact", "defense", "launch"}:
            targets = request.brand_terms if key == "defense" else request.launch_terms if key == "launch" else researched
            match = key if key in {"broad", "phrase", "exact"} else "exact"
            if not targets:
                raise ValueError(f"{TITLES[key]} needs eligible keywords")
            if any((normalized(term), match) in existing_targets for term in targets):
                raise ValueError(f"{TITLES[key]} duplicates an existing keyword and match type for this SKU")
        else:
            match = None
            targets = sorted(request.competitor_asins) if key == "competitor" else [request.category_id] if key == "category" else []
            if key in {"category", "competitor"} and not all(targets):
                raise ValueError(f"{TITLES[key]} requires verified target identifiers")
            if key == "competitor" and not targets:
                raise ValueError("Competitor targeting requires ASINs")
        bid = max(1, cap * factors[key] // 100)
        group = f"{TITLES[key]} · {request.sku}"[:120]
        group_ref = f"{label} group"
        common = {"campaign_id": label, "ad_group_id": group_ref}
        rows.extend([
            row("Campaign", "Create", campaign_id=label, campaign_name=label, start_date=request.start.strftime("%Y%m%d"),
                state="paused", daily_budget=budgets[key], targeting_type="auto" if key == "discovery" else "manual",
                bidding_strategy="Dynamic bids - down only"),
            row("Ad Group", "Create", **common, ad_group_name=group, state="enabled", ad_group_default_bid=bid),
            row("Product Ad", "Create", **common, state="enabled", sku=request.sku),
        ])
        if match:
            rows.extend(row("Keyword", "Create", **common, state="enabled", keyword_text=term, match_type=match, bid=bid)
                        for term in targets)
        elif key in {"category", "competitor"}:
            term_type = "asin-category" if key == "category" else "asin"
            expressions = [f'{term_type}="{target}"' for target in targets]
            if any((normalized(expression), "product") in existing_targets for expression in expressions):
                raise ValueError(f"{TITLES[key]} duplicates an existing product target for this SKU")
            rows.extend(row("Product Targeting", "Create", **common, state="enabled",
                            product_targeting_expression=expression, bid=bid) for expression in expressions)
        rows.extend(row("Negative Keyword", "Create", **common, state="enabled", match_type="negative exact", keyword_text=term)
                    for term in request.negative_terms)
        summaries.append({"strategy": key, "campaign": label, "ad_group": group, "daily_paise": budgets[key], "bid_paise": bid,
                          "targets": targets, "negatives": request.negative_terms})
    if len(set(keys) & {"discovery", "broad", "phrase", "exact"}) > 1:
        overlaps.append("Discovery and match-type campaigns may reach the same queries. Review routing before activation.")
    return {"kind": "launch", "rows": rows, "campaigns": summaries, "daily_paise": sum(budgets.values()),
            "blockers": issues, "warnings": overlaps, "sku": request.sku, "mode": "demo" if demo else "manual",
            "basis": "Cold-start bids use strategy discounts from a verified Profit Intelligence CPC ceiling when present."}


def demo_key(identifier, row_number):
    return "demo-plan-" + sha256(f"{identifier}:{row_number}".encode()).hexdigest()[:16]
