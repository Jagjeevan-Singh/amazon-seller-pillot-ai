"""Local scheduling and evidence API."""
from datetime import datetime, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Header, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from sellerpilot.autopilot import audited
from sellerpilot.config import Mode
from sellerpilot.daypart_service import DaypartService, PREFIX, aware, block_reason, campaign_rows, jobs, policies, policy_row
from sellerpilot.domain.dayparting import UTC, Policy, current_slot, decision, simulate, slot_starts
from sellerpilot.import_repository import find_account, locked_account
from sellerpilot.planning_api import autopilot_state


class SavePolicy(BaseModel):
    revision: int = Field(ge=0)
    approved: bool = False
    policy: Policy


def checked_campaign(session, account, campaign):
    row = next((r for r in campaign_rows(session, account) if r.id == campaign and r.ad_type == "SP"), None)
    if row is None:
        raise HTTPException(404, "Select an owned Sponsored Products campaign.")
    return row


def calendar(policy, recommended, today):
    zone = ZoneInfo(policy.timezone)
    return [{"date": day, "hours": [{"time": slot.astimezone(zone).isoformat(timespec="minutes"),
              "multiplier": multiplier, "reason": reason} for slot in slot_starts(day, zone)
              for multiplier, reason in [decision(policy, slot, recommended)]]}
            for i in range(7) for day in [today + timedelta(days=i)]]


def create_daypart_router(engine, settings, service=None):
    service = service or DaypartService(engine, settings)
    router = APIRouter(prefix="/api/v1/dayparting", tags=["Dayparting"])

    def available():
        if settings.mode not in {Mode.DEMO, Mode.MANUAL}:
            raise HTTPException(403, "Dayparting requires a local Demo or Manual workspace.")

    def write(request: Request, marker: Annotated[str | None, Header(alias="X-SellerPilot-Dayparting")] = None):
        available()
        if marker != "1" or request.headers.get("sec-fetch-site") == "cross-site":
            raise HTTPException(403, "Schedule changes require the local workspace header.")

    @router.get("", dependencies=[Depends(available)])
    def index():
        with Session(engine) as session:
            account = find_account(session, settings.mode)
            return {"mode": settings.mode, "background_enabled": settings.enable_dayparting_jobs,
                    "campaigns": [dict(r._mapping) for r in campaign_rows(session, account) if r.ad_type == "SP"],
                    "marketing_stream": "unconnected"}

    def preview(session, account, campaign, policy, now):
        hours, report, recommendations = service.evidence(session, account, campaign, policy, now)
        return {"evidence": report, "calendar": calendar(policy, recommendations, now.astimezone(ZoneInfo(policy.timezone)).date()),
                "recommendations": [{"weekday": day, "hour": hour, "multiplier": value} for (day, hour), value in recommendations.items()],
                "simulation": simulate(hours, policy, recommendations),
                "conflict": block_reason(autopilot_state(session, account), campaign)}

    @router.get("/{campaign}", dependencies=[Depends(available)])
    def detail(campaign: int):
        now = datetime.now(UTC)
        with Session(engine) as session:
            account = find_account(session, settings.mode)
            checked_campaign(session, account, campaign)
            saved = policy_row(session, account, campaign)
            configuration = saved.configuration if saved else {}
            policy = Policy.model_validate(configuration.get("policy", {}))
            history = [{**dict(r._mapping), "slot": aware(r.slot), "expires": aware(r.expires),
                        "recorded_at": aware(r.recorded_at)}
                       for r in session.execute(sa.select(jobs).where(jobs.c.account_id == account, jobs.c.campaign_id == campaign)
                                                .order_by(jobs.c.slot.desc(), jobs.c.id.desc()).limit(100))]
            for entry in history:
                if entry["status"] == "pending" and entry["expires"] <= now:
                    entry.update(status="expired", reason="The local review window ended.")
            return {"policy": policy, "revision": configuration.get("revision", 0), "history": history,
                    **preview(session, account, campaign, policy, now)}

    @router.post("/{campaign}/preview", dependencies=[Depends(write)])
    def preview_policy(campaign: int, policy: Policy):
        with Session(engine) as session:
            account = find_account(session, settings.mode)
            checked_campaign(session, account, campaign)
            return preview(session, account, campaign, policy, datetime.now(UTC))

    @router.put("/{campaign}", dependencies=[Depends(write)])
    def save(campaign: int, body: SavePolicy):
        now = datetime.now(UTC)
        with Session(engine) as session, session.begin():
            account = locked_account(session, settings.mode)
            checked_campaign(session, account, campaign)
            saved = policy_row(session, account, campaign)
            revision = saved.configuration["revision"] if saved else 0
            if revision != body.revision:
                raise HTTPException(409, "A newer schedule was saved. Reload before editing.")
            policy = body.policy
            if policy.enabled:
                if not body.approved:
                    raise HTTPException(422, "Approve the schedule before enabling it.")
                conflict = block_reason(autopilot_state(session, account), campaign)
                if conflict:
                    raise HTTPException(409, conflict)
            values = policy.model_dump(mode="json")
            if saved and saved.configuration["policy"] == values:
                return {"revision": revision}
            cursor = current_slot(now, ZoneInfo(policy.timezone)) if policy.enabled else None
            configuration = {"campaign": campaign, "revision": revision + 1, "policy": values,
                             "cursor": (cursor - timedelta(microseconds=1)).isoformat() if cursor else None}
            data = {"configuration": configuration, "status": "enabled" if policy.enabled else "disabled"}
            if saved:
                session.execute(policies.update().where(policies.c.account_id == account, policies.c.id == saved.id).values(**data))
                session.execute(jobs.update().where(jobs.c.account_id == account, jobs.c.campaign_id == campaign,
                                jobs.c.status == "pending").values(status="superseded", reason="Schedule was revised or disabled."))
            else:
                session.execute(policies.insert().values(account_id=account, policy_key=PREFIX + str(campaign), **data))
            audited(session, account, "daypart_policy_saved", {"campaign_id": campaign, "revision": revision + 1,
                                                              "enabled": policy.enabled})
        return {"revision": revision + 1}

    @router.post("/tick/now", dependencies=[Depends(write)])
    def tick():
        return {"recorded": service.tick()}

    return router
