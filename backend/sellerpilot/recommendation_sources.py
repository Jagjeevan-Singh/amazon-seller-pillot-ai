"""Read-only adapters from module ledgers and verified opportunity signals."""
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
import json

import sqlalchemy as sa

from sellerpilot import listing_repository as listings, operations_repository as ops, schema as db
from sellerpilot.config import IST
from sellerpilot.domain.listing import audit
from sellerpilot.domain.recommendations import OUTCOMES, digest, ranking
from sellerpilot.operations_api import PreviewInput, finance_rows, price_preview, pricing_cards

LINKS = {"autopilot": "/autopilot", "budget": "/budget-optimizer", "negation": "/negative-keywords",
         "campaign-workspace": "/campaign-launcher", "listing": "/listings", "inventory": "/inventory",
         "pricing": "/pricing", "profit": "/profit", "account": "/reports", "daypart": "/dayparting",
         "keyword": "/keywords"}
EMPTY = "A defensible impact range is unavailable."


def utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def wire(value):
    return json.loads(json.dumps(value, default=str, allow_nan=False))


def opportunity(key, source, category, title, problem, action, *, period=None, current=None, proposed=None,
                data=None, impact=None, risks=None, strategy="Sustainable contribution", factors=(2, 2, 2, 2, 1),
                dispatch="review", campaigns=(), products=(), term=None, match=None, intent="review",
                source_id=None, source_state=None, source_date=None, blockers=()):
    body = wire({"key": key, "source": source, "source_id": source_id, "route": LINKS[source], "category": category,
                 "title": title, "problem": problem, "action": action, "period": period,
                 "current": current, "proposed": proposed, "data": data or {}, "impact": impact or {"basis": EMPTY},
                 "risks": risks or ["Recheck source evidence before changing live settings."], "strategy": strategy,
                 "confidence": ("Unavailable", "Low", "Moderate", "High", "Source verified")[factors[1]],
                 "priority": ranking(*factors), "dispatch": dispatch, "campaigns": sorted(set(campaigns)), "products": sorted(set(products)),
                 "term": term, "match": match, "intent": intent, "source_date": source_date,
                 "approval_requirement": "Explicit local approval and module safety checks" if dispatch != "review" else "Local review only",
                 "blockers": list(blockers)})
    body["fingerprint"] = digest(body)
    body["source_state"] = OUTCOMES.get(source_state, source_state) if source_state else None
    return body


def native(session, account):
    t, a, e = db.optimization_recommendations.c, db.approval_requests.c, db.execution_records.c
    state = sa.select(a.state).where(a.account_id == t.account_id, a.recommendation_id == t.id).order_by(a.id.desc()).limit(1).scalar_subquery()
    outcome = sa.select(e.state).select_from(db.execution_records.join(db.approval_requests, sa.and_(
        e.approval_id == a.id, e.account_id == a.account_id))).where(
        a.account_id == t.account_id, a.recommendation_id == t.id).order_by(e.id.desc()).limit(1).scalar_subquery()
    rows = session.execute(sa.select(t.id, t.kind, t.proposal, t.created_at, state.label("decision"), outcome.label("execution"))
                           .where(t.account_id == account).order_by(t.id.desc()).limit(180))
    sku_ids = dict(session.execute(sa.select(db.skus.c.sku, db.skus.c.id).where(db.skus.c.account_id == account)).all())
    advertised = {}
    products, groups = db.advertised_products.c, db.ad_groups.c
    links = db.advertised_products.join(db.ad_groups, sa.and_(products.ad_group_id == groups.id, products.account_id == groups.account_id))
    for campaign, sku in session.execute(sa.select(groups.campaign_id, products.sku_id).select_from(links).where(
            products.account_id == account, products.sku_id.is_not(None))):
        advertised.setdefault(campaign, set()).add(sku)
    for row in rows:
        source, p = row.kind.split(":", 1)[0], row.proposal
        common = dict(source_id=row.id, source_state=row.execution or row.decision, source_date=utc(row.created_at).astimezone(IST).date())
        key = f"proposal:{row.id}"
        if source == "autopilot":
            grow = p.get("action") in {"increase", "experiment"}
            yield opportunity(key, source, "Profitable growth" if grow else "Advertising waste reduction",
                              p["label"], p["reason"], "Review the proposed bid in AutoPilot.",
                              period=p["period"], current={"bid_paise": p["current_paise"]}, proposed={"bid_paise": p["proposed_paise"]},
                              data={**p["evidence"], "limits": p["safety"]}, impact=p.get("effect"),
                              risks=["Bid response and incremental contribution remain uncertain."], strategy=p["strategy"],
                              factors=(3, {"high": 3, "moderate": 2, "low": 1}.get(p["confidence"], 1), 3, 3, 3 if grow else 2),
                              dispatch=source, campaigns=[p["campaign"]], products=[p["sku"]] if p.get("sku") else advertised.get(p["campaign"], ()),
                              intent="grow" if grow else "reduce", **common)
        elif source == "budget":
            changed = [a for a in p["allocations"] if a["current"] != a["proposed"]]
            growing = [a["campaign"] for a in changed if a["proposed"] > a["current"]]
            end = next((a["metrics"].get("mature_end") for a in changed), None)
            start = next((a["metrics"].get("mature_start") for a in changed), None)
            yield opportunity(key, source, "Budget optimization", "Campaign budget allocation",
                              "Campaign allocations diverge from the current opportunity and pacing model.", "Approve the bounded allocation for review.",
                              current={"daily_total_paise": p["before_paise"]}, proposed={"daily_total_paise": p["after_paise"]},
                              data={"changed_campaigns": changed, "daily_limit_paise": p["effective_daily_paise"]},
                              period={"start": start, "end": end} if end else None,
                              impact={"basis": p["projection_basis"], "per_campaign": [a["conditional_effect"] for a in changed]},
                              risks=["Budget changes can affect delivery and require verified account headroom."],
                              dispatch=source, campaigns=[a["campaign"] for a in changed],
                              products=set().union(*(advertised.get(key, ()) for key in growing)),
                              intent="grow" if growing else "reduce", factors=(4, 2, 3, 2, 3), **common)
        elif source == "negation":
            harvest = p["action"] == "harvest"
            yield opportunity(key, source, "Keyword harvesting" if harvest else "Advertising waste reduction",
                              p["term"], p["reason"], "Harvest the exact keyword." if harvest else "Review the negative keyword.",
                              current={"targeting": "Observed search term"}, proposed={"keyword": p["keyword"], "match": p["match_type"],
                              "bid_paise": p.get("bid_paise")}, period={"start": p["metrics"]["start"], "end": p["metrics"]["end"]},
                              data=p["metrics"], dispatch=source, campaigns=[p["campaign"]], term=p["keyword"], match=p["match_type"],
                              intent="harvest" if harvest else "exclude", factors=(3, 3, 3, 2, 2),
                              risks=["Search terms can overlap across campaigns. Verify destinations and protected terms."], **common)
        elif source == "campaign-workspace":
            plan, request = p["plan"], p["request"]
            grow = request.get("operation") in {"activate", "budget", "bid"} or plan["kind"] == "launch"
            scoped_products = set().union(*(advertised.get(key, ()) for key in (request.get("campaigns") or [])))
            if request.get("sku") in sku_ids:
                scoped_products.add(sku_ids[request["sku"]])
            yield opportunity(key, source, "Profitable growth" if grow else "Advertising waste reduction",
                              "Campaign " + ("launch" if plan["kind"] == "launch" else request.get("operation", "edit")),
                              plan["basis"], "Use the Campaign Workspace's revalidated local proposal.",
                              current={"campaigns": plan.get("campaigns", [])}, proposed={"operations": plan["rows"]},
                              blockers=plan["blockers"], risks=plan["warnings"] or ["Campaign changes can affect delivery."],
                              dispatch="campaign", campaigns=request.get("campaigns") or [], intent="grow" if grow else "reduce",
                              products=scoped_products, factors=(3, 2, 3, 2, 3), **common)


def advisories(session, engine, settings, account, today):
    if account is None:
        return
    for item in ops.inventory(session, account, today, include_history=False):
        stock, risk = item["stock"], item["inventory_risk"]
        if not item["fresh"] or not stock or risk not in {"critical", "out_of_stock", "recovering", "reorder", "excess"}:
            continue
        protective = risk in {"critical", "out_of_stock", "recovering"}
        action = "Hold advertising growth and review replenishment." if protective else (
            "Review a stock-supported clearance strategy." if risk == "excess" else "Review the replenishment plan.")
        yield opportunity(f"inventory:{item['id']}", "inventory", "Inventory protection", item["sku"] + " · " + risk.replace("_", " "),
                          "The latest stock and demand evidence warrants a review.", action, current={"available_units": stock["available"]},
                          proposed={"reorder_units": item["replenishment"], "safety_stock": item["safety_stock"]},
                          data={"snapshot": stock, "coverage_days": item["coverage_days"]}, period={"snapshot": stock["day"]},
                          impact={"cover_days": item["coverage_interval"], "basis": "Forecast coverage, not an advertising outcome."},
                          products=[item["id"]], intent="protect" if protective else "review", factors=(4 if protective else 2, 3, 3, 4 if protective else 2, 1))

    finance = finance_rows(engine, settings, today)
    quotes = ops.prices(session, account, today)
    for row, card in zip(finance, pricing_cards(finance, quotes)):
        sku, name, margin, offer = card["sku_id"], card["sku"], card["margin_pct"], card["current_price"]
        period = {"start": today - timedelta(days=28), "end": today - timedelta(days=1)}
        if margin is not None and (margin < 0 or card["target_margin"] is not None and margin < card["target_margin"]):
            yield opportunity(f"profit:{sku}", "profit", "Profit improvement", name + " · Contribution review",
                              "Observed contribution margin is below the product target or below zero.", "Review unit costs, refund basis and advertising spend.",
                              current={"margin_pct": margin}, proposed={"target_margin_pct": card["target_margin"]},
                              data={"units": card["sales_units"], "reported_sales": card["sales"]}, period=period,
                              products=[sku], factors=(4 if margin < 0 else 3, 3, 3, 3, 1))
        if offer and offer["tax_basis"] in {"exclusive", "inclusive"} and today - offer["day"] <= timedelta(days=7) and (
                offer["price"] <= 1_000_000 and (card["target_margin"] or 0) < 100):
            scenario = PreviewInput(price=offer["price"].quantize(Decimal(".01")), price_basis=offer["tax_basis"],
                                    target_margin=card["target_margin"] or 0)
            view = price_preview(scenario, row, quotes, (), today)
            floor = view["minimum_price"]
            if floor is not None and offer["price"] < floor:
                yield opportunity(f"pricing:{sku}", "pricing", "Pricing opportunities", name + " · Review price floor",
                                  "The observed item price is below the modeled contribution floor.", "Preview and approve a fresh scenario in Pricing Intelligence.",
                                  current={"price_inr": offer["price"]}, proposed={"price_floor_inr": floor},
                                  period=period, data={"offer": offer, "scenario_margin": view["margin_pct"]}, products=[sku],
                                  risks=["The scenario holds sales volume fixed. Demand response is unknown."], factors=(3, 2, 3, 3, 2))
    for key, record in ops.configurations(session, account, ops.PRICE)[:25]:
        yield opportunity(key, "pricing", "Pricing opportunities", f"SKU {record['sku_id']} · Approved price scenario",
                          "An explicit local price review was recorded.", "Review the approved scenario in Pricing Intelligence.",
                          proposed={"price_inr": record["price"]}, data=record, period={"approved_on": record["day"]},
                          source_state=record["status"], factors=(2, 2, 3, 1, 2))
    for product in listings.products(session, account, limit=60):
        ident = product["id"]
        _, facts, limits, baseline, draft, _ = listings.workspace(session, account, ident)
        selected = draft or baseline
        if not selected:
            continue
        content = listings.row_content(selected, facts.locale)
        findings = audit(content, facts, limits)
        if findings["blocking"] or findings["score"] is not None and findings["score"] < 85 or draft:
            approved = selected["attributes"].get("kind") == "approved"
            yield opportunity(f"listing:{ident}:{selected['version']}", "listing", "Listing improvement", product["sku"] + " · Listing review",
                              "The saved listing version has audit findings or draft changes.", "Review the findings and any copy changes in Listing Builder.",
                              current={"title": listings.row_content(baseline, facts.locale).title} if baseline else None,
                              proposed={"title": content.title}, data={"score": findings["score"], "findings": findings["findings"][:10]},
                              period={"listing_version": selected["version"], "as_of": utc(selected["created_at"]).astimezone(IST).date()},
                              products=[ident], factors=(2, 2, 3, 3 if findings["blocking"] else 1, 1), source_state="approved" if approved else None,
                              risks=["SellerPilot audit scores are proprietary. Verify product facts and Amazon requirements."])

    jobs = db.import_jobs.c
    committed = set(session.scalars(sa.select(jobs.id).where(jobs.account_id == account, jobs.status == "committed")))
    keyword = ops.configuration(session, account, "keyword-intelligence")
    for term, value in (keyword["configuration"].get("items", {}) if keyword else {}).items():
        handoff = value.get("harvest")
        if not handoff or not handoff["jobs"] or not set(handoff["jobs"]) <= committed or handoff["day"] < (today - timedelta(days=14)).isoformat():
            continue
        yield opportunity("keyword:" + digest(term)[:24], "keyword", "Keyword harvesting", term,
                          "Keyword Intelligence has an approved harvest handoff backed by current import jobs.",
                          "Open the harvest handoff to draft a Campaign Launcher proposal.",
                          data=handoff, proposed={"keyword": term, "match": "exact"}, period={"approved_on": handoff["day"]},
                          term=term, intent="harvest", source_state="approved", products=[handoff["sku_id"]], factors=(2, 3, 3, 2, 2))

    alerts = db.report_alerts.c
    alert_start = datetime.combine(today - timedelta(days=7), time.min, IST).astimezone(timezone.utc)
    for row in session.execute(sa.select(alerts.id, alerts.title, alerts.detail, alerts.kind, alerts.created_at).where(
            alerts.account_id == account, alerts.kind.in_(("authorization", "stale_data", "job_failure", "unusual_campaign",
                                                            "abnormal_spend", "increasing_acos", "sales_decline")),
            alerts.created_at >= alert_start).order_by(alerts.id.desc()).limit(40)):
        yield opportunity(f"alert:{row.id}", "account", "Account health", row.title, row.detail, "Review the local alert and underlying source.",
                          data={"alert": row.kind, "reference": row.id}, period={"detected_on": utc(row.created_at).astimezone(IST).date()},
                          factors=(3, 3, 3, 4 if row.kind in {"authorization", "job_failure"} else 2, 1))
    dayparts = db.daypart_jobs.c
    for row in session.execute(sa.select(dayparts.id, dayparts.slot, dayparts.campaign_id, dayparts.multiplier, dayparts.status, dayparts.reason)
            .where(dayparts.account_id == account).order_by(dayparts.slot.desc()).limit(24)):
        yield opportunity(f"daypart:{row.id}", "daypart", "Account health" if row.status in {"blocked", "missed", "expired"} else "Budget optimization",
                          f"Campaign {row.campaign_id} · Daypart slot", row.reason, "Review the scheduled slot in Dayparting.",
                          current={"baseline_bps": 10000}, proposed={"multiplier_bps": row.multiplier}, campaigns=[row.campaign_id],
                          period={"slot": utc(row.slot).astimezone(IST).isoformat()}, data={"local_status": row.status}, source_state=row.status,
                          factors=(2, 2, 3, 2, 2))
