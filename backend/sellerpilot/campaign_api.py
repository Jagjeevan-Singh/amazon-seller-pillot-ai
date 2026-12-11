"""Campaign workspace, explicit local approvals, simulation and bulksheet export."""
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
import re
from typing import Annotated, Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from sellerpilot import schema as db
from sellerpilot.autopilot import audited, now
from sellerpilot.autopilot_provider import paise
from sellerpilot.campaign_provider import CHANNELS, LocalCampaignProvider
from sellerpilot.config import IST, Mode
from sellerpilot.domain.campaigns import BudgetEdit, ID_PATTERN, LaunchRequest, build_launch, demo_key, row
from sellerpilot.domain.metrics import summarize
from sellerpilot.domain.negation import normalized
from sellerpilot.import_repository import find_account, locked_account
from sellerpilot.planning_api import autopilot_state, ensure_open
from sellerpilot.planning_export import MAX_TEMPLATE, render_sp_workbook


recommendations = db.optimization_recommendations
decisions = db.approval_requests
executions = db.execution_records
PREFIX = "campaign-workspace:"


def today_ist():
    return datetime.now(IST).date()


def history(session, account, *, limit=60, simulated=False):
    query = sa.select(recommendations.c.id, recommendations.c.proposal, recommendations.c.created_at,
                      decisions.c.state, decisions.c.decided_at).select_from(
        recommendations.outerjoin(decisions, sa.and_(recommendations.c.account_id == decisions.c.account_id,
            recommendations.c.id == decisions.c.recommendation_id))).where(
        recommendations.c.account_id == account, recommendations.c.kind.like(PREFIX + "%"))
    if simulated:
        query = query.where(decisions.c.state == "simulated").order_by(decisions.c.decided_at, recommendations.c.id)
    else:
        query = query.order_by(recommendations.c.id.desc()).limit(limit)
    return [{**r.proposal["plan"], "id": r.id, "status": r.state or "pending",
             "created_at": r.created_at, "decided_at": r.decided_at, "amazon_confirmation": None}
            for r in session.execute(query)]


def simulations(data, records):
    campaigns = {c["external_id"]: c for c in data["campaigns"]}
    empty = summarize([]).model_dump(mode="json")
    for entry in records:
        created = {}
        groups = {}
        for index, r in enumerate(entry["rows"]):
            campaign_key = r["campaign id"]
            entity = r["entity"]
            key = created.get(campaign_key, campaign_key)
            if entity == "Campaign" and r["operation"] == "Create":
                external = demo_key(entry["id"], index)
                created[campaign_key] = external
                campaigns[external] = {"id": -(entry["id"] * 1000 + index + 1), "name": r["campaign name"],
                    "external_id": external, "ad_type": "SP", "status": r["state"], "daily_paise": r["daily budget"],
                    "groups": [], "metrics": empty, "prior": empty, "sku_ids": [], "sku_contribution": None,
                    "observed_day": None, "simulated": True}
                continue
            c = campaigns.get(key)
            if not c:
                continue
            if entity == "Campaign":
                for field, dest in (("state", "status"), ("daily budget", "daily_paise"), ("campaign name", "name")):
                    if field in r:
                        c[dest] = r[field]
                c["simulated"] = True
                continue
            group_key = r.get("ad group id")
            if entity == "Ad Group" and r["operation"] == "Create":
                group = {"id": -(entry["id"] * 1000 + index + 1), "external_id": demo_key(entry["id"], index),
                         "name": r["ad group name"], "status": r["state"], "targets": [], "products": [], "metrics": None}
                c["groups"].append(group)
                groups[group_key] = group
                continue
            group = groups.get(group_key) or next((g for g in c["groups"] if g["external_id"] == group_key), None)
            if group is None and entity == "Campaign Negative Keyword":
                group = next((g for g in c["groups"] if g["external_id"] is None), None)
                if group is None:
                    group = {"id": -(entry["id"] * 1000 + index + 1), "external_id": None, "name": "Campaign exclusions",
                             "status": None, "targets": [], "products": [], "metrics": None}
                    c["groups"].append(group)
            if group is None:
                continue
            if entity == "Product Ad":
                product = next((item for item in data["catalog"] if item["sku"] == r["sku"]), {})
                group["products"].append({"id": -(entry["id"] * 1000 + index + 1), "sku": r["sku"],
                    "asin": product.get("asin"), "sku_id": product.get("id"), "metrics": empty})
                if product.get("id") is not None:
                    c["sku_ids"] = [product["id"]]
                continue
            kind = {"Keyword": "keyword", "Product Targeting": "product",
                    "Negative Keyword": "negative", "Campaign Negative Keyword": "negative"}.get(entity)
            if kind is None:
                continue
            id_field = "product targeting id" if kind == "product" else "keyword id"
            if r["operation"] == "Create":
                group["targets"].append({"id": -(entry["id"] * 1000 + index + 1), "kind": kind,
                    "external_id": demo_key(entry["id"], index), "name": r.get("keyword text", r.get("product targeting expression")),
                    "match": r.get("match type", "product"), "status": "enabled", "bid_paise": r.get("bid"), "metrics": empty})
            else:
                for target in group["targets"]:
                    if target["external_id"] == r.get(id_field):
                        target["bid_paise"] = r.get("bid", target["bid_paise"])
                        target["status"] = r.get("state", target["status"])
    data["campaigns"] = list(campaigns.values())


def launch_plan(request, data, controls, day, demo):
    product = next((p for p in data["catalog"] if p["sku"] == request.sku and p["asin"] == request.asin), None)
    if not product:
        raise ValueError("Choose a listed ASIN and SKU pair from the local catalog")
    names = {normalized(c["name"]) for c in data["campaigns"]} | data.get("reserved_names", set())
    targets = {(normalized(t["name"]), t["match"].casefold()) for c in data["campaigns"]
               if product["id"] in c["sku_ids"] and c["status"] != "archived"
               for group in c["groups"] for t in group["targets"] if t["kind"] != "negative" and t["status"] != "archived"}
    return build_launch(request, product, day, names, targets, controls.configuration.limit_paise, demo)


def edit_plan(request, data, controls, demo):
    scoped = sorted((c for c in data["campaigns"] if c["id"] in request.campaigns), key=lambda c: c["id"])
    if len(scoped) != len(request.campaigns):
        raise ValueError("Choose campaigns from this account")
    if any(not CHANNELS[c["ad_type"]]["drafts"] or c["status"] == "archived" for c in scoped):
        raise ValueError("Only Sponsored Products with supported states can be edited")
    operation = request.operation
    rows, blockers = [], []
    delta = 0
    if operation in {"bid", "archive_negative", "rename"} and len(scoped) != 1:
        raise ValueError("Choose one campaign for this operation")
    for c in scoped:
        campaign = c["external_id"]
        if not demo and not re.fullmatch(ID_PATTERN, campaign):
            blockers.append(f"Import the Amazon campaign ID for {c['name']}.")
        if controls.configuration.eligible_campaigns and c["id"] not in controls.configuration.eligible_campaigns and operation != "pause":
            blockers.append(f"{c['name']} is outside AutoPilot's enabled campaign scope.")
        if operation in {"pause", "activate"}:
            desired = "paused" if operation == "pause" else "enabled"
            if c["status"] == desired:
                continue
            if c["status"] not in {"paused", "enabled"}:
                blockers.append(f"Import a current state snapshot for {c['name']}.")
            if operation == "activate":
                if c["daily_paise"] is None:
                    blockers.append(f"Import a daily budget for {c['name']}.")
                else:
                    delta += c["daily_paise"]
                known = [p for p in data["catalog"] if p["id"] in c["sku_ids"]]
                if not known or any(not p["stock"] or not p.get("max_cpc_paise") for p in known):
                    blockers.append(f"{c['name']} needs sellable inventory and Profit Intelligence evidence.")
            rows.append(row("Campaign", "Update", campaign_id=campaign, state=desired))
        elif operation == "budget":
            if request.value_paise is None:
                raise ValueError("Enter a positive daily budget")
            old = c["daily_paise"]
            if old == request.value_paise:
                continue
            if old is None:
                blockers.append(f"Import the current daily budget for {c['name']}.")
            else:
                change = request.value_paise - old
                if abs(change) * 100 > old * 15:
                    blockers.append(f"{c['name']} exceeds the 15% budget change limit.")
                delta += max(0, change)
            rows.append(row("Campaign", "Update", campaign_id=campaign, daily_budget=request.value_paise))
        elif operation == "rename":
            name = request.text or ""
            if not normalized(name) or any(other["id"] != c["id"] and normalized(other["name"]) == normalized(name)
                                           for other in data["campaigns"]):
                raise ValueError("Enter a nonempty unique campaign name")
            if name == c["name"]:
                continue
            rows.append(row("Campaign", "Update", campaign_id=campaign, campaign_name=name))
        elif operation == "negative":
            keyword = request.text or ""
            if not normalized(keyword) or len(normalized(keyword).split()) > 10:
                raise ValueError("Enter a negative exact keyword of up to ten words and 80 characters")
            existing = [t for group in c["groups"] for t in group["targets"]
                        if normalized(t["name"]) == normalized(keyword) and t["status"] != "archived"]
            if existing:
                blockers.append(f"{c['name']} has matching existing targeting. Use Smart Negation for a performance review.")
            rows.append(row("Campaign Negative Keyword", "Create", campaign_id=campaign,
                            keyword_text=keyword, match_type="negative exact", state="enabled"))
        else:
            desired_kind = {"negative"} if operation == "archive_negative" else {"keyword", "product"}
            matches = [(g, t) for g in c["groups"] for t in g["targets"]
                       if t["id"] == request.entity_id and t["kind"] in desired_kind
                       and (request.entity_kind is None or request.entity_kind == t["kind"])]
            if len(matches) != 1:
                raise ValueError("Select the exact target from this campaign")
            group, target = matches[0]
            if not target["external_id"] or (not demo and not re.fullmatch(ID_PATTERN, target["external_id"])):
                blockers.append("Import an Amazon entity ID in a current bulk state snapshot.")
            if group["external_id"] is not None and not demo and not re.fullmatch(ID_PATTERN, group["external_id"]):
                blockers.append("Import the Amazon ad group ID.")
            if target["status"] not in {"enabled", "paused"}:
                blockers.append("The entity must have a known enabled or paused state.")
            common = {"campaign_id": campaign, "ad_group_id": group["external_id"]}
            if operation == "archive_negative":
                entity = "Negative Keyword" if group["external_id"] else "Campaign Negative Keyword"
                rows.append(row(entity, "Update", **common, keyword_id=target["external_id"], state="archived"))
                continue
            bid = request.value_paise
            if bid is None:
                raise ValueError("Enter the proposed bid")
            old = target["bid_paise"]
            policy = controls.configuration.account
            if old == bid:
                continue
            if (old is None or abs(bid - old) * 100 > old * (policy.increase_pct if old and bid > old else policy.decrease_pct)
                    or not policy.min_bid <= bid <= policy.max_bid):
                blockers.append("The target needs a known bid within the current AutoPilot movement limits.")
            if old is not None and bid > old:
                blockers.append("Use AutoPilot for bid increases so placement multipliers and profitable CPC can be checked.")
            identity = {"keyword_id": target["external_id"]} if target["kind"] == "keyword" else {"product_targeting_id": target["external_id"]}
            rows.append(row("Keyword" if target["kind"] == "keyword" else "Product Targeting", "Update", **common, **identity, bid=bid))
    if delta:
        limit = request.account_limit_paise
        configured = controls.configuration.limit_paise
        known = sum(c["daily_paise"] or 0 for c in data["campaigns"] if c["status"] == "enabled")
        if (limit is None or request.existing_daily_paise is None or request.existing_daily_paise < known
                or request.existing_daily_paise + delta > min(limit, configured or limit)):
            blockers.append("Document the existing daily commitments and sufficient account headroom for all proposed increases.")
    if not rows:
        raise ValueError("The selected campaigns already have those values")
    return {"kind": "edit", "rows": rows, "campaigns": [{"campaign": c["name"], "status": c["status"],
             "daily_paise": c["daily_paise"]} for c in scoped],
            "blockers": list(dict.fromkeys(blockers)), "warnings": [],
            "basis": "Bounded local campaign changes based on imported or simulated state."}


def create_campaign_router(engine, settings, provider=None, *, actions=None):
    provider = provider or LocalCampaignProvider(engine, settings)
    demo = settings.mode is Mode.DEMO
    local = settings.mode in {Mode.MANUAL, Mode.DEMO}
    router = APIRouter(prefix="/api/v1/campaign-workspace", tags=["Campaign workspace"])

    def write(request: Request, marker: Annotated[str | None, Header(alias="X-SellerPilot-Campaigns")] = None):
        if not local:
            raise HTTPException(403, "This workspace has no authorized campaign adapter.")
        if marker != "1" or request.headers.get("sec-fetch-site") == "cross-site":
            raise HTTPException(403, "Campaign changes require the local workspace header.")

    def load(session, account, start, end, day):
        result = provider.load(session, account, start, end, day)
        if demo:
            simulations(result, history(session, account, simulated=True))
        return result

    @router.get("")
    def overview(start: date | None = None, end: date | None = None):
        day = today_ist()
        last = end or day
        first = start or last - timedelta(days=29)
        if not day - timedelta(days=3650) <= first <= last <= day or (last - first).days > 89:
            raise HTTPException(422, "Choose an inclusive reporting window of up to 90 days through today.")
        channels = {k: {**v, "read": local, "drafts": local and v["drafts"], "bulk": local and not demo and v["bulk"]}
                    for k, v in CHANNELS.items()}
        if not local:
            return {"mode": settings.mode, "capabilities": channels, "campaigns": [], "catalog": [], "history": []}
        with Session(engine) as session:
            account = find_account(session, settings.mode)
            data = load(session, account, first, last, day)
            data.pop("snapshot")
            return {**data, "mode": settings.mode, "capabilities": channels, "history": history(session, account)}

    def fresh(session, account, kind, request, day):
        controls = autopilot_state(session, account)
        ensure_open(controls)
        data = load(session, account, day - timedelta(days=29), day, day)
        if kind == "launch" and not demo:
            data["reserved_names"] = {normalized(r["campaign name"]) for previous in history(session, account, limit=None)
                if previous["status"] == "exported" and previous["kind"] == "launch"
                for r in previous["rows"] if r["entity"] == "Campaign" and r["operation"] == "Create"}
        try:
            return launch_plan(request, data, controls, day, demo) if kind == "launch" else edit_plan(request, data, controls, demo)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    def preview(kind, body, save):
        day = today_ist()
        with Session(engine) as session, session.begin():
            account = locked_account(session, settings.mode) if save else find_account(session, settings.mode)
            plan = fresh(session, account, kind, body, day)
            if not save:
                return plan
            parameters = body.model_dump(mode="json")
            for field in {"campaigns", "strategies", "competitor_asins"} & parameters.keys():
                parameters[field] = sorted(parameters[field])
            payload = {"request": parameters, "plan": plan}
            compact = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
            key = PREFIX + sha256(compact.encode()).hexdigest()
            identifier = session.scalar(sa.select(recommendations.c.id).where(
                recommendations.c.account_id == account, recommendations.c.kind == key))
            if identifier is None:
                identifier = session.scalar(recommendations.insert().values(account_id=account, kind=key,
                    created_at=now(), proposal=payload).returning(recommendations.c.id))
                audited(session, account, "campaign_draft_saved", {"proposal_id": identifier, "rows": len(plan["rows"])})
            return {"id": identifier, **plan}

    @router.post("/launch/{action}", dependencies=[Depends(write)])
    def launch(action: Literal["preview", "save"], body: LaunchRequest):
        return preview("launch", body, action == "save")

    @router.post("/edit/{action}", dependencies=[Depends(write)])
    def edit(action: Literal["preview", "save"], body: BudgetEdit):
        return preview("edit", body, action == "save")

    def locked_proposal(session, identifier, account=None):
        if account is None:
            account = locked_account(session, settings.mode)
        saved = session.scalar(sa.select(recommendations.c.proposal).where(
            recommendations.c.account_id == account, recommendations.c.id == identifier,
            recommendations.c.kind.like(PREFIX + "%")))
        if not saved:
            raise HTTPException(404, "Campaign proposal not found.")
        status = session.execute(sa.select(decisions).where(decisions.c.account_id == account,
                                                decisions.c.recommendation_id == identifier)).one_or_none()
        return account, saved, status

    def checked(session, account, saved):
        old = saved["plan"]
        cls = LaunchRequest if old["kind"] == "launch" else BudgetEdit
        try:
            actual = fresh(session, account, old["kind"], cls.model_validate(saved["request"]), today_ist())
        except HTTPException as error:
            if error.status_code == 422:
                raise HTTPException(409, "Campaign evidence changed. Save a fresh proposal.") from error
            raise
        if actual != old:
            raise HTTPException(409, "Campaign evidence changed. Save a fresh proposal.")
        if old["blockers"]:
            raise HTTPException(409, "Resolve the proposal's blockers before approval.")
        return old

    def status_update(session, account, identifier, prior, state):
        timestamp = now()
        values = {"state": state, "decided_at": timestamp, "decided_by": "local-operator"}
        if prior:
            session.execute(decisions.update().where(decisions.c.id == prior.id, decisions.c.account_id == account).values(**values))
            return prior.id
        return session.scalar(decisions.insert().values(account_id=account, recommendation_id=identifier,
                              requested_at=timestamp, **values).returning(decisions.c.id))

    def transition_locked(session, account, identifier, action):
        _, saved, prior = locked_proposal(session, identifier, account)
        state = {"approve": "approved", "simulate": "simulated", "withdraw": "withdrawn"}[action]
        if prior and prior.state == state:
            return {"status": state, "amazon_confirmation": None}
        if prior and prior.state in {"exported", "simulated", "withdrawn"}:
            raise HTTPException(409, "This proposal already has a final local outcome.")
        if action != "withdraw":
            checked(session, account, saved)
        if action == "simulate" and (not demo or not prior or prior.state != "approved"):
            raise HTTPException(409, "Only an approved Demo proposal can be simulated.")
        approval = status_update(session, account, identifier, prior, state)
        if action == "simulate":
            session.execute(executions.insert().values(account_id=account, approval_id=approval,
                idempotency_key=f"campaign-simulation:{identifier}", state="simulated", created_at=now(), completed_at=now()))
        audited(session, account, "campaign_" + state, {"proposal_id": identifier})
        return {"status": state, "amazon_confirmation": None}

    if actions is not None:
        actions['campaign'] = transition_locked

    @router.post("/proposals/{identifier}/{action}", dependencies=[Depends(write)])
    def transition(identifier: int, action: Literal["approve", "simulate", "withdraw"]):
        with Session(engine) as session, session.begin():
            account = locked_account(session, settings.mode)
            return transition_locked(session, account, identifier, action)

    @router.post("/file/{identifier}", dependencies=[Depends(write)])
    def export(identifier: int, template: Annotated[UploadFile, File()], validate: bool = Query(default=False)):
        if demo:
            raise HTTPException(409, "Demo drafts can be simulated. Amazon workbooks require Manual mode.")
        content = template.file.read(MAX_TEMPLATE + 1)
        if len(content) > MAX_TEMPLATE:
            raise HTTPException(413, "Template exceeds 4 MiB.")
        with Session(engine) as session, session.begin():
            account, saved, prior = locked_proposal(session, identifier)
            if not validate and (prior is None or prior.state != "approved"):
                raise HTTPException(409, "Approve this proposal before exporting it once.")
            if prior and prior.state in {"exported", "withdrawn"}:
                raise HTTPException(409, "This proposal is closed.")
            plan = checked(session, account, saved)
            try:
                workbook = render_sp_workbook(content, plan["rows"], verify_target_examples=True)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            if validate:
                return {"valid": True, "rows": len(plan["rows"]), "amazon_confirmation": None}
            approval_id = status_update(session, account, identifier, prior, "exported")
            digest = sha256(workbook).hexdigest()
            session.execute(executions.insert().values(account_id=account, approval_id=approval_id,
                idempotency_key=f"campaign-export:{identifier}", state="exported", created_at=now(), completed_at=now(),
                provider_receipt=None))
            audited(session, account, "campaign_workbook_exported", {"proposal_id": identifier, "sha256": digest})
        return Response(workbook, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": "attachment; filename=sellerpilot-sponsored-products.xlsx",
                                 "X-Workbook-SHA256": digest})

    @router.get("/proposals/{identifier}/observations")
    def observations(identifier: int):
        if settings.mode is not Mode.MANUAL:
            raise HTTPException(403, "Imported state observations require Manual mode.")
        with Session(engine) as session:
            account = find_account(session, settings.mode)
            saved = session.execute(sa.select(recommendations.c.proposal, decisions.c.decided_at)
                .join(decisions, sa.and_(recommendations.c.id == decisions.c.recommendation_id,
                                        recommendations.c.account_id == decisions.c.account_id))
                .where(recommendations.c.account_id == account, recommendations.c.id == identifier,
                       recommendations.c.kind.like(PREFIX + "%"), decisions.c.state == "exported")).one_or_none()
            if not saved:
                raise HTTPException(404, "No exported proposal was found.")
            exported = saved.decided_at if saved.decided_at.tzinfo else saved.decided_at.replace(tzinfo=timezone.utc)
            bulk, campaign, jobs = db.bulk_operations, db.campaigns, db.import_jobs
            candidates = session.execute(sa.select(bulk, campaign.c.campaign_key).select_from(
                bulk.join(campaign, sa.and_(bulk.c.campaign_id == campaign.c.id, bulk.c.account_id == campaign.c.account_id))
                .join(jobs, sa.and_(jobs.c.account_id == bulk.c.account_id, jobs.c.id == bulk.c.job_id)))
                .where(bulk.c.account_id == account, bulk.c.operation.is_(None), bulk.c.currency == "INR",
                       bulk.c.day > exported.astimezone(IST).date(), jobs.c.status == "committed",
                       bulk.c.day <= today_ist(),
                       jobs.c.created_at > exported).order_by(bulk.c.day.desc(), bulk.c.id.desc())).all()
            evidence = []
            for index, operation in enumerate(saved.proposal["plan"]["rows"]):
                fields = {"state": "state", "daily budget": "daily_budget", "bid": "bid"}
                expected = {key: operation[key] for key in fields if key in operation}
                if operation["operation"] != "Update" or "campaign name" in operation or not expected:
                    continue
                matching = next((item for item in candidates if item.campaign_key == operation["campaign id"]
                    and normalized(item.entity) == normalized(operation["entity"])
                    and (operation["entity"] == "Campaign" or item.record_id == operation.get("keyword id", operation.get("product targeting id")))), None)
                if matching and all((matching.state if key == "state" else paise(getattr(matching, fields[key]))) == value
                                    for key, value in expected.items()):
                    evidence.append({"export_row": index + 2, "job_id": matching.job_id, "source_row": matching.row_no,
                                     "observed_on": matching.day})
            return {"observed": evidence, "total_rows": len(saved.proposal["plan"]["rows"]), "amazon_confirmation": None}

    return router
