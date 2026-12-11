"""Deterministic opportunity ranking and execution-plan conflict rules."""
from hashlib import sha256
import json

from sellerpilot.domain.negation import contains, normalized

CATEGORIES = (
    "Profit improvement", "Advertising waste reduction", "Profitable growth", "Keyword harvesting",
    "Budget optimization", "Listing improvement", "Inventory protection", "Pricing opportunities", "Account health",
)
OUTCOMES = {
    "pending": "proposed", "approved_for_review": "approved", "approved_local": "approved",
    "withdrawn": "rejected", "withdrawn_after_export": "exported", "blocked": "failed",
    "expired": "failed", "missed": "failed",
}
CLOSED = {"reviewed", "simulated", "exported", "submitted", "confirmed", "reverted"}
PROTECT = {"Inventory protection", "Advertising waste reduction"}


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def ranking(impact, confidence, evidence, urgency, risk):
    # Inputs are 0–4 ordinal grades. The score is for sorting, not a profit forecast.
    factors = {"impact": impact, "confidence": confidence, "evidence": evidence, "urgency": urgency, "risk": risk}
    weights = {"impact": 30, "confidence": 20, "evidence": 20, "urgency": 20, "risk": -10}
    score = sum(factors[key] * weights[key] for key in weights) / 4
    return {"score": max(0, round(score, 1)), "factors": factors, "weights": weights}


def keyword_conflict(left, right):
    if left.get("term") and right.get("term") and {left["intent"], right["intent"]} == {"harvest", "exclude"}:
        a, b = normalized(left["term"]), normalized(right["term"])
        # Phrase negation can also suppress an exact harvest without sharing its ad group.
        negative = left if left["intent"] == "exclude" else right
        phrase, harvest = (a, b) if negative is left else (b, a)
        if a == b or (negative.get("match") or "").replace("_", " ").lower() == "negative phrase" and contains(harvest, phrase):
            return "A negative target would block a proposed harvest."
    return None


def conflict(left, right):
    if left["key"] == right["key"]:
        return "Duplicate recommendation."
    reason = keyword_conflict(left, right)
    if reason:
        return reason
    if left["dispatch"] != "review" and right["dispatch"] != "review":
        if set(left["campaigns"]) & set(right["campaigns"]):
            return "Both operations change or reserve the same campaign."
        return "Native changes run one at a time so account spending and source revisions can be revalidated between steps."
    # Inventory protection takes precedence over a mapped proposal to grow exposure.
    if ((left["intent"], right["intent"]) in {("protect", "grow"), ("grow", "protect")}
            and set(left["products"]) & set(right["products"])):
        return "A mapped inventory protection issue blocks growth."
    return None


def sort_key(item):
    return (0 if item["category"] in PROTECT else 1, -item["priority"]["score"], item["key"])


def make_plan(items, selected, stopped, control_revision):
    existing = {item["key"]: item for item in items}
    eligible, excluded = [], []
    for key in sorted(set(selected)):
        item = existing.get(key)
        if item is None:
            excluded.append({"key": key, "reason": "Recommendation is outside the current workspace or evidence window."})
        elif stopped:
            excluded.append({"key": key, "reason": "Global emergency stop or pause is engaged."})
        elif item["status"] != "approved":
            excluded.append({"key": key, "reason": "Approve the current evidence first."})
        elif item.get("applied"):
            excluded.append({"key": key, "reason": "This recommendation already has a local outcome."})
        elif item.get("blockers"):
            excluded.append({"key": key, "reason": "Resolve the source module's blockers first."})
        else:
            eligible.append(item)
    steps = []
    protective = [item for item in items if item["intent"] == "protect" and item["status"] not in CLOSED]
    committed_keywords = [item for item in items if item.get("applied") and not item.get("stale") and
                          item["status"] in {"approved", "simulated", "exported", "submitted", "confirmed"} and item.get("term")]
    for item in sorted(eligible, key=sort_key):
        conflict_reason = next((reason for prior in [*protective, *steps] if item["key"] != prior["key"]
                                and (reason := conflict(item, prior))), None)
        if not conflict_reason:
            conflict_reason = next((reason for prior in committed_keywords if (reason := keyword_conflict(item, prior))), None)
        if conflict_reason:
            excluded.append({"key": item["key"], "reason": conflict_reason})
        else:
            steps.append(item)
    token = digest([control_revision, [(item["key"], item["fingerprint"], item["revision"]) for item in steps], excluded])
    return {"steps": [{"key": item["key"], "title": item["title"], "dispatch": item["dispatch"]} for item in steps],
            "excluded": excluded, "token": token}
