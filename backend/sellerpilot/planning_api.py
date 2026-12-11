"""Local planning, immutable recommendations and explicit review controls."""
import hashlib
import json
from datetime import datetime, time, timezone
from typing import Annotated, Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from sellerpilot import schema as db
from sellerpilot.autopilot import State, audited, now, storage
from sellerpilot.config import IST, Mode
from sellerpilot.domain.budget import BudgetSettings, budget_plan
from sellerpilot.domain.negation import NegationSettings, normalized, term_candidates
from sellerpilot.import_repository import find_account, locked_account
from sellerpilot.planning_export import MAX_TEMPLATE, bulk_workbook, review_csv
from sellerpilot.planning_provider import PlanningProvider


Kind = Literal["budget", "negation"]
tables = db.optimization_recommendations
approvals = db.approval_requests


class Selection(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=100)


def policy_row(session, account, kind):
    table = db.automation_policies
    return session.execute(sa.select(table).where(table.c.account_id == account,
                                                  table.c.policy_key == f"planner:{kind}")).one_or_none()


def autopilot_state(session, account):
    row = storage(session, account)
    return State.model_validate(row.configuration) if row else State()


def digest(kind, proposal, policy, controls, today):
    contents = json.dumps([proposal, policy.configuration["revision"], controls.revision, today.isoformat()],
                          sort_keys=True, separators=(",", ":"), allow_nan=False)
    return f"{kind}:" + hashlib.sha256(contents.encode()).hexdigest()


def records(session, account, kind=None, limit=100):
    q = sa.select(tables.c.id, tables.c.kind, tables.c.proposal, approvals.c.state,
                  tables.c.created_at).select_from(tables.outerjoin(approvals, sa.and_(
                      tables.c.account_id == approvals.c.account_id, tables.c.id == approvals.c.recommendation_id)))
    q = q.where(tables.c.account_id == account)
    if kind:
        q = q.where(tables.c.kind.like(f"{kind}:%"))
    else:
        q = q.where(sa.or_(*(tables.c.kind.like(f"{name}:%") for name in ("budget", "negation", "autopilot"))))
    return [{"id": row.id, "module": row.kind.split(":", 1)[0], "proposal": row.proposal,
             "status": row.state or "pending", "created_at": row.created_at}
            for row in session.execute(q.order_by(tables.c.id.desc()).limit(limit))]


def ensure_open(controls):
    if controls.paused or controls.emergency_stop:
        raise HTTPException(409, "Resume AutoPilot and clear the emergency stop before continuing.")


def date_today():
    return datetime.now(IST).date()


def default_budget(data, today, mode):
    campaigns = {}
    for e in data.campaigns:
        if not e.budgets:
            continue
        day = max(e.budgets)
        current = e.budgets[day]
        if current > 0:
            campaigns[e.identifier] = {"current": current, "minimum": max(1, current // 2),
                                      "maximum": current * 2, "updated_on": day,
                                      "goal": "awareness" if e.ad_type == "SB" else "profit"}
    total = sum(item["current"] for item in campaigns.values())
    return {"campaigns": campaigns, "daily_limit": total if mode == Mode.DEMO and total else None,
            "monthly_target": total * 31 if mode == Mode.DEMO and total else None,
            "pacing_confirmed_on": today if mode == Mode.DEMO else None}


def proposals(kind, policy, controls, data, today, settings):
    if policy is None:
        raise HTTPException(409, "Save module settings before generating proposals.")
    config = policy.configuration["settings"]
    if kind == "budget":
        rules = BudgetSettings.model_validate(config)
        spending = data.spent if (settings.mode == Mode.DEMO or rules.pacing_confirmed_on == today) else None
        result = budget_plan(data.campaigns, rules, today, settings.attribution_days,
                             spending, data.remaining_days, controls.configuration.limit_paise,
                             controls.configuration.eligible_campaigns)
        return [result] if "allocations" in result and result.get("approval_required") else [], result
    rules = NegationSettings.model_validate(config)
    result = term_candidates(data.terms, rules, today, settings.attribution_days,
                             data.groups, data.existing_keywords, controls.configuration.eligible_campaigns)
    return [p for p in result if p["approval_required"]][:100], {"items": result[:100], "candidate_count": len(result)}


def identity(proposal):
    return (proposal["action"], proposal.get("destination_group", proposal["group"]),
            normalized(proposal["keyword"]), proposal["match_type"])


def exported_identities(session, account):
    rows = session.execute(sa.select(tables.c.id, tables.c.proposal).join(approvals, sa.and_(
        tables.c.account_id == approvals.c.account_id, tables.c.id == approvals.c.recommendation_id)).where(
            tables.c.account_id == account, tables.c.kind.like("negation:%"),
            approvals.c.state.in_(("exported", "withdrawn_after_export"))))
    return {identity(row.proposal): row.id for row in rows}


def create_planning_router(engine, settings, provider=None, *, actions=None):
    provider = provider or PlanningProvider(engine, settings)

    def available():
        if settings.mode not in {Mode.DEMO, Mode.MANUAL}:
            raise HTTPException(403, "Local planning requires Demo or Manual mode.")

    def write(request: Request, marker: Annotated[str | None, Header(alias="X-SellerPilot-Planning")] = None):
        if marker != "1" or request.headers.get("sec-fetch-site") == "cross-site":
            raise HTTPException(403, "Planning mutations require the local workspace header.")

    router = APIRouter(prefix="/api/v1/planning", dependencies=[Depends(available)], tags=["Advertising planning"])

    @router.get("/recommendations")
    def recommendation_centre():
        with Session(engine) as session:
            return records(session, find_account(session, settings.mode), limit=50)

    @router.get("/{kind}")
    def overview(kind: Kind):
        today = date_today()
        with Session(engine) as session:
            account = find_account(session, settings.mode)
            controls, policy = autopilot_state(session, account), policy_row(session, account, kind)
            data = provider.load(session, account, today, include_terms=kind == "negation")
            return {"mode": settings.mode, "today": today, "blocked": controls.paused or controls.emergency_stop,
                    "settings": policy.configuration["settings"] if policy else
                    (default_budget(data, today, settings.mode) if kind == "budget" else NegationSettings().model_dump()),
                    "campaigns": [{"id": e.identifier, "label": e.label, "ad_type": e.ad_type,
                                   "latest_budget_paise": e.budgets[max(e.budgets)] if e.budgets else None}
                                  for e in data.campaigns],
                    "groups": data.groups, "products": data.catalog, "terms": len(data.terms),
                    "history": records(session, account, kind)}

    def save(kind, body):
        today = date_today()
        with Session(engine) as session, session.begin():
            account = locked_account(session, settings.mode)
            policy = policy_row(session, account, kind)
            data = provider.load(session, account, today, include_terms=False)
            if kind == "budget":
                if (not set(body.campaigns) <= {e.identifier for e in data.campaigns}
                    or any(limits.updated_on > today for limits in body.campaigns.values())
                    or (body.pacing_confirmed_on and body.pacing_confirmed_on > today)):
                    raise HTTPException(422, "Budget configuration contains an invalid scope or date.")
            elif (not body.product_terms.keys() <= data.catalog.keys() or any(
                sku not in data.catalog or item.ad_group not in data.groups or data.groups[item.ad_group]["sku"] != sku
                or not item.manual_confirmed for sku, item in body.destinations.items())):
                raise HTTPException(422, "Choose a confirmed manual Sponsored Products ad group for the same SKU.")
            config = {"settings": body.model_dump(mode="json"), "revision": policy.configuration["revision"] + 1 if policy else 1}
            table = db.automation_policies
            if policy:
                session.execute(table.update().where(table.c.id == policy.id, table.c.account_id == account).values(configuration=config))
            else:
                session.execute(table.insert().values(account_id=account, policy_key=f"planner:{kind}",
                                                       status="ready", configuration=config))
            audited(session, account, f"{kind}_settings", {"revision": config["revision"]})
        return {"saved": True}

    @router.put("/budget/settings", dependencies=[Depends(write)])
    def budget_settings(body: BudgetSettings):
        return save("budget", body)

    @router.put("/negation/settings", dependencies=[Depends(write)])
    def negation_settings(body: NegationSettings):
        return save("negation", body)

    @router.post("/{kind}/run", dependencies=[Depends(write)])
    def run(kind: Kind):
        today = date_today()
        with Session(engine) as session, session.begin():
            account = locked_account(session, settings.mode)
            controls, policy = autopilot_state(session, account), policy_row(session, account, kind)
            ensure_open(controls)
            data = provider.load(session, account, today, include_terms=kind == "negation")
            actionable, preview = proposals(kind, policy, controls, data, today, settings)
            exported = exported_identities(session, account) if kind == "negation" else {}
            found = []
            for proposal in actionable:
                if kind == "negation" and identity(proposal) in exported:
                    continue
                key = digest(kind, proposal, policy, controls, today)
                identifier = session.scalar(sa.select(tables.c.id).where(tables.c.account_id == account, tables.c.kind == key))
                if identifier is None:
                    identifier = session.scalar(tables.insert().values(account_id=account, policy_id=policy.id,
                        campaign_id=proposal.get("campaign"), kind=key, proposal=proposal, created_at=now()).returning(tables.c.id))
                found.append(identifier)
            audited(session, account, f"{kind}_run", {"proposals": len(found)})
            return {"preview": preview, "ids": found, "history": records(session, account, kind)}

    def fetched(session, account, kind, ids):
        rowset = session.execute(sa.select(tables).where(tables.c.account_id == account, tables.c.id.in_(ids),
                                                        tables.c.kind.like(f"{kind}:%"))).all()
        if len(rowset) != len(ids):
            raise HTTPException(404, "Proposal not found in this account.")
        return rowset

    def decision(session, account, identifier):
        return session.execute(sa.select(approvals).where(approvals.c.account_id == account,
                               approvals.c.recommendation_id == identifier)).one_or_none()

    def set_decision(session, account, identifier, previous, state):
        values = {"state": state, "decided_at": now(), "decided_by": "local-operator"}
        if previous:
            session.execute(approvals.update().where(approvals.c.id == previous.id,
                                                     approvals.c.account_id == account).values(**values))
        else:
            session.execute(approvals.insert().values(account_id=account, recommendation_id=identifier,
                                                      requested_at=now(), **values))

    def verified_proposals(session, account, kind, today, rows):
        controls, policy = autopilot_state(session, account), policy_row(session, account, kind)
        ensure_open(controls)
        data = provider.load(session, account, today, include_terms=kind == "negation")
        fresh, _ = proposals(kind, policy, controls, data, today, settings)
        keys = {digest(kind, p, policy, controls, today) for p in fresh}
        if any(row.kind not in keys for row in rows):
            raise HTTPException(409, "Source evidence, date or settings changed. Generate fresh proposals.")
        if kind == "negation":
            exported = exported_identities(session, account)
            if any(exported.get(identity(row.proposal), row.id) != row.id for row in rows):
                raise HTTPException(409, "The same operation already has an active export.")

    def review_locked(session, account, kind, identifier, action):
        rows = fetched(session, account, kind, [identifier])
        previous = decision(session, account, identifier)
        if action == "approve":
            if previous and previous.state in {"withdrawn", "withdrawn_after_export"}:
                raise HTTPException(409, "This proposal was withdrawn.")
            if previous and previous.state in {"approved", "exported"}:
                return {"status": previous.state}
            today = date_today()
            if kind == "budget":
                midnight = datetime.combine(today, time.min, IST).astimezone(timezone.utc)
                active = session.scalar(sa.select(approvals.c.id).join(tables, sa.and_(
                    tables.c.account_id == approvals.c.account_id,
                    tables.c.id == approvals.c.recommendation_id)).where(
                    approvals.c.account_id == account, approvals.c.state == "approved",
                    approvals.c.decided_at >= midnight, tables.c.kind.like("budget:%")).limit(1))
                if active is not None:
                    raise HTTPException(409, "An allocation is already approved today. Withdraw it before replacing it.")
            verified_proposals(session, account, kind, today, rows)
            state = "approved"
        else:
            state = "withdrawn_after_export" if previous and previous.state in {"exported", "withdrawn_after_export"} else "withdrawn"
            if previous and previous.state == state:
                return {"status": state}
        set_decision(session, account, identifier, previous, state)
        audited(session, account, f"{kind}_{state}", {"proposal_id": identifier})
        return {"status": state}

    if actions is not None:
        actions['planning'] = review_locked

    @router.post("/{kind}/{identifier}/{action}", dependencies=[Depends(write)])
    def review(kind: Kind, identifier: int, action: Literal["approve", "withdraw"]):
        with Session(engine) as session, session.begin():
            account = locked_account(session, settings.mode)
            return review_locked(session, account, kind, identifier, action)

    def export(ids, template=None):
        ids = sorted(set(ids))
        with Session(engine) as session, session.begin():
            account = locked_account(session, settings.mode)
            rows = fetched(session, account, "negation", ids)
            previous = {row.id: decision(session, account, row.id) for row in rows}
            if any(value is None or value.state not in {"approved", "exported"} for value in previous.values()):
                raise HTTPException(409, "Every selected operation must be approved.")
            verified_proposals(session, account, "negation", date_today(), rows)
            items = [(row.id, row.proposal) for row in rows]
            if template is None:
                return Response(review_csv(items), media_type="text/csv",
                                headers={"Content-Disposition": "attachment; filename=sellerpilot-negation-review.csv"})
            if settings.mode != Mode.MANUAL:
                raise HTTPException(409, "Amazon upload files require Manual data. Demo offers a review CSV.")
            try:
                body = bulk_workbook(template, items)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            for identifier, old in previous.items():
                set_decision(session, account, identifier, old, "exported")
            audited(session, account, "negation_bulk_export", {"proposal_ids": ids})
        return Response(body, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": "attachment; filename=sellerpilot-sponsored-products.xlsx"})

    @router.post("/negation/review-file", dependencies=[Depends(write)])
    def export_review(body: Selection):
        return export(body.ids)

    @router.post("/negation/bulk-file", dependencies=[Depends(write)])
    def export_bulk(template: Annotated[UploadFile, File()], selection: Annotated[str, Form(max_length=4000)]):
        try:
            chosen = Selection.model_validate_json(selection)
        except ValueError as error:
            raise HTTPException(422, "Invalid proposal selection.") from error
        content = template.file.read(MAX_TEMPLATE + 1)
        if len(content) > MAX_TEMPLATE:
            raise HTTPException(413, "The template exceeds 4 MiB.")
        return export(chosen.ids, content)

    return router
