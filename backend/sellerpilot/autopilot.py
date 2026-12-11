"""Application and persistence boundary for local AutoPilot planning."""

import hashlib
import json
from datetime import date, datetime, timezone
from typing import Annotated

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session

from sellerpilot import schema as db
from sellerpilot.autopilot_provider import LocalOptimizationProvider, OptimizationProvider
from sellerpilot.config import IST, Mode
from sellerpilot.domain.autopilot import Automation, Rule, recommend, replay
from sellerpilot.domain.profit import ProfitSignal
from sellerpilot.domain.safety import BidPolicy, BidProposal, bid_violations
from sellerpilot.import_repository import find_account, locked_account


class Point(BaseModel):
    model_config = {"extra": "forbid"}
    day: date
    bid: int = Field(ge=1, le=10_000_000)


class Observation(BaseModel):
    model_config = {"extra": "forbid"}
    bids: list[Point] = Field(min_length=1, max_length=60)
    multiplier_bps: int = Field(ge=10_000, le=250_000)
    sku_id: int | None = Field(default=None, gt=0)
    brand: bool = False
    excess_stock: bool = False

    @model_validator(mode="after")
    def check_dates(self):
        if len({b.day for b in self.bids}) != len(self.bids) or any(
            b.day > datetime.now(IST).date() for b in self.bids
        ):
            raise ValueError("Use distinct dates through the current IST date")
        return self


class Config(BaseModel):
    model_config = {"extra": "forbid"}
    mode: Automation = Automation.RECOMMEND
    account: Rule = Field(default_factory=Rule)
    limit_paise: int | None = Field(default=None, ge=1, le=100_000_000_000)
    spending_verified_on: date | None = None
    eligible_campaigns: set[int] = Field(default_factory=set, max_length=1000)
    overrides: dict[str, Rule] = Field(default_factory=dict, max_length=1000)

    @model_validator(mode="after")
    def validate_bounds(self):
        if any(rule.min_bid > rule.max_bid for rule in [self.account, *self.overrides.values()]):
            raise ValueError("A minimum bid must be at or below the maximum bid")
        if self.spending_verified_on and self.spending_verified_on > datetime.now(IST).date():
            raise ValueError("Spend confirmation cannot be future-dated")
        return self


class State(BaseModel):
    configuration: Config = Field(default_factory=Config)
    observations: dict[str, Observation] = Field(default_factory=dict)
    simulations: dict[str, Point] = Field(default_factory=dict)
    revision: int = 0
    paused: bool = False
    emergency_stop: bool = False
    reservation_day: date | None = None
    reserved_paise: int = 0


def now():
    return datetime.now(timezone.utc)


def audited(session, account, event, detail):
    from sellerpilot.security_identity import AUDIT_ACTOR

    session.execute(db.audit_history.insert().values(account_id=account, event=event, actor=AUDIT_ACTOR.get(),
                    created_at=now(), detail=detail))


def storage(session, account):
    table = db.automation_policies.c
    return session.execute(sa.select(table.id, table.configuration).where(
        table.account_id == account, table.policy_key == "autopilot"
    )).one_or_none()


def persist(session, account, stored, state):
    payload = state.model_dump(mode="json")
    values = {"configuration": payload, "status": "stopped" if state.emergency_stop else "paused" if state.paused else "ready"}
    table = db.automation_policies
    if stored is not None:
        session.execute(table.update().where(table.c.id == stored.id, table.c.account_id == account).values(**values))
        return stored.id
    return session.scalar(table.insert().values(account_id=account, policy_key="autopilot", **values).returning(table.c.id))


def scoped_rule(config, evidence):
    account = config.account
    rules = [account]
    for name in (f"campaign:{evidence.campaign}", f"product:{evidence.sku}", f"target:{evidence.key}"):
        if name in config.overrides:
            rules.append(config.overrides[name])
    return rules[-1].model_copy(update={
        "min_bid": max(r.min_bid for r in rules), "max_bid": min(r.max_bid for r in rules),
        "increase_pct": min(r.increase_pct for r in rules), "decrease_pct": min(r.decrease_pct for r in rules),
        "cooldown_days": max(r.cooldown_days for r in rules),
        "exploration_daily_paise": min(r.exploration_daily_paise for r in rules),
    })


def reason_blocked(state, eligible):
    if state.emergency_stop:
        return "Emergency stop engaged."
    if state.paused:
        return "AutoPilot is paused."
    if not eligible:
        return "Campaign is excluded until you enable it."
    return None


def fingerprint(proposal, state, today):
    data = json.dumps([proposal, state.revision, today.isoformat()], sort_keys=True, separators=(",", ":"))
    return "autopilot:" + hashlib.sha256(data.encode()).hexdigest()


def ordered_plans(state, evidence, today, delay, spent):
    remaining = spent + state.reserved_paise if spent is not None and state.reservation_day == today else spent
    for item in sorted(evidence, key=lambda e: e.key):
        proposal = recommend(item, scoped_rule(state.configuration, item), today, delay,
                             remaining, state.configuration.limit_paise,
                             reason_blocked(state, item.campaign in state.configuration.eligible_campaigns))
        if remaining is not None:
            remaining += proposal["safety"].get("daily_reserve_paise", 0)
        yield proposal


def save_plan(session, account, policy_id, state, plan, today):
    table = db.optimization_recommendations
    digest = fingerprint(plan, state, today)
    identifier = session.scalar(sa.select(table.c.id).where(table.c.account_id == account, table.c.kind == digest))
    if identifier is None:
        identifier = session.scalar(table.insert().values(account_id=account, policy_id=policy_id,
                                     campaign_id=plan["campaign"], kind=digest, created_at=now(),
                                     proposal=plan).returning(table.c.id))
    return identifier


def previous_decision(session, account, plan_id):
    table = db.approval_requests.c
    return session.scalar(sa.select(table.state).where(table.account_id == account, table.recommendation_id == plan_id))


def apply_decision(session, account, mode, state, proposal, identifier, today, automatic=False):
    """Independent local simulation guard. No adapter accepts production writes."""
    if state.paused or state.emergency_stop or proposal["campaign"] not in state.configuration.eligible_campaigns:
        raise HTTPException(409, "AutoPilot or the campaign is blocked")
    if automatic and (mode != Mode.DEMO or proposal["action"] != "decrease" or proposal["confidence"] != "high"):
        raise HTTPException(409, "Restricted simulation requires a high-confidence Demo reduction")
    decision = "simulated" if mode == Mode.DEMO and proposal["action"] in {"increase", "decrease"} else "approved_for_review"
    timestamp = now()
    if decision == "simulated":
        limits = proposal["safety"]
        policy = BidPolicy(limits["minimum_bid_paise"], limits["maximum_bid_paise"],
                           limits["maximum_increase_pct"] if proposal["action"] == "increase" else limits["maximum_reduction_pct"])
        signal = ProfitSignal(eligible=True, maximum_cpc_paise=limits["profitable_base_cap_paise"], mode=Mode.DEMO, reason="Re-evaluated locally")
        violations = bid_violations(BidProposal(proposal["current_paise"], proposal["proposed_paise"], True), policy, mode, signal)
        if violations:
            raise HTTPException(409, ", ".join(violations))
        state.simulations[proposal["target"]] = Point(day=today, bid=proposal["proposed_paise"])
    reserve = proposal["safety"].get("daily_reserve_paise", 0)
    if reserve:
        if state.reservation_day != today:
            state.reservation_day, state.reserved_paise = today, 0
        state.reserved_paise += reserve
    approval = session.scalar(db.approval_requests.insert().values(
        account_id=account, recommendation_id=identifier, state=decision,
        requested_at=timestamp, decided_at=timestamp, decided_by="demo-policy" if automatic else "local-operator"
    ).returning(db.approval_requests.c.id))
    if decision == "simulated":
        session.execute(db.execution_records.insert().values(account_id=account, approval_id=approval,
                        idempotency_key=f"autopilot:{identifier}", state="simulated",
                        created_at=timestamp, completed_at=timestamp))
    audited(session, account, "autopilot_decision", {"proposal_id": identifier, "state": decision, "automatic": automatic})
    return decision


def create_autopilot_router(engine, settings, provider: OptimizationProvider | None = None, *, actions=None):
    provider = provider if provider is not None else LocalOptimizationProvider(engine, settings)

    def available():
        if settings.mode not in {Mode.DEMO, Mode.MANUAL}:
            raise HTTPException(403, "AutoPilot is available only for Demo and Manual data")

    def write(request: Request, marker: Annotated[str | None, Header(alias="X-SellerPilot-Autopilot")] = None):
        if marker != "1" or request.headers.get("sec-fetch-site") == "cross-site":
            raise HTTPException(403, "AutoPilot writes require the local workspace header")

    router = APIRouter(prefix="/api/v1/autopilot", dependencies=[Depends(available)], tags=["AutoPilot"])

    def read_state(stored):
        if stored:
            return State.model_validate(stored.configuration)
        state = State()
        if settings.mode == Mode.DEMO:
            state.configuration.limit_paise = 2_000_000
        return state

    def load(state, today):
        return provider.load(today, state.observations, state.simulations, state.configuration.spending_verified_on == today)

    @router.get("")
    def settings_view():
        today = datetime.now(IST).date()
        with Session(engine) as session:
            account = find_account(session, settings.mode)
            state = read_state(storage(session, account))
            table = db.optimization_recommendations.c
            records = session.execute(sa.select(table.id, table.proposal).where(
                table.account_id == account, table.kind.like("autopilot:%")
            ).order_by(table.id.desc()).limit(30)).all()
            history = [{**r.proposal, "id": r.id, "decision": previous_decision(session, account, r.id)} for r in records]
        evidence, campaigns, products, spent = load(state, today)
        return {"state": state, "campaigns": campaigns, "products": products, "mode": settings.mode,
                "today": today, "spent_paise": spent, "history": history,
                "targets": [{"id": e.key, "label": e.label, "campaign": e.campaign, "sku": e.sku} for e in evidence]}

    @router.put("/settings", dependencies=[Depends(write)])
    def configure(body: Config):
        if body.mode == Automation.RESTRICTED and settings.mode != Mode.DEMO:
            raise HTTPException(422, "Restricted execution is available only for local Demo simulation")
        with Session(engine) as session, session.begin():
            account = locked_account(session, settings.mode)
            stored = storage(session, account)
            state = read_state(stored)
            evidence, campaigns, products, _ = load(state, datetime.now(IST).date())
            campaign_ids = {r["id"] for r in campaigns}
            scopes = ({f"campaign:{r}" for r in campaign_ids} | {f'product:{r["id"]}' for r in products}
                      | {f"target:{item.key}" for item in evidence})
            if not body.eligible_campaigns <= campaign_ids or not body.overrides.keys() <= scopes:
                raise HTTPException(422, "A selected campaign, product or target is outside this account")
            state.configuration = body
            state.revision += 1
            persist(session, account, stored, state)
            audited(session, account, "autopilot_settings", {"revision": state.revision, "mode": body.mode.value})
        return state

    @router.put("/observation/{target}", dependencies=[Depends(write)])
    def observation(target: str, body: Observation):
        with Session(engine) as session, session.begin():
            account = locked_account(session, settings.mode)
            stored = storage(session, account)
            state = read_state(stored)
            evidence, _, products, _ = load(state, datetime.now(IST).date())
            if target not in {item.key for item in evidence} or (body.sku_id is not None and body.sku_id not in {r["id"] for r in products}):
                raise HTTPException(404, "Target or SKU is outside this account")
            state.observations[target] = body
            # A verified new observation replaces a synthetic bid overlay.
            if settings.mode == Mode.DEMO:
                state.simulations.pop(target, None)
            state.revision += 1
            persist(session, account, stored, state)
            audited(session, account, "autopilot_observation", {"target": target})
        return state

    @router.post("/control/{action}", dependencies=[Depends(write)])
    def control(action: str):
        with Session(engine) as session, session.begin():
            account = locked_account(session, settings.mode)
            stored = storage(session, account)
            state = read_state(stored)
            if action == "pause":
                state.paused = True
            elif action == "resume":
                if state.emergency_stop:
                    raise HTTPException(409, "Reset the emergency stop before resuming")
                state.paused = False
            elif action == "stop":
                state.emergency_stop = state.paused = True
            elif action == "reset":
                state.emergency_stop = False
                state.paused = True
            else:
                raise HTTPException(404, "Unsupported AutoPilot control")
            state.revision += 1
            persist(session, account, stored, state)
            audited(session, account, f"autopilot_{action}", {})
            if action in {"stop", "pause", "reset"}:
                table = db.daypart_jobs
                session.execute(table.update().where(table.c.account_id == account, table.c.status == "pending")
                    .values(status="blocked", reason="Global AutoPilot pause or emergency stop."))
        return state

    @router.post("/run", dependencies=[Depends(write)])
    def run():
        today = datetime.now(IST).date()
        with Session(engine) as session, session.begin():
            account = locked_account(session, settings.mode)
            stored = storage(session, account)
            state = read_state(stored)
            mode = state.configuration.mode
            if mode == Automation.OFF:
                raise HTTPException(409, "AutoPilot is off")
            if state.paused or state.emergency_stop:
                raise HTTPException(409, "AutoPilot is paused or stopped")
            evidence, _, _, spent = load(state, today)
            plans = list(ordered_plans(state, evidence, today, settings.attribution_days, spent))
            policy = persist(session, account, stored, state)
            for plan in plans:
                if mode == Automation.ANALYSIS:
                    plan.update(action="analysis", proposed_paise=None, effect=None, approval_required=False)
                elif plan["action"] not in {"hold", "analysis"}:
                    automatic = mode == Automation.RESTRICTED and plan["action"] == "decrease" and plan["confidence"] == "high"
                    if automatic:
                        plan["approval_required"] = False
                    identifier = save_plan(session, account, policy, state, plan, today)
                    decision = previous_decision(session, account, identifier)
                    if automatic and decision is None:
                        decision = apply_decision(session, account, settings.mode, state, plan, identifier, today, automatic=True)
                        state.revision += 1
                    plan.update(id=identifier, decision=decision)
            if mode == Automation.RESTRICTED:
                persist(session, account, storage(session, account), state)
            audited(session, account, "autopilot_run", {"mode": mode.value, "targets": len(plans)})
        return {"plans": plans}

    def approve_locked(session, account, identifier):
        today = datetime.now(IST).date()
        stored = storage(session, account)
        state = read_state(stored)
        table = db.optimization_recommendations.c
        saved = session.execute(sa.select(table.kind, table.proposal).where(
            table.account_id == account, table.id == identifier, table.kind.like("autopilot:%")
        )).one_or_none()
        if not saved:
            raise HTTPException(404, "Proposal not found")
        decision = previous_decision(session, account, identifier)
        if decision:
            return {"decision": decision}
        if state.configuration.mode not in {Automation.APPROVAL, Automation.RESTRICTED}:
            raise HTTPException(409, "Select Approval required mode")
        evidence, _, _, spent = load(state, today)
        fresh = next((plan for plan in ordered_plans(state, evidence, today, settings.attribution_days, spent)
                      if plan["target"] == saved.proposal["target"]), None)
        if not fresh or fingerprint(fresh, state, today) != saved.kind:
            raise HTTPException(409, "Inputs or controls changed. Generate a fresh proposal.")
        decision = apply_decision(session, account, settings.mode, state, fresh, identifier, today)
        # Manual approvals also invalidate other pending plans so headroom is never double-approved.
        state.revision += 1
        persist(session, account, stored, state)
        return {"decision": decision}

    if actions is not None:
        actions['autopilot'] = approve_locked

    @router.post("/approve/{identifier}", dependencies=[Depends(write)])
    def approve(identifier: int):
        with Session(engine) as session, session.begin():
            account = locked_account(session, settings.mode)
            return approve_locked(session, account, identifier)

    @router.get("/backtest")
    def backtest():
        today = datetime.now(IST).date()
        with Session(engine) as session:
            state = read_state(storage(session, find_account(session, settings.mode)))
        evidence, _, _, _ = load(state, today)
        return {"results": [replay(item, scoped_rule(state.configuration, item), today, settings.attribution_days)
                            for item in evidence if item.campaign in state.configuration.eligible_campaigns]}

    return router
