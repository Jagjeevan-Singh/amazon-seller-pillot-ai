"""Durable IST report slots, alert history and local delivery."""
from datetime import datetime, timedelta, timezone
import logging
from threading import Lock

import sqlalchemy as sa
from sqlalchemy.orm import Session

from sellerpilot import schema as db
from sellerpilot.assistant_tools import ReadTools
from sellerpilot.config import IST, Mode
from sellerpilot.domain.reporting import AlertSettings, ReportSpec, Schedule, latest_due
from sellerpilot.import_repository import find_account, locked_account
from sellerpilot.operations_repository import configuration, set_configuration
from sellerpilot.reporting_alerts import Candidate, candidates, channel_ready, send_generic
from sellerpilot.reporting_data import build

log = logging.getLogger("uvicorn.error")
PREFERENCES = "report-notification-preferences"
LEASE = timedelta(minutes=5)
RECOVERY = timedelta(days=2)


def utc(moment):
    return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment.astimezone(timezone.utc)


def preferences(session, account):
    row = configuration(session, account, PREFERENCES)
    return AlertSettings.model_validate(row["configuration"]) if row else AlertSettings()


def alert_history(session, account, maximum=100):
    c = db.report_alerts.c
    return [dict(row) for row in session.execute(sa.select(c.id, c.kind, c.title, c.detail, c.path, c.created_at, c.read_at, c.deliveries)
        .where(c.account_id == account).order_by(c.id.desc()).limit(maximum)).mappings()]


def save_alert(session, account, settings, cfg, item, now):
    table = db.report_alerts
    c = table.c
    if item.kind not in settings.enabled:
        return False
    cutoff = now - timedelta(hours=settings.cooldown_hours)
    exists = session.scalar(sa.select(c.id).where(c.account_id == account,
        sa.or_(c.fingerprint == item.fingerprint,
               sa.and_(c.kind == item.kind, c.subject == item.subject, c.created_at >= cutoff))).limit(1))
    if exists is not None:
        return False
    deliveries = {key: "queued" for key in ("email", "telegram")
                  if settings.disclosures_confirmed and getattr(settings, key) and channel_ready(cfg, key)}
    session.execute(table.insert().values(account_id=account, kind=item.kind, subject=item.subject[:180],
        fingerprint=item.fingerprint, title=item.title[:180], detail=item.detail[:500], path=item.path,
        created_at=now, deliveries=deliveries))
    return True


class ReportsService:
    def __init__(self, engine, settings, renderer=build, sender=send_generic):
        self.engine = engine
        self.settings = settings
        self.renderer = renderer
        self.sender = sender
        self.poll_lock = Lock()
        self.last_scan = None

    def claim(self, account, now):
        table, templates = db.report_runs, db.report_templates
        t, r = templates.c, table.c
        work = []
        with Session(self.engine) as session, session.begin():
            locked_account(session, self.settings.mode)
            expired = session.execute(sa.select(table).where(
                r.account_id == account, r.status == "running", r.lease_until <= now).limit(30)).mappings().all()
            for row in expired:
                if row["attempt"] >= 2 or now - utc(row["slot"]) > RECOVERY:
                    session.execute(table.update().where(r.account_id == account, r.id == row["id"])
                        .values(status="failed", finished_at=now, error="The interrupted report could not recover."))
                else:
                    attempt = row["attempt"] + 1
                    session.execute(table.update().where(r.account_id == account, r.id == row["id"])
                        .values(lease_until=now + LEASE, attempt=attempt))
                    work.append((row["id"], attempt, row["slot"], row["spec"]))
            current = session.execute(sa.select(templates).where(t.account_id == account).order_by(t.id)).mappings()
            for saved in current:
                schedule = Schedule.model_validate(saved["schedule"])
                if not schedule.enabled:
                    continue
                slot = latest_due(schedule, now)
                if slot is None or utc(slot) < utc(saved["schedule_from"]):
                    continue
                slot = utc(slot)
                exists = session.scalar(sa.select(r.id).where(r.account_id == account, r.template_id == saved["id"], r.slot == slot))
                if exists is not None:
                    continue
                missed = now - slot > RECOVERY
                identifier = session.scalar(table.insert().values(
                    account_id=account, template_id=saved["id"], slot=slot, status="missed" if missed else "running",
                    attempt=1, lease_until=now + LEASE, spec=saved["spec"],
                    finished_at=now if missed else None, error="Outside the offline recovery window." if missed else None
                ).returning(r.id))
                if not missed:
                    work.append((identifier, 1, slot, saved["spec"]))
        return work

    def finish(self, account, identifier, attempt, result, now):
        table = db.report_runs
        with Session(self.engine) as session, session.begin():
            locked_account(session, self.settings.mode)
            c = table.c
            changed = session.execute(table.update().where(c.account_id == account, c.id == identifier, c.attempt == attempt, c.status == "running")
                .values(status="complete" if result else "failed", finished_at=now,
                        snapshot=result.model_dump(mode="json") if result else None,
                        error=None if result else "The report could not be generated for this slot.")).rowcount
            if changed and result:
                item = Candidate("report_ready", f"run:{identifier}", str(identifier), "Scheduled report is ready",
                                 result.title, "/reports")
                save_alert(session, account, preferences(session, account), self.settings, item, now)

    def scan(self, account, now):
        with Session(self.engine) as session:
            settings = preferences(session, account)
            proposed = candidates(session, account, ReadTools(self.engine, self.settings, now.astimezone(IST).date()), settings)
        with Session(self.engine) as session, session.begin():
            locked_account(session, self.settings.mode)
            current = preferences(session, account)
            return sum(save_alert(session, account, current, self.settings, item, now) for item in proposed)

    def deliver(self, account):
        table = db.report_alerts
        c = table.c
        with Session(self.engine) as session, session.begin():
            locked_account(session, self.settings.mode)
            prefs = preferences(session, account)
            enabled = {key for key in ("email", "telegram") if prefs.disclosures_confirmed and getattr(prefs, key)
                       and channel_ready(self.settings, key)}
            if not enabled:
                return
            matches = [c.deliveries[key].as_string() == "queued" for key in enabled]
            pending = session.execute(sa.select(c.id, c.deliveries).where(c.account_id == account, sa.or_(*matches))
                                      .order_by(c.id).limit(5)).all()
            claimed = []
            for identifier, state in pending:
                for key in enabled:
                    if state.get(key) == "queued":
                        state[key] = "attempted"
                        claimed.append((identifier, key))
                session.execute(table.update().where(c.account_id == account, c.id == identifier).values(deliveries=state))
        for identifier, channel in claimed:
            state = "delivery_uncertain"
            try:
                self.sender(self.settings, channel)
                state = "sent"
            except Exception as exc:
                log.warning("report_notification_delivery_unconfirmed channel=%s type=%s", channel, type(exc).__name__)
            with Session(self.engine) as session, session.begin():
                locked_account(session, self.settings.mode)
                stored = session.scalar(sa.select(c.deliveries).where(c.account_id == account, c.id == identifier))
                session.execute(table.update().where(c.account_id == account, c.id == identifier)
                                .values(deliveries={**stored, channel: state}))

    def tick(self, now=None, force=False):
        now = utc(now or datetime.now(timezone.utc))
        if self.settings.mode not in {Mode.DEMO, Mode.MANUAL} or not self.poll_lock.acquire(blocking=False):
            return {"runs": 0, "alerts": 0}
        try:
            with Session(self.engine) as session:
                account = find_account(session, self.settings.mode)
                if account is None:
                    return {"runs": 0, "alerts": 0}
            runs = self.claim(account, now)
            for identifier, attempt, slot, spec in runs:
                result = None
                try:
                    result = self.renderer(self.engine, self.settings, ReportSpec.model_validate(spec),
                                           utc(slot).astimezone(IST).date())
                except Exception as exc:
                    log.warning("scheduled_report_failed id=%s type=%s", identifier, type(exc).__name__)
                self.finish(account, identifier, attempt, result, now)
            alerts = 0
            if force or self.last_scan is None or now - self.last_scan >= timedelta(minutes=10):
                alerts = self.scan(account, now)
                self.last_scan = now
            self.deliver(account)
            return {"runs": len(runs), "alerts": alerts}
        finally:
            self.poll_lock.release()


def reporting_tick(service):
    try:
        service.tick()
    except Exception as exc:
        log.warning("reporting_worker_unavailable type=%s", type(exc).__name__)
