"""Scoped hourly imports and opt-in external provider contracts."""
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from typing import Protocol

import sqlalchemy as sa

from sellerpilot import schema as db
from sellerpilot.config import IST, Mode
from sellerpilot.domain.dayparting import Hour
from sellerpilot.domain.metrics import Fact


class MarketingStreamReader(Protocol):
    def verified_hours(self, account: int, campaign: int, start: datetime, end: datetime,
                       attribution_days: int) -> list[Hour]:
        """Return verified, fully reconciled campaign-grain hours in INR with offset-aware timestamps."""


class ImportedHours:
    def __init__(self, stream: MarketingStreamReader | None = None):
        self.stream = stream

    def load(self, session, account, campaign, start, end, attribution_days):
        if self.stream is not None:
            first = datetime.combine(start, time(), IST).astimezone(timezone.utc)
            after = datetime.combine(end + timedelta(days=1), time(), IST).astimezone(timezone.utc)
            # Keep source grids separate. Staggered hourly windows cannot safely be added together.
            verified = {}
            for item in self.stream.verified_hours(account, campaign, first, after, attribution_days):
                if item.start.tzinfo and first <= item.start and item.start + timedelta(hours=1) <= after:
                    key = item.start.astimezone(timezone.utc)
                    if key in verified and verified[key] != item:
                        raise ValueError("Conflicting verified hourly revisions")
                    verified[key] = item
            if verified:
                windows = sorted(verified)
                if any(b - a < timedelta(hours=1) for a, b in zip(windows, windows[1:])):
                    raise ValueError("Verified hourly windows overlap")
                return [verified[key] for key in windows]
        c, j = db.hourly_ad_metrics.c, db.import_jobs.c
        joined = db.hourly_ad_metrics.join(db.import_jobs, sa.and_(c.account_id == j.account_id, c.job_id == j.id))
        selected = {}
        query = sa.select(db.hourly_ad_metrics).select_from(joined).where(
            c.account_id == account, c.campaign_id == campaign, c.currency == "INR", j.status == "committed",
            c.day >= start, c.day <= end, c.day == c.end_day).order_by(c.id.desc())
        for row in session.execute(query):
            key = row.day, row.hour
            matched = row.attribution_days == attribution_days and row.attribution_basis == "click"
            if key not in selected or (matched and not selected[key].aligned_attribution):
                fact = Fact(row.spend * 100 if row.spend is not None else None,
                            row.sales * 100 if matched and row.sales is not None else None,
                            row.impressions, row.clicks, row.orders if matched else None)
                selected[key] = Hour(datetime.combine(row.day, time(row.hour), IST), fact, matched,
                                     "Imported hourly advertising", row.job_id)
        return list(selected.values())


@dataclass(frozen=True)
class Action:
    campaign: int
    slot: datetime
    expires: datetime
    multiplier: int
    idempotency_key: str


class ScheduleActionProvider(Protocol):
    def stage(self, action: Action) -> str:
        """Prepare a local result. This call must have no external side effects."""


class LocalScheduleActions:
    def __init__(self, mode: Mode):
        self.mode = mode

    def stage(self, action: Action) -> str:
        if action.expires - action.slot != timedelta(hours=1):
            raise ValueError("Schedule actions must expire after one hour")
        if self.mode is Mode.DEMO:
            return "simulated"
        if self.mode is Mode.MANUAL:
            return "pending"
        raise ValueError("Live schedule dispatch is unavailable")
