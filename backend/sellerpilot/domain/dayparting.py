"""Pure scheduling, evidence assessment and historical exposure calculations."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, field_validator, model_validator

from sellerpilot.config import IST
from sellerpilot.domain.autopilot import posterior
from sellerpilot.domain.metrics import Fact, summarize

UTC = timezone.utc
NEUTRAL = 10_000
RECOVERY_HOURS = 48


class Window(BaseModel):
    model_config = {"extra": "forbid"}
    weekday: int = Field(ge=0, le=6)
    start: int = Field(ge=0, le=23)
    end: int = Field(ge=1, le=24)
    multiplier: int = Field(ge=8000, le=12000)


class Event(BaseModel):
    model_config = {"extra": "forbid", "str_strip_whitespace": True}
    name: str = Field(min_length=1, max_length=70)
    kind: Literal["holiday", "promotion"]
    start: date
    end: date
    multiplier: int = Field(ge=8000, le=12000)


class Policy(BaseModel):
    model_config = {"extra": "forbid"}
    timezone: str = Field(default="Asia/Kolkata", max_length=60)
    kind: Literal["manual", "recommended"] = "manual"
    enabled: bool = False
    windows: list[Window] = Field(default_factory=list, max_length=168)
    events: list[Event] = Field(default_factory=list, max_length=50)
    lookback: int = Field(default=56, ge=28, le=90)
    min_clicks: int = Field(default=60, ge=30, le=5000)
    min_dates: int = Field(default=3, ge=3, le=12)
    high: int = Field(default=11000, ge=10000, le=12000)
    low: int = Field(default=9000, ge=8000, le=10000)

    @field_validator("timezone")
    @classmethod
    def known_zone(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError("Use an IANA timezone such as Asia/Kolkata") from error
        return value

    @model_validator(mode="after")
    def no_conflicts(self):
        occupied = set()
        for w in self.windows:
            hours = {(w.weekday, hour) for hour in range(w.start, w.end)}
            if not hours or occupied & hours:
                raise ValueError("Weekly windows must be nonempty and cannot overlap. Split midnight crossings.")
            occupied |= hours
        events = sorted(self.events, key=lambda event: event.start)
        for i, event in enumerate(events):
            if event.end < event.start or (event.end - event.start).days > 90 or (i and events[i-1].end >= event.start):
                raise ValueError("Event ranges must be ordered, at most 91 days, and cannot overlap.")
        if self.kind == "recommended" and self.windows:
            raise ValueError("Clear manual windows before enabling the recommended policy.")
        if self.enabled and self.kind == "manual" and not (self.windows or self.events):
            raise ValueError("Add a weekly window or dated event before enabling the manual policy.")
        return self


@dataclass(frozen=True)
class Hour:
    start: datetime
    fact: Fact
    aligned_attribution: bool
    source: str
    job_id: int | None = None


def slot_starts(day, zone):
    """Map real local-hour boundaries to UTC, including both fall-back occurrences."""
    result = set()
    for hour in range(24):
        wall = datetime.combine(day, time(hour))
        for fold in (0, 1):
            candidate = wall.replace(tzinfo=zone, fold=fold).astimezone(UTC)
            if candidate.astimezone(zone).replace(tzinfo=None) == wall:
                result.add(candidate)
    return sorted(result)


def current_slot(now, zone):
    local = now.astimezone(zone)
    # After a half-hour DST jump there may be no real boundary within this hour.
    return next((instant for instant in reversed(slot_starts(local.date(), zone))
                 if instant <= now and instant.astimezone(zone).hour == local.hour), None)


def missed_slots(cursor, target, zone):
    if not cursor or cursor >= target:
        return []
    start = max(cursor, target - timedelta(hours=RECOVERY_HOURS))
    first = start.astimezone(zone).date()
    last = target.astimezone(zone).date()
    return [item for i in range((last - first).days + 1)
            for item in slot_starts(first + timedelta(days=i), zone) if start < item < target]


def decision(policy, instant, cells):
    local = instant.astimezone(ZoneInfo(policy.timezone))
    for item in policy.events:
        if item.start <= local.date() <= item.end:
            return item.multiplier, f"{item.kind}: {item.name}"
    if policy.kind == "recommended":
        return cells.get((local.weekday(), local.hour), NEUTRAL), "hourly evidence"
    action = next((w.multiplier for w in policy.windows if w.weekday == local.weekday() and w.start <= local.hour < w.end), NEUTRAL)
    return action, "weekly policy" if action != NEUTRAL else "baseline"


def evaluate(hours, policy, now, attribution_days, target_cpa):
    today = now.astimezone(IST).date()
    cutoff = today - timedelta(days=attribution_days + 1)
    zone = ZoneInfo(policy.timezone)
    latest = max((item.start.astimezone(IST).date() for item in hours), default=None)
    fresh = latest is not None and latest >= today - timedelta(days=7)
    aligned, omitted = defaultdict(list), 0
    for item in hours:
        local = item.start.astimezone(zone)
        end = (item.start + timedelta(hours=1)).astimezone(zone)
        if local.minute or end.minute or end.utcoffset() != local.utcoffset():
            omitted += 1
        else:
            aligned[local.weekday(), local.hour].append(item)
    cells, recommendations = [], {}
    for (weekday, hour), items in sorted(aligned.items()):
        traffic = summarize([item.fact for item in items])
        completed = [item for item in items if item.aligned_attribution and item.start.astimezone(IST).date() <= cutoff]
        mature = summarize([item.fact for item in completed])
        dates = {item.start.astimezone(zone).date() for item in completed if item.fact.clicks}
        qualified = mature.clicks and mature.orders is not None and mature.orders <= mature.clicks
        interval = posterior(mature.orders, mature.clicks, 4) if qualified else None
        surplus, signal = None, "insufficient"
        if interval and target_cpa is not None and mature.cpc is not None:
            surplus = [round(Decimal(str(p)) * target_cpa - mature.cpc, 2) for p in interval]
        if (fresh and len(dates) >= policy.min_dates and qualified and mature.clicks >= policy.min_clicks and surplus):
            if surplus[1] > 0 and mature.orders >= 3:
                signal = "high"
                recommendations[weekday, hour] = policy.high
            elif surplus[2] < 0:
                signal = "low"
                recommendations[weekday, hour] = policy.low
            else:
                signal = "uncertain"
        cells.append({"weekday": weekday, "hour": hour,
                      "metrics": {**traffic.model_dump(mode="json"), **{key: mature.model_dump(mode="json")[key]
                                   for key in ("orders", "ad_sales", "cvr_pct", "acos_pct", "roas")}},
                      "mature_cpc": mature.cpc, "mature_clicks": mature.clicks, "mature_dates": len(dates),
                      "cvr_interval": interval, "surplus_per_click": surplus, "signal": signal,
                      "sources": sorted({item.source for item in items}),
                      "import_jobs": sorted({item.job_id for item in items if item.job_id})})
    return {"cells": cells, "latest_hour_date": latest, "fresh": fresh, "mature_through": cutoff,
            "unaligned_observations": omitted, "target_cpa": target_cpa}, recommendations


def simulate(hours, policy, recommendations):
    observed, covered, spend, weighted, unknown = len(hours), 0, Decimal(0), Decimal(0), 0
    zone = ZoneInfo(policy.timezone)
    for item in hours:
        local = item.start.astimezone(zone)
        end = (item.start + timedelta(hours=1)).astimezone(zone)
        if local.minute or end.minute or local.utcoffset() != end.utcoffset():
            continue
        multiplier, _ = decision(policy, item.start, recommendations)
        if multiplier == NEUTRAL:
            continue
        covered += 1
        if item.fact.spend_minor is None:
            unknown += 1
        else:
            amount = Decimal(item.fact.spend_minor)
            spend += amount
            weighted += amount * multiplier
    return {"observed_hours": observed, "affected_hours": covered,
            "observed_affected_spend_paise": str(spend) if covered and not unknown else None,
            "spend_weighted_multiplier_bps": round(weighted / spend) if spend and not unknown else None}
