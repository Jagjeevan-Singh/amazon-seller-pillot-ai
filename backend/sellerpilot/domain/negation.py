"""Conservative search-term evidence and scoped recommendation rules."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
import re
import unicodedata

from pydantic import BaseModel, Field, field_validator

from sellerpilot.domain.autopilot import Row, posterior
from sellerpilot.domain.metrics import complete_total


def normalized(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join("".join(char if char.isalnum() or unicodedata.category(char).startswith("M") else " "
                            for char in text).split())


def contains(term, phrase):
    return f" {phrase} " in f" {term} "


def concepts(text):
    # Small domain vocabulary. Equivalents can protect plausible queries from exclusion.
    aliases = {"café": "coffee", "cafe": "coffee", "kapi": "coffee", "kaapi": "coffee",
               "कॉफी": "coffee", "काफी": "coffee", "espresso": "coffee", "cappuccino": "coffee",
               "latte": "coffee", "mocha": "coffee", "beans": "bean", "roasted": "roast"}
    return {aliases.get(token, token) for token in normalized(text).split()}


class Destination(BaseModel):
    ad_group: int = Field(gt=0)
    bid_paise: int = Field(gt=0, le=100_000)
    manual_confirmed: bool


class NegationSettings(BaseModel):
    model_config = {"extra": "forbid"}
    protected: list[str] = Field(default_factory=list, max_length=250)
    relevant: list[str] = Field(default_factory=list, max_length=250)
    irrelevant_phrases: list[str] = Field(default_factory=list, max_length=100)
    min_clicks: int = Field(35, ge=25, le=5000)
    min_spend_paise: int = Field(10_000, ge=100, le=100_000_000)
    destinations: dict[int, Destination] = Field(default_factory=dict, max_length=100)
    product_terms: dict[int, str] = Field(default_factory=dict, max_length=300)

    @field_validator("product_terms")
    @classmethod
    def clean_catalog(cls, values):
        if any(len(value) > 250 or not normalized(value) for value in values.values()):
            raise ValueError("Product relevance vocabulary must be nonempty and at most 250 characters")
        return values

    @field_validator("protected", "relevant", "irrelevant_phrases")
    @classmethod
    def clean(cls, values):
        if any(len(value) > 100 or not normalized(value) for value in values):
            raise ValueError("Terms must be nonempty and at most 100 characters")
        return sorted({normalized(value) for value in values})


@dataclass
class TermEvidence:
    term: str
    campaign: int
    group: int
    sku: int | None
    catalog: str
    rows: list[Row]
    target_cpa: int | None
    stock: int | None
    campaign_key: str
    group_key: str
    target_count: int


def aggregate(rows):
    return [complete_total(getattr(r, key) for r in rows) for key in ("clicks", "orders", "spend", "sales")]


def term_candidates(evidence, config, today, delay, groups, existing, eligible):
    end = today - timedelta(days=delay + 1)
    start = end - timedelta(days=29)
    mature = {}
    sibling = defaultdict(list)
    for e in evidence:
        key = (e.group, normalized(e.term))
        rows = [r for r in e.rows if start <= r.day <= end]
        guard = [r for r in e.rows if end - timedelta(days=89) <= r.day <= end]
        mature[key] = rows, guard
        sibling[normalized(e.term)].append(e)
    plans = []
    for e in evidence:
        term = normalized(e.term)
        rows, guard_rows = mature[(e.group, term)]
        clicks, orders, spend, sales = aggregate(rows)
        guard_clicks, guard_orders, guard_spend, _ = aggregate(guard_rows)
        known = clicks is not None and orders is not None and orders <= clicks and spend is not None
        cv = posterior(orders, clicks, 4) if known and clicks else None
        cpc = spend / clicks if cv else None
        profitable = cv is not None and e.target_cpa and cv[1] * e.target_cpa > cpc
        upper_unprofitable = cv is not None and e.target_cpa and cv[2] * e.target_cpa < cpc
        prior_profit = (guard_clicks and guard_orders and guard_spend is not None and e.target_cpa
                        and guard_orders * e.target_cpa >= guard_spend)
        blocked = any(contains(term, phrase) for phrase in config.protected)
        related = any(contains(term, phrase) for phrase in config.relevant)
        vocabulary = e.catalog + " " + config.product_terms.get(e.sku, "")
        catalog_tokens = set(normalized(vocabulary).split())
        term_tokens, catalog_concepts = concepts(term), concepts(vocabulary)
        overlap = catalog_concepts & term_tokens
        similarity = len(overlap) / len(term_tokens) if term_tokens and catalog_tokens else None
        denied = [phrase for phrase in config.irrelevant_phrases if contains(term, phrase)]
        split = start + timedelta(days=15)
        early, late = [aggregate([r for r in rows if (r.day >= split) == side]) for side in (False, True)]
        persistent = (e.target_cpa and all(n is not None and n >= 10 and o is not None and cost is not None
                      and cost > o * e.target_cpa for n, o, cost, _ in (early, late)))
        enough = (known and clicks >= config.min_clicks and spend >= config.min_spend_paise
                  and len({r.day for r in rows if r.clicks}) >= 5 and max(r.day for r in rows) >= end - timedelta(days=9))
        if (not term or len(e.term) > 80 or len(term.split()) > 10 or re.fullmatch(r"b0[a-z0-9]{8}", term)
            or (eligible and e.campaign not in eligible)):
            continue
        duplicate = e.target_count > 1 or len(sibling[term]) > 1
        base = {"term": e.term, "campaign": e.campaign, "group": e.group, "campaign_key": e.campaign_key,
                "group_key": e.group_key, "metrics": {"clicks": clicks, "orders": orders, "spend_paise": spend,
                "attributed_sales_paise": sales, "conversion_interval": list(cv) if cv else None,
                "target_cpa_paise": e.target_cpa, "catalog_concept_overlap": similarity, "source_target_count": e.target_count,
                "source_group_count": len(sibling[term]), "start": start.isoformat(), "end": end.isoformat()},
                "approval_required": True}
        destination = config.destinations.get(e.sku)
        target = groups.get(destination.ad_group) if destination and destination.manual_confirmed else None
        source_existing = existing.get(e.group, set())
        destination_existing = existing.get(destination.ad_group, set()) if destination else set()
        if (profitable and enough and orders >= 3 and e.stock and target and target["sku"] == e.sku
                and destination.ad_group != e.group and term not in destination_existing
                and not denied and destination.bid_paise <= e.target_cpa * cv[1]
                and (not eligible or target["campaign"] in eligible)):
            plans.append({**base, "action": "harvest", "keyword": e.term, "match_type": "exact",
                          "destination_group": destination.ad_group, "destination_campaign_key": target["campaign_key"],
                          "destination_group_key": target["group_key"], "bid_paise": destination.bid_paise,
                          "reason": "Mature conversions support an exact keyword below the conservative profitable CPC ceiling."})
        elif (not blocked and not prior_profit and not related and enough and upper_unprofitable and persistent
              and orders == 0 and guard_orders == 0 and catalog_tokens
              and not any(other is not e and any(r.orders for r in mature[other.group, term][1]) for other in sibling[term])
              and (denied or similarity == 0)
              and term not in source_existing):
            phrase = next((p for p in denied if 1 < len(p.split()) <= 4 and len(p) <= 80
                           and not any(contains(p, q) or contains(q, p) for q in config.protected + config.relevant)
                           and not (concepts(p) & catalog_concepts)
                           and all(not contains(normalized(other.term), p) or (
                               other.group == e.group and other is e) for other in evidence)), None)
            plans.append({**base, "action": "negate", "keyword": phrase or e.term,
                          "match_type": "negative phrase" if phrase else "negative exact",
                          "reason": "Sustained losses across both mature subperiods, low relevance and no observed conversions in the 90-day guard."})
        elif enough and persistent and upper_unprofitable and not blocked:
            plans.append({**base, "action": "review_efficiency", "keyword": e.term, "match_type": None,
                          "approval_required": False,
                          "reason": "Mature spend exceeds the product's profit target. Review bids and coverage while preserving safeguards for relevant or converting searches."})
        elif duplicate and clicks:
            plans.append({**base, "action": "review_overlap", "keyword": e.term, "match_type": None,
                          "approval_required": False,
                          "reason": "The term appears under multiple targets or ad groups. Review routing and attribution before changing coverage."})
    # Avoid duplicate harvests into the same destination from multiple discovery groups.
    ordered = sorted(plans, key=lambda p: (not p["approval_required"], -(p["metrics"]["orders"] or 0),
                                           -(p["metrics"]["spend_paise"] or 0), p["group"], p["term"]))
    seen = set()
    result = []
    for plan in ordered:
        key = (plan["action"], plan.get("destination_group", plan["group"]), normalized(plan["keyword"]), plan["match_type"])
        if key not in seen:
            result.append(plan)
            seen.add(key)
    return result
