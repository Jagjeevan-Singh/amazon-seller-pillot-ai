from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from threading import Event
import json
from zoneinfo import ZoneInfo

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import sqlalchemy as sa
from sqlalchemy.orm import Session

from sellerpilot import schema as db
from sellerpilot.config import IST, Mode, Settings
from sellerpilot.daypart_service import DaypartService
from sellerpilot.db import open_engine
from sellerpilot.domain.dayparting import Hour, Policy, current_slot, decision, evaluate, missed_slots, simulate, slot_starts
from sellerpilot.domain.metrics import Fact
from sellerpilot.import_repository import locked_account
from local_application import create_app

NOW = datetime(2026, 12, 3, 12, 15, tzinfo=IST)
KEY = "/api/v1/dayparting"
HEADER = {"X-SellerPilot-Dayparting": "1"}


def policy(**changes):
    return Policy.model_validate({"enabled": True, "windows": [{"weekday": 3, "start": 9, "end": 13, "multiplier": 11000}],
                                  **changes})


def test_dst_and_timezone_offsets_map_real_hours():
    zone = ZoneInfo("America/New_York")
    assert len(slot_starts(date(2026, 3, 8), zone)) == 23
    repeated = [slot for slot in slot_starts(date(2026, 11, 1), zone) if slot.astimezone(zone).hour == 1]
    assert len(repeated) == 2 and repeated[1] - repeated[0] == timedelta(hours=1)
    assert current_slot(repeated[1] + timedelta(minutes=10), zone) == repeated[1]
    assert current_slot(NOW, IST).astimezone(IST).hour == 12


def test_overlap_rejected_and_promotion_replaces_weekday():
    window = {"weekday": 3, "start": 10, "end": 11, "multiplier": 11000}
    with pytest.raises(ValueError, match="cannot overlap"):
        policy(windows=[window, window])
    override = {"kind": "promotion", "name": "Weekend special", "start": "2026-12-03", "end": "2026-12-03", "multiplier": 12000}
    with pytest.raises(ValueError, match="cannot overlap"):
        policy(events=[override, override])
    assert decision(policy(events=[override]), NOW, {}) == (12000, "promotion: Weekend special")


def samples(hour=10, orders=20):
    items = [Hour((NOW - timedelta(weeks=i)).replace(hour=hour, minute=0), Fact(10000, 50000, 1600, 100, orders),
                  True, "test", i) for i in range(2, 6)]
    items.append(Hour((NOW - timedelta(days=1)).replace(hour=hour, minute=0), Fact(10000, 50000, 1600, 100, 100), True, "test", 99))
    return items


def test_profit_signals_use_mature_evidence_and_withhold_missing_inputs():
    evidence, suggestions = evaluate(samples(), policy(), NOW, 7, Decimal(100))
    thursday = next(c for c in evidence["cells"] if c["weekday"] == 3)
    assert suggestions[3, 10] == 11000 and thursday["mature_dates"] == 4
    assert thursday["metrics"]["orders"] == 80 and thursday["mature_clicks"] == 400
    _, weak = evaluate(samples(orders=0), policy(), NOW, 7, Decimal(100))
    assert weak[3, 10] == 9000
    assert not evaluate(samples(), policy(), NOW, 7, None)[1]
    assert not evaluate(samples()[:-1], policy(), NOW, 7, Decimal(100))[1]
    unaligned, recommendations = evaluate(samples(), policy(timezone="UTC"), NOW, 7, Decimal(100))
    assert unaligned["unaligned_observations"] == 5 and not recommendations
    assert simulate([], policy(), {})["observed_affected_spend_paise"] is None


@pytest.fixture
def db_url(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'dayparts.db').as_posix()}"
    monkeypatch.setenv("SELLERPILOT_DATABASE_URL", url)
    command.upgrade(Config(str(Path(__file__).resolve().parents[1] / "alembic.ini")), "head")
    return url


def seed(engine, mode):
    with Session(engine) as session, session.begin():
        account = locked_account(session, mode)
        profile = session.scalar(db.advertising_profiles.insert().values(
            account_id=account, profile_key="test").returning(db.advertising_profiles.c.id))
        return session.scalar(db.campaigns.insert().values(account_id=account, profile_id=profile, campaign_key="coffee",
            ad_type="SP").returning(db.campaigns.c.id))


def saved(engine, mode, campaign, config, cursor):
    with Session(engine) as session, session.begin():
        account = locked_account(session, mode)
        session.execute(db.automation_policies.insert().values(account_id=account, policy_key=f"daypart:{campaign}",
            status="enabled", configuration={"campaign": campaign, "revision": 1,
                "policy": config.model_dump(mode="json"), "cursor": cursor.isoformat()}))


def history(engine):
    with Session(engine) as session:
        return session.execute(sa.select(db.daypart_jobs).order_by(db.daypart_jobs.c.slot)).all()


def test_restart_recovers_current_slot_with_idempotent_concurrent_ticks(db_url):
    settings = Settings(database_url=db_url, mode=Mode.DEMO)
    engine = open_engine(db_url)
    campaign = seed(engine, settings.mode)
    saved(engine, settings.mode, campaign, policy(), NOW.replace(hour=8, minute=0).astimezone(timezone.utc))
    with ThreadPoolExecutor(2) as pool:
        totals = list(pool.map(lambda _: DaypartService(engine, settings).tick(NOW), range(2)))
    assert sorted(totals) == [0, 4]
    assert [row.status for row in history(engine)] == ["missed"] * 3 + ["simulated"]
    assert DaypartService(engine, settings).tick(NOW) == 0
    assert DaypartService(engine, settings).tick(NOW - timedelta(hours=1)) == 0
    assert DaypartService(engine, settings).tick(NOW + timedelta(hours=1)) == 1
    assert history(engine)[-1].multiplier == 10000
    assert len(missed_slots(NOW - timedelta(days=20), NOW, IST)) <= 48
    engine.dispose()


def test_manual_pending_expiry_emergency_stop_and_conflict(db_url):
    settings = Settings(database_url=db_url, mode=Mode.MANUAL)
    engine = open_engine(db_url)
    campaign = seed(engine, settings.mode)
    saved(engine, settings.mode, campaign, policy(), NOW.replace(hour=11, minute=0).astimezone(timezone.utc))
    service = DaypartService(engine, settings)
    assert service.tick(NOW) == 1 and history(engine)[-1].status == "pending"
    client = TestClient(create_app(settings))
    assert client.post("/api/v1/autopilot/control/stop", headers={"X-SellerPilot-Autopilot": "1"}).status_code == 200
    assert history(engine)[-1].status == "blocked"
    assert service.tick(NOW + timedelta(hours=1)) == 1 and history(engine)[-1].status == "blocked"
    assert client.put(KEY + f"/{campaign}", headers=HEADER,
        json={"revision": 1, "approved": True, "policy": policy().model_dump(mode="json")}).status_code == 409
    engine.dispose()


def test_local_schedule_approval_revision_and_import_provenance(db_url):
    settings = Settings(database_url=db_url, mode=Mode.MANUAL)
    engine = open_engine(db_url)
    client = TestClient(create_app(settings))
    mature = datetime.now(IST).date() - timedelta(days=11)
    source = f"Date,Hour,Campaign ID,Spend,Clicks,7 Day Total Orders (#)\n{mature},10,coffee,20,12,3\n"
    response = client.post("/api/v1/imports/commit", headers={"X-SellerPilot-Import": "1"},
        files={"file": ("hourly.csv", source.encode())},
        data={"options": json.dumps({"kind": "ad_hourly", "ad_type": "SP", "attribution_days": 7, "attribution_basis": "click"})})
    assert response.status_code == 201 and response.json()["status"] == "committed", response.text
    job = response.json()["id"]
    campaign = client.get(KEY).json()["campaigns"][0]["id"]
    path = KEY + f"/{campaign}"
    result = client.get(path).json()
    assert result["evidence"]["cells"][0]["metrics"]["orders"] == 3
    assert result["evidence"]["cells"][0]["import_jobs"] == [job] and not result["recommendations"]
    payload = {"revision": 0, "policy": policy().model_dump(mode="json")}
    assert client.put(path, json=payload).status_code == 403
    assert client.put(path, headers=HEADER, json=payload).status_code == 422
    assert client.put(path, headers=HEADER, json={**payload, "approved": True}).json()["revision"] == 1
    assert client.put(path, headers=HEADER, json={**payload, "approved": True}).status_code == 409
    assert client.post(f"/api/v1/imports/{job}/rollback", headers={"X-SellerPilot-Import": "1"}).status_code == 200
    assert client.get(path).json()["evidence"]["cells"] == []
    engine.dispose()


def test_pending_expires_and_stale_recommended_policy_is_blocked(db_url):
    settings = Settings(database_url=db_url, mode=Mode.MANUAL)
    engine = open_engine(db_url)
    manual = seed(engine, settings.mode)
    saved(engine, settings.mode, manual, policy(), NOW.replace(hour=11, minute=0).astimezone(timezone.utc))
    service = DaypartService(engine, settings)
    assert service.tick(NOW) == 1
    assert service.tick(NOW + timedelta(hours=1)) == 1
    assert [item.status for item in history(engine)] == ["expired", "pending"]
    with Session(engine) as session, session.begin():
        account = locked_account(session, settings.mode)
        profile = session.scalar(sa.select(db.advertising_profiles.c.id).where(db.advertising_profiles.c.account_id == account))
        campaign = session.scalar(db.campaigns.insert().values(account_id=account, profile_id=profile,
            ad_type="SP", campaign_key="recommended").returning(db.campaigns.c.id))
    saved(engine, settings.mode, campaign, policy(kind="recommended", windows=[]), NOW.astimezone(timezone.utc) - timedelta(hours=1))
    service.tick(NOW + timedelta(hours=1))
    assert any(item.campaign_id == campaign and item.status == "blocked" for item in history(engine))
    engine.dispose()


def test_enabled_background_scheduler_polls_on_lifespan(db_url, monkeypatch):
    polled = Event()
    monkeypatch.setattr(DaypartService, "tick", lambda *_: polled.set())
    with TestClient(create_app(Settings(database_url=db_url, mode=Mode.MANUAL, enable_dayparting_jobs=True))):
        assert polled.wait(5)
