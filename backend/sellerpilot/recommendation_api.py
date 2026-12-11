"""Account-scoped decision queue with a fenced local execution plan."""
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field
import sqlalchemy as sa
from sqlalchemy.orm import Session

from sellerpilot import schema as db
from sellerpilot.autopilot import Point, audited, persist, storage
from sellerpilot.campaign_provider import LocalCampaignProvider
from sellerpilot.config import IST, Mode
from sellerpilot.domain.recommendations import CATEGORIES, CLOSED, conflict, digest, make_plan, sort_key
from sellerpilot.import_repository import find_account, locked_account
from sellerpilot.planning_api import autopilot_state, ensure_open
from sellerpilot.recommendation_sources import advisories, native, utc

REVIEWS = db.recommendation_reviews
EVENTS = db.audit_history
ACTOR = "local-operator"


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Reference(Input):
    key: str = Field(min_length=1, max_length=180)
    revision: int = Field(ge=0)
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")


class Review(Input):
    items: list[Reference] = Field(min_length=1, max_length=40)
    action: Literal["approve", "reject", "snooze", "edit", "reopen"]
    note: str | None = Field(default=None, max_length=1500)
    hours: int = Field(default=24, ge=1, le=168)


class Plan(Input):
    keys: list[str] = Field(min_length=1, max_length=40)
    token: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


def decision_state(row):
    if row is None:
        return None
    return {"state": row["state"], "revision": row["revision"], "fingerprint": row["fingerprint"],
            "note": row["note"], "snoozed_until": utc(row["snoozed_until"]).isoformat() if row["snoozed_until"] else None}


def event(session, account, name, now, *, key=None, before=None, after=None, result=None, **extra):
    audited(session, account, "recommendation_" + name,
            {"actor": ACTOR, "timestamp": now.isoformat(), "key": key, "before": before,
             "after": after, "result": result, **extra})


def current_reviews(session, account):
    return {r["item_key"]: r for r in session.execute(sa.select(REVIEWS).where(REVIEWS.c.account_id == account)).mappings()}


def display(item, saved, now, archived=False):
    item = {**item}
    state = item["source_state"]
    same = saved is not None and saved["fingerprint"] == item["fingerprint"]
    local = saved["state"] if same else None
    if local == "snoozed" and saved["snoozed_until"] and utc(saved["snoozed_until"]) <= now:
        local = None
    status = "reverted" if local == "reverted" else state if state and state != "proposed" else local or "proposed"
    item.update(status=status, applied=bool(state and state != "proposed") or local in CLOSED or archived,
                stale=archived or bool(saved and not same), revision=saved["revision"] if saved else 0,
                note=saved["note"] if saved else "",
                snoozed_until=utc(saved["snoozed_until"]).isoformat() if local == "snoozed" else None)
    return item


def store(session, account, item, previous, state, note, wake, now):
    values = {"fingerprint": item["fingerprint"], "revision": (previous["revision"] if previous else 0) + 1, "state": state,
              "note": note, "snoozed_until": wake, "updated_at": now, "snapshot": item}
    if previous:
        session.execute(REVIEWS.update().where(REVIEWS.c.account_id == account, REVIEWS.c.id == previous["id"]).values(**values))
    else:
        session.execute(REVIEWS.insert().values(account_id=account, item_key=item["key"], **values))
    return decision_state({**values})


def create_recommendation_router(engine, settings, actions, clock=None):
    router = APIRouter(prefix="/api/v1/recommendation-centre", tags=["Recommendation Centre"])
    campaign_provider = LocalCampaignProvider(engine, settings)

    def moment():
        return utc(clock() if clock else datetime.now(timezone.utc))

    def allowed():
        if settings.mode not in {Mode.DEMO, Mode.MANUAL}:
            raise HTTPException(409, "Use Demo or Manual mode. Authorized live execution is unavailable.")

    def write(x_sellerpilot_recommendations: Annotated[str | None, Header()] = None,
              sec_fetch_site: Annotated[str | None, Header()] = None):
        allowed()
        if x_sellerpilot_recommendations != "1" or sec_fetch_site == "cross-site":
            raise HTTPException(403, "Use the local Recommendation Centre.")

    def queue(session, account, now):
        saved = current_reviews(session, account)
        active = {p["key"]: p for p in [*native(session, account), *advisories(
            session, engine, settings, account, now.astimezone(IST).date())]}
        rows = {}
        for key, item in active.items():
            rows[key] = display(item, saved.get(key), now)
        for key, record in saved.items():
            if key not in rows:
                rows[key] = display(record["snapshot"], record, now, archived=True)
        return rows, saved

    def plan_for(items, keys, controls):
        return make_plan(list(items.values()), keys, controls.emergency_stop or controls.paused, controls.revision)

    @router.get("", dependencies=[Depends(allowed)])
    def index():
        now = moment()
        c = EVENTS.c
        with Session(engine) as session:
            account = find_account(session, settings.mode)
            items, _ = queue(session, account, now)
            state = autopilot_state(session, account)
            history = session.execute(sa.select(c.id, c.event, c.created_at, c.detail).where(
                c.account_id == account, c.event.startswith("recommendation_")).order_by(c.id.desc()).limit(100)).mappings()
            candidates = sorted((item for item in items.values() if item["status"] in {"proposed", "approved"} and not item["applied"]),
                                key=sort_key)
            conflicts = []
            for index, left in enumerate(candidates):
                for right in candidates[index + 1:]:
                    reason = conflict(left, right)
                    if reason and not reason.startswith("Native changes run one"):
                        conflicts.append({"first": left["key"], "second": right["key"], "reason": reason})
                    if len(conflicts) >= 50:
                        break
                if len(conflicts) >= 50:
                    break
            return {"mode": settings.mode, "stop": state.emergency_stop, "paused": state.paused,
                    "categories": CATEGORIES, "items": sorted(items.values(), key=sort_key),
                    "history": list(history), "conflicts": conflicts}

    @router.post("/review", dependencies=[Depends(write)])
    def review(payload: Review):
        now = moment()
        if len({ref.key for ref in payload.items}) != len(payload.items):
            raise HTTPException(422, "Select each recommendation once.")
        with Session(engine) as session, session.begin():
            account = locked_account(session, settings.mode)
            if payload.action == "approve":
                ensure_open(autopilot_state(session, account))
            items, saved = queue(session, account, now)
            results = []
            for ref in payload.items:
                item = items.get(ref.key)
                previous = saved.get(ref.key)
                if item is None:
                    raise HTTPException(404, "Recommendation is unavailable in this account.")
                new = {"approve": "approved", "reject": "rejected", "snooze": "snoozed", "reopen": "proposed"}.get(payload.action)
                if (new and previous and previous["fingerprint"] == ref.fingerprint == item["fingerprint"]
                        and previous["state"] == item["status"] == new and payload.action in {"approve", "reject"}):
                    results.append(decision_state(previous))
                    continue
                if item["fingerprint"] != ref.fingerprint or item["revision"] != ref.revision:
                    raise HTTPException(409, "Evidence or review changed. Refresh before deciding.")
                if item["applied"]:
                    raise HTTPException(409, "This recommendation is archived or already has a source outcome.")
                if payload.action == "approve" and (item["status"] not in {"proposed", "approved", "failed"} or item["blockers"]):
                    raise HTTPException(409, "Reopen the item or resolve its source blockers before approval.")
                note = payload.note if payload.note is not None else item["note"]
                if payload.action == "edit":
                    # A review annotation invalidates approval and never changes a financial source proposal.
                    new = "proposed" if item["status"] == "approved" else item["status"]
                wake = now + timedelta(hours=payload.hours) if new == "snoozed" and payload.action == "snooze" else (
                    previous["snoozed_until"] if previous and new == "snoozed" else None)
                result = store(session, account, item, previous, new, note, wake, now)
                event(session, account, payload.action, now, key=ref.key, before=decision_state(previous), after=result, result=new)
                results.append(result)
        return {"results": results}

    @router.post("/plan", dependencies=[Depends(write)])
    def preview(payload: Plan):
        with Session(engine) as session:
            account = find_account(session, settings.mode)
            items, _ = queue(session, account, moment())
            return plan_for(items, payload.keys, autopilot_state(session, account))

    def native_preconditions(session, account, item, controls, now):
        ensure_open(controls)
        today = now.astimezone(IST).date()
        if item["source_date"] != today.isoformat():
            raise HTTPException(409, "The source proposal is no longer from the current IST business date.")
        if item["blockers"]:
            raise HTTPException(409, "The source proposal has unresolved blockers.")
        if item["dispatch"] == "autopilot":
            data = campaign_provider.load(session, account, today - timedelta(days=6), today, today)
            campaigns = {row["id"]: row for row in data["campaigns"]}
            if not item["campaigns"] or any(campaigns.get(key, {}).get("status") != "enabled" for key in item["campaigns"]):
                raise HTTPException(409, "A current enabled campaign state is required for a bid decision.")
            if not controls.configuration.limit_paise:
                raise HTTPException(409, "An account spending limit is required.")
            if item["data"].get("inventory_risk") in {"out_of_stock", "recovering"}:
                raise HTTPException(409, "The SKU is unavailable or recovering from a stock interruption.")

    @router.post("/execute", dependencies=[Depends(write)])
    def execute(payload: Plan):
        if not payload.token:
            raise HTTPException(422, "Preview the plan before applying it.")
        now = moment()
        with Session(engine) as session, session.begin():
            account = locked_account(session, settings.mode)
            c = EVENTS.c
            receipt = session.scalar(sa.select(c.detail).where(c.account_id == account,
                c.event == "recommendation_plan_executed", c.detail["token"].as_string() == payload.token).limit(1))
            if receipt:
                return receipt["result"]
            controls = autopilot_state(session, account)
            ensure_open(controls)
            items, saved = queue(session, account, now)
            ready = plan_for(items, payload.keys, controls)
            if ready["token"] != payload.token or not ready["steps"]:
                raise HTTPException(409, "The execution plan changed or has no eligible steps. Preview it again.")
            results = []
            for step in ready["steps"]:
                item = items[step["key"]]
                before = decision_state(saved[item["key"]])
                result, reason, rollback_data = "reviewed", None, None
                try:
                    with session.begin_nested():
                        kind, identifier = item["dispatch"], item["source_id"]
                        if kind != "review":
                            native_preconditions(session, account, item, controls, now)
                        if kind == "autopilot":
                            p = session.scalar(sa.select(db.optimization_recommendations.c.proposal).where(
                                db.optimization_recommendations.c.id == identifier, db.optimization_recommendations.c.account_id == account))
                            target = p["target"]
                            old = controls.simulations.get(target)
                            observation = controls.observations.get(target)
                            rollback_data = {"target": target, "previous": old.model_dump(mode="json") if old else None,
                                             "observation": digest(observation.model_dump(mode="json") if observation else None)}
                            result = actions["autopilot"](session, account, identifier)["decision"]
                        elif kind in {"budget", "negation"}:
                            result = actions["planning"](session, account, kind, identifier, "approve")["status"]
                        elif kind == "campaign":
                            applied = actions["campaign"](session, account, identifier, "approve")
                            if settings.mode is Mode.DEMO:
                                applied = actions["campaign"](session, account, identifier, "simulate")
                            result = applied["status"]
                except HTTPException as exc:
                    result, reason = "failed", str(exc.detail)
                    rollback_data = None
                local = "approved" if result == "approved_for_review" else result
                after = store(session, account, item, saved[item["key"]], local, item["note"], None, now)
                event(session, account, "execution", now, key=item["key"], before={"review": before, "value": item["current"]},
                      after={"review": after, "value": item["proposed"] if result == "simulated" else item["current"]},
                      result={"state": result, "reason": reason}, compensation=rollback_data if result == "simulated" else None)
                results.append({"key": item["key"], "result": result, "reason": reason})
            response = {"results": results, "excluded": ready["excluded"]}
            event(session, account, "plan_executed", now, result=response, token=payload.token)
            return response

    @router.post("/revert", dependencies=[Depends(write)])
    def revert(ref: Reference):
        if settings.mode is not Mode.DEMO:
            raise HTTPException(409, "Compensation is available only for centre-managed Demo bid simulations.")
        now = moment()
        with Session(engine) as session, session.begin():
            account = locked_account(session, settings.mode)
            controls = autopilot_state(session, account)
            ensure_open(controls)
            items, saved = queue(session, account, now)
            item, previous = items.get(ref.key), saved.get(ref.key)
            if not item or not previous or item["dispatch"] != "autopilot":
                raise HTTPException(409, "The original centre-managed simulation is unavailable.")
            if item["status"] == "reverted":
                return {"status": "reverted"}
            if item["status"] != "simulated" or item["revision"] != ref.revision or item["fingerprint"] != ref.fingerprint:
                raise HTTPException(409, "The local outcome changed. Refresh before requesting compensation.")
            c = EVENTS.c
            logged = session.scalar(sa.select(c.detail).where(c.account_id == account, c.event == "recommendation_execution",
                c.detail["key"].as_string() == ref.key).order_by(c.id.desc()).limit(1))
            restore = logged.get("compensation") if logged else None
            if not restore:
                raise HTTPException(409, "This simulation has no reversible snapshot.")
            target = restore["target"]
            review, ex, proposal = db.approval_requests.c, db.execution_records.c, db.optimization_recommendations.c
            latest = session.execute(sa.select(ex.approval_id, proposal.id).select_from(
                db.execution_records.join(db.approval_requests, sa.and_(ex.approval_id == review.id, ex.account_id == review.account_id))
                .join(db.optimization_recommendations, sa.and_(review.recommendation_id == proposal.id, review.account_id == proposal.account_id))
            ).where(ex.account_id == account, proposal.kind.startswith("autopilot:"),
                    proposal.proposal["target"].as_string() == target).order_by(ex.id.desc()).limit(1)).one_or_none()
            observed = controls.observations.get(target)
            current = controls.simulations.get(target)
            if (latest is None or latest.id != item["source_id"] or current is None or current.bid != item["proposed"]["bid_paise"]
                    or digest(observed.model_dump(mode="json") if observed else None) != restore["observation"]):
                raise HTTPException(409, "A newer bid or observation prevents safe compensation.")
            if restore["previous"]:
                controls.simulations[target] = Point.model_validate(restore["previous"])
            else:
                controls.simulations.pop(target)
            controls.revision += 1
            persist(session, account, storage(session, account), controls)
            session.execute(db.execution_records.insert().values(account_id=account, approval_id=latest.approval_id,
                state="reverted", idempotency_key=f"centre-compensation:{item['source_id']}", created_at=now, completed_at=now))
            after = store(session, account, item, previous, "reverted", item["note"], None, now)
            event(session, account, "compensation", now, key=ref.key, before={"bid_paise": current.bid},
                  after={"bid_paise": item["current"]["bid_paise"], "review": after}, result="reverted")
        return {"status": "reverted"}

    return router
