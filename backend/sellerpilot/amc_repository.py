"""Seller and mode-scoped AMC workspace records."""
from datetime import datetime, timezone

import sqlalchemy as sa

from sellerpilot.schema import amc_records

C = amc_records.c


def get(session, account, kind, key):
    return session.execute(sa.select(amc_records).where(
        C.account_id == account, C.kind == kind, C.record_key == key
    )).mappings().one_or_none()


def recent(session, account, kind, limit=50):
    return session.execute(sa.select(amc_records).where(
        C.account_id == account, C.kind == kind, C.state != "archived"
    ).order_by(C.updated_at.desc(), C.id.desc()).limit(limit)).mappings()


def save(session, account, kind, key, state, payload, previous=None):
    stamp = datetime.now(timezone.utc)
    values = {"state": state, "payload": payload, "updated_at": stamp,
              "revision": (previous["revision"] + 1) if previous else 1}
    if previous:
        session.execute(amc_records.update().where(C.account_id == account, C.id == previous["id"]).values(**values))
    else:
        session.execute(amc_records.insert().values(
            account_id=account, kind=kind, record_key=key, created_at=stamp, **values))
    return {**values, "record_key": key, "created_at": previous["created_at"] if previous else stamp}


def public(row, *, summary=False):
    fields = ("record_key", "state", "revision", "updated_at", "created_at", "payload")
    if row is None:
        return None
    result = {key: row[key] for key in fields}
    for field in ("created_at", "updated_at"):
        if result[field].tzinfo is None:
            result[field] = result[field].replace(tzinfo=timezone.utc)
    if summary:
        payload = row["payload"]
        result["payload"] = {key: payload[key] for key in ("sql", "period", "source")}
        result["payload"]["row_count"] = len(payload.get("rows", ()))
    return result
