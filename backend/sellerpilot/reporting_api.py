"""Local report drafting, exports, templates, scheduling and notifications."""
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import Field
import sqlalchemy as sa
from sqlalchemy.orm import Session

from sellerpilot import schema as db
from sellerpilot.assistant_model import select_locally
from sellerpilot.autopilot import audited
from sellerpilot.config import IST, Mode
from sellerpilot.domain.assistant import RESTRICTED
from sellerpilot.domain.reporting import (
    ALERTS, DEFINITIONS, METRIC_LABELS, AlertSettings, Model, ReportSpec, Schedule, UnknownReportDataset, draft_spec, window,
)
from sellerpilot.import_repository import find_account, locked_account
from sellerpilot.operations_repository import set_configuration
from sellerpilot.reporting_alerts import channel_ready
from sellerpilot.reporting_data import ReportResult, build
from sellerpilot.reporting_exports import export
from sellerpilot.reporting_service import PREFERENCES, ReportsService, alert_history, preferences

FORM = Literal["pdf", "csv", "xlsx"]


class Prompt(Model):
    question: str = Field(min_length=3, max_length=600)


class Save(Model):
    id: int | None = Field(default=None, gt=0)
    revision: int = Field(default=0, ge=0)
    spec: ReportSpec
    schedule: Schedule


class ReadAlerts(Model):
    ids: list[int] | None = Field(default=None, max_length=100)


def create_reporting_router(engine, settings, service=None, planner=select_locally):
    router = APIRouter(prefix="/api/v1/reports", tags=["reporting"])
    service = service or ReportsService(engine, settings)

    def available():
        if settings.mode not in {Mode.DEMO, Mode.MANUAL}:
            raise HTTPException(409, "Use Demo or Manual mode for the reporting workspace.")

    def writable(x_sellerpilot_reports: Annotated[str | None, Header()] = None,
                 sec_fetch_site: Annotated[str | None, Header()] = None):
        available()
        if x_sellerpilot_reports != "1" or sec_fetch_site == "cross-site":
            raise HTTPException(403, "Use the local reporting workspace.")

    def today():
        return datetime.now(IST).date()

    def validated(spec):
        try:
            window(spec, today())
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    def render(spec):
        validated(spec)
        return build(engine, settings, spec, today())

    @router.get("", dependencies=[Depends(available)])
    def workspace():
        t, r = db.report_templates.c, db.report_runs.c
        with Session(engine) as session:
            account = find_account(session, settings.mode)
            templates = session.execute(sa.select(t.id, t.revision, t.name, t.spec, t.schedule, t.updated_at)
                                        .where(t.account_id == account).order_by(t.name)).mappings()
            runs = session.execute(sa.select(r.id, r.template_id, r.slot, r.status, r.error, r.finished_at, t.name)
                .select_from(db.report_runs.join(db.report_templates, sa.and_(t.id == r.template_id, t.account_id == r.account_id)))
                .where(r.account_id == account).order_by(r.slot.desc(), r.id.desc()).limit(100)).mappings()
            return {"mode": settings.mode, "worker_enabled": settings.enable_report_jobs, "ollama_enabled": settings.enable_assistant_ai,
                    "templates": list(templates), "runs": list(runs),
                    "datasets": {key: {"label": value[0], "dimensions": value[1], "aggregations": value[2], "defaults": value[3]}
                                 for key, value in DEFINITIONS.items()}, "metrics": METRIC_LABELS}

    @router.post("/draft", dependencies=[Depends(writable)])
    def draft(payload: Prompt):
        if RESTRICTED.search(payload.question):
            raise HTTPException(422, "The report builder accepts read-only reporting requests.")
        try:
            try:
                spec = draft_spec(payload.question, today=today())
                method = "deterministic"
            except UnknownReportDataset:
                selection = planner(settings, payload.question, None)
                spec = draft_spec(payload.question, selection, today())
                method = "ollama"
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"spec": spec, "method": method}

    @router.post("/preview", dependencies=[Depends(writable)])
    def preview(spec: ReportSpec):
        return render(spec)

    @router.post("/export", dependencies=[Depends(writable)])
    def export_preview(spec: ReportSpec, format: FORM = "pdf"):
        return export(render(spec), format)

    @router.put("/templates", dependencies=[Depends(writable)])
    def save(payload: Save):
        # A custom range cannot be in the future. A relative range can have zero
        # completed days when the template is saved on the first day of a period.
        if payload.spec.period == "custom":
            validated(payload.spec)
        now = datetime.now(timezone.utc)
        table = db.report_templates
        c = table.c
        values = {"name": payload.spec.title, "spec": payload.spec.model_dump(mode="json"),
                  "schedule": payload.schedule.model_dump(mode="json"), "updated_at": now}
        with Session(engine) as session, session.begin():
            account = locked_account(session, settings.mode)
            match = session.scalar(sa.select(c.id).where(c.account_id == account, c.name == payload.spec.title))
            if match is not None and match != payload.id:
                raise HTTPException(409, "A report template already uses that title.")
            if payload.id is not None:
                existing = session.execute(sa.select(c.revision, c.schedule).where(c.account_id == account, c.id == payload.id)).one_or_none()
                if existing is None:
                    raise HTTPException(404, "Report template is unavailable.")
                if existing.revision != payload.revision:
                    raise HTTPException(409, "This report changed. Reload the saved template before editing.")
                if existing.schedule != values["schedule"]:
                    values["schedule_from"] = now
                revision = payload.revision + 1
                session.execute(table.update().where(c.account_id == account, c.id == payload.id)
                                .values(**values, revision=revision))
                audited(session, account, "report_template_saved", {"template_id": payload.id, "revision": revision})
                return {"id": payload.id, "revision": revision}
            if session.scalar(sa.select(sa.func.count(c.id)).where(c.account_id == account)) >= 50:
                raise HTTPException(422, "The workspace supports up to 50 saved report templates.")
            identifier = session.scalar(table.insert().values(**values, account_id=account, revision=1, schedule_from=now).returning(c.id))
            audited(session, account, "report_template_saved", {"template_id": identifier, "revision": 1})
            return {"id": identifier, "revision": 1}

    @router.post("/run-due", dependencies=[Depends(writable)])
    def run_due():
        return service.tick(force=True)

    def get_snapshot(run_id):
        c = db.report_runs.c
        with Session(engine) as session:
            account = find_account(session, settings.mode)
            data = session.scalar(sa.select(c.snapshot).where(c.account_id == account, c.id == run_id, c.status == "complete"))
        if data is None:
            raise HTTPException(404, "The scheduled report snapshot is unavailable.")
        return ReportResult.model_validate(data)

    @router.get("/runs/{run_id}", dependencies=[Depends(available)])
    def run(run_id: int):
        return get_snapshot(run_id)

    @router.get("/runs/{run_id}/export", dependencies=[Depends(available)])
    def export_run(run_id: int, format: FORM = "pdf"):
        return export(get_snapshot(run_id), format)

    @router.get("/notifications", dependencies=[Depends(available)])
    def notifications():
        c = db.report_alerts.c
        with Session(engine) as session:
            account = find_account(session, settings.mode)
            return {"alerts": alert_history(session, account), "preferences": preferences(session, account),
                    "unread": session.scalar(sa.select(sa.func.count(c.id)).where(c.account_id == account, c.read_at.is_(None))),
                    "types": ALERTS, "channels": {channel: channel_ready(settings, channel) for channel in ("email", "telegram")}}

    @router.put("/notifications/preferences", dependencies=[Depends(writable)])
    def save_preferences(payload: AlertSettings):
        for channel in ("email", "telegram"):
            if getattr(payload, channel) and not channel_ready(settings, channel):
                raise HTTPException(422, f"Configure the optional {channel} delivery settings before enabling it.")
        with Session(engine) as session, session.begin():
            account = locked_account(session, settings.mode)
            set_configuration(session, account, PREFERENCES, payload.model_dump(mode="json"))
            audited(session, account, "report_notification_preferences_saved", {"enabled_count": len(payload.enabled)})
        return {"status": "saved"}

    @router.put("/notifications/read", dependencies=[Depends(writable)])
    def read(payload: ReadAlerts):
        table = db.report_alerts
        c = table.c
        with Session(engine) as session, session.begin():
            account = find_account(session, settings.mode)
            stmt = table.update().where(c.account_id == account, c.read_at.is_(None))
            if payload.ids is not None:
                stmt = stmt.where(c.id.in_(payload.ids))
            result = session.execute(stmt.values(read_at=datetime.now(timezone.utc)))
            return {"read": result.rowcount}

    return router
