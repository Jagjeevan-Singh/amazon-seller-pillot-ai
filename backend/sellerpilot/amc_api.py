"""Local AMC workspace with explicit capabilities and no network dispatch."""
from datetime import datetime
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from sellerpilot import amc_repository as repo
from sellerpilot.autopilot import audited
from sellerpilot.config import IST
from sellerpilot.domain.amc import DATA_VIEWS, REPORTS, SEGMENTS, QueryRejected, audience_preview, demo_query, period, registry
from sellerpilot.import_repository import find_account, locked_account
from sellerpilot.planning_api import autopilot_state, ensure_open

Report = Literal["funnel", "overlap", "journey", "repeat", "time"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Connection(Input):
    label: str = Field(min_length=1, max_length=80)
    instance_reference: str = Field(default="", max_length=80, pattern=r"^[a-zA-Z0-9_-]*$")
    revision: int = Field(ge=0)


class Query(Input):
    sql: str = Field(min_length=1, max_length=6000)


class Run(Query):
    request_id: UUID


class Template(Query):
    name: str = Field(min_length=1, max_length=80)


class Audience(Input):
    request_id: UUID
    name: str = Field(min_length=1, max_length=80)
    segment: Literal["viewed_no_purchase", "repeat_buyers", "cross_product"]
    window: Literal[7, 14, 28]


class Transition(Input):
    revision: int = Field(ge=1)
    approved: Literal[True]


def create_amc_router(engine, settings):
    router = APIRouter(prefix="/api/v1/amc", tags=["Amazon Marketing Cloud"])

    def capabilities():
        # Metadata entered in the UI must never be translated into a verified grant.
        return registry(settings.mode, enabled=settings.enable_amc)

    def require(feature):
        entry = capabilities()[feature]
        if entry["state"] != "demo":
            raise HTTPException(409, entry["reason"])

    def write(x_sellerpilot_amc: Annotated[str | None, Header()] = None,
              sec_fetch_site: Annotated[str | None, Header()] = None):
        if x_sellerpilot_amc != "1" or sec_fetch_site == "cross-site":
            raise HTTPException(403, "Use the local AMC workspace.")
        if not settings.enable_amc:
            raise HTTPException(409, "Amazon Marketing Cloud is disabled in local settings.")

    def today():
        return datetime.now(IST).date()

    @router.get("")
    def status():
        states = capabilities()
        demo = states["query"]["state"] == "demo"
        with Session(engine) as session:
            account = find_account(session, settings.mode)
            metadata = repo.get(session, account, "connection", "local")
            controls = autopilot_state(session, account)
            return {
                "mode": settings.mode, "enabled": settings.enable_amc,
                "connection": {"state": "demo" if demo else "disconnected",
                               "record": repo.public(metadata) if metadata and metadata["state"] == "recorded" else None,
                               "revision": metadata["revision"] if metadata else 0,
                               "last_verified": None},
                "capabilities": states,
                "automation_stopped": controls.emergency_stop or controls.paused,
                "reports": [{"key": key, "title": spec[0], "description": spec[1], "sql": spec[2] if demo else None}
                            for key, spec in REPORTS.items()],
                "schema": [{"table": key, "columns": [entry.split()[0] for entry in spec[0].split(", ")]}
                           for key, spec in DATA_VIEWS.items()] if demo else [],
                "segments": [{"key": key, "label": value[0]} for key, value in SEGMENTS.items()] if demo else [],
                "period": period(today()) if demo else None,
                "templates": [repo.public(row) for row in repo.recent(session, account, "template")] if demo else [],
                "history": [repo.public(row, summary=True) for row in repo.recent(session, account, "query")] if demo else [],
                "audiences": [repo.public(row) for row in repo.recent(session, account, "audience")] if demo else [],
            }

    def update_connection(data, revision):
        with Session(engine) as session, session.begin():
            account = locked_account(session, settings.mode)
            old = repo.get(session, account, "connection", "local")
            if revision != (old["revision"] if old else 0):
                raise HTTPException(409, "The connection record changed. Refresh before editing it.")
            state = "recorded" if data else "cleared"
            row = repo.save(session, account, "connection", "local", state, data or {}, old)
            audited(session, account, "amc_connection_metadata", {"state": state, "revision": row["revision"]})
            return {"revision": row["revision"], "connected": False}

    @router.put("/connection", dependencies=[Depends(write)])
    def connection(data: Connection):
        return update_connection(data.model_dump(exclude={"revision"}), data.revision)

    @router.delete("/connection/{revision}", dependencies=[Depends(write)])
    def clear_connection(revision: int):
        return update_connection(None, revision)

    @router.get("/reports/{report}")
    def read_report(report: Report):
        require(report)
        title, description, sql = REPORTS[report]
        return {"title": title, "description": description, "period": period(today()), "source": "synthetic_aggregate",
                **demo_query(sql)}

    @router.post("/queries", dependencies=[Depends(write)])
    def run(data: Run):
        require("query")
        key = data.request_id.hex
        with Session(engine) as session, session.begin():
            account = locked_account(session, settings.mode)
            previous = repo.get(session, account, "query", key)
            if previous:
                if previous["payload"]["sql"] != data.sql:
                    raise HTTPException(409, "This run identifier already belongs to a different query.")
                return repo.public(previous)
            payload = {"sql": data.sql, "period": period(today()), "source": "synthetic_aggregate"}
            try:
                payload.update(demo_query(data.sql))
                state = "completed"
            except QueryRejected as exc:
                payload["error"] = str(exc)
                state = "failed"
            row = repo.save(session, account, "query", key, state, payload)
            audited(session, account, "amc_demo_query", {"run": key, "state": state, "rows": len(payload.get("rows", []))})
            return repo.public(row)

    @router.get("/queries/{key}")
    def query_result(key: UUID):
        require("history")
        with Session(engine) as session:
            row = repo.get(session, find_account(session, settings.mode), "query", key.hex)
            if not row:
                raise HTTPException(404, "Query run is unavailable.")
            return repo.public(row)

    @router.post("/templates", dependencies=[Depends(write)])
    def save_template(data: Template):
        require("templates")
        try:
            demo_query(data.sql)
        except QueryRejected as exc:
            raise HTTPException(422, str(exc)) from exc
        key = sha256(data.name.casefold().encode()).hexdigest()[:40]
        with Session(engine) as session, session.begin():
            account = locked_account(session, settings.mode)
            previous = repo.get(session, account, "template", key)
            row = repo.save(session, account, "template", key, "saved", data.model_dump(), previous)
            return repo.public(row)

    @router.delete("/templates/{key}/{revision}", dependencies=[Depends(write)])
    def archive_template(key: str, revision: int):
        require("templates")
        with Session(engine) as session, session.begin():
            account = locked_account(session, settings.mode)
            old = repo.get(session, account, "template", key)
            if not old or old["state"] != "saved":
                raise HTTPException(404, "Saved template is unavailable.")
            if revision != old["revision"]:
                raise HTTPException(409, "The saved template changed. Refresh before archiving it.")
            return repo.public(repo.save(session, account, "template", key, "archived", old["payload"], old))

    @router.post("/audiences", dependencies=[Depends(write)])
    def create_audience(data: Audience):
        require("audience_builder")
        key = data.request_id.hex
        preview = audience_preview(data.segment, data.window)
        payload = {**preview, "name": data.name, "destination": "Local simulation", "source": "synthetic_aggregate"}
        with Session(engine) as session, session.begin():
            account = locked_account(session, settings.mode)
            old = repo.get(session, account, "audience", key)
            if old:
                if any(old["payload"][field] != payload[field] for field in ("name", "segment", "window")):
                    raise HTTPException(409, "This draft identifier already belongs to a different audience.")
                return repo.public(old)
            return repo.public(repo.save(session, account, "audience", key, "draft", payload))

    @router.post("/audiences/{key}/{action}", dependencies=[Depends(write)])
    def transition(key: UUID, action: Literal["approve", "simulate"], data: Transition):
        require("activation")
        old_state, new_state = ("draft", "approved") if action == "approve" else ("approved", "simulated")
        with Session(engine) as session, session.begin():
            account = locked_account(session, settings.mode)
            ensure_open(autopilot_state(session, account))
            old = repo.get(session, account, "audience", key.hex)
            if not old:
                raise HTTPException(404, "Audience draft is unavailable.")
            if old["state"] == new_state and old["revision"] == data.revision + 1:
                return repo.public(old)
            if old["revision"] != data.revision or old["state"] != old_state:
                raise HTTPException(409, "Refresh the draft and complete the preceding approval step.")
            payload = old["payload"]
            current = audience_preview(payload["segment"], payload["window"])
            if current["suppressed"] or current["estimated_size"] != payload["estimated_size"]:
                raise HTTPException(409, "An eligible current aggregate preview is required.")
            row = repo.save(session, account, "audience", key.hex, new_state, payload, old)
            audited(session, account, "amc_audience_" + new_state, {"draft": key.hex, "before": old_state, "after": new_state})
            return repo.public(row)

    return router
