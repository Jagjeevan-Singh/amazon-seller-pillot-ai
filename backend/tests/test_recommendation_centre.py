from datetime import datetime, timedelta, timezone

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

from sellerpilot import recommendation_api as api, schema as db
from sellerpilot.autopilot import State, persist, storage
from sellerpilot.config import IST, Mode, Settings
from sellerpilot.db import open_engine
from sellerpilot.domain.recommendations import conflict, make_plan, ranking
from sellerpilot.import_repository import locked_account
from sellerpilot.recommendation_sources import opportunity

NOW = datetime(2026, 12, 5, 14, tzinfo=IST).astimezone(timezone.utc)
URL = "/api/v1/recommendation-centre"
HEADER = {"X-SellerPilot-Recommendations": "1"}


def idea(key, *, source="profit", category="Profit improvement", **data):
    return opportunity(key, source, category, key, "Observed shortfall", "Review evidence", **data)


def reference(row):
    return {key: row[key] for key in ("key", "revision", "fingerprint")}


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    engine = open_engine(f"sqlite:///{(tmp_path / 'recommendations.db').as_posix()}")
    db.metadata.create_all(engine)
    settings = Settings(database_url=str(engine.url), mode=Mode.DEMO, enable_report_jobs=False)
    with Session(engine) as session, session.begin():
        account = locked_account(session, settings.mode)
    sources = [
        idea("margin", current={"margin": 9}, proposed={"margin": 12}),
        idea("growth", source="autopilot", category="Profitable growth", intent="grow", products=[4]),
        idea("stock", source="inventory", category="Inventory protection", intent="protect", products=[4]),
    ]
    native_rows = []
    calls = []
    clock = [NOW]

    def approve(session, account_id, kind, ident, action):
        calls.append((account_id, kind, ident, action))
        raise HTTPException(409, "Current budget evidence has changed.")

    monkeypatch.setattr(api, "advisories", lambda session, engine, settings, ident, day: sources if ident == account else [])
    monkeypatch.setattr(api, "native", lambda session, ident: native_rows if ident == account else [])
    app = FastAPI()
    app.include_router(api.create_recommendation_router(engine, settings, {"planning": approve}, clock=lambda: clock[0]))
    app.include_router(api.create_recommendation_router(engine, settings.model_copy(update={"mode": Mode.MANUAL}), {}), prefix="/manual")
    app.include_router(api.create_recommendation_router(engine, settings.model_copy(update={"mode": Mode.PRODUCTION}), {}), prefix="/production")
    with TestClient(app) as client:
        yield client, engine, account, sources, native_rows, calls, clock
    engine.dispose()


def listing(client):
    result = client.get(URL)
    assert result.status_code == 200, result.text
    return {item["key"]: item for item in result.json()["items"]}


def post(client, path, **payload):
    return client.post(URL + "/" + path, json=payload, headers=HEADER)


def test_conflict_uses_phrase_boundaries_stock_precedence_and_single_native_step():
    negative = idea("neg", source="negation", dispatch="negation", intent="exclude", term="instant coffee", match="negative phrase")
    harvest = idea("harvest", source="keyword", dispatch="negation", intent="harvest", term="strong instant coffee")
    assert "block a proposed harvest" in conflict(negative, harvest)
    assert "one at a time" in conflict(negative, {**harvest, "term": "instant coffees"})
    assert ranking(4, 4, 4, 4, 4)["score"] < ranking(4, 4, 4, 4, 0)["score"]
    bids = [idea("growth", intent="grow", products=[4], dispatch="autopilot", factors=(4, 4, 4, 4, 0)),
            idea("stock", intent="protect", products=[4], category="Inventory protection"),
            idea("ad-set", dispatch="budget", campaigns=[1]), idea("other", dispatch="campaign", campaigns=[2])]
    for item in bids:
        item.update(status="approved", revision=1)
    plan = make_plan(bids, ["growth", "other", "ad-set"], False, 1)
    assert [step["key"] for step in plan["steps"]] == ["ad-set"]
    assert "inventory protection" in next(row["reason"] for row in plan["excluded"] if row["key"] == "growth")
    assert plan["token"] != make_plan(bids, ["growth", "other", "ad-set"], False, 2)["token"]


def test_review_is_atomic_and_evidence_revisions_fence_changes(workspace):
    client, _, _, sources, _, _, clock = workspace
    items = listing(client)
    margin, growth = reference(items["margin"]), reference(items["growth"])
    assert client.post(URL + "/review", json={"action": "approve", "items": [margin]}).status_code == 403
    stale = {**growth, "revision": 1}
    assert post(client, "review", action="approve", items=[margin, stale]).status_code == 409
    assert listing(client)["margin"]["status"] == "proposed"
    assert post(client, "review", action="snooze", items=[margin], hours=3).status_code == 200
    assert listing(client)["margin"]["status"] == "snoozed"
    clock[0] += timedelta(hours=3)
    margin = reference(listing(client)["margin"])
    assert listing(client)["margin"]["status"] == "proposed"
    assert post(client, "review", action="approve", items=[margin]).status_code == 200
    assert post(client, "review", action="approve", items=[margin]).status_code == 200
    assert post(client, "review", action="edit", items=[reference(listing(client)["margin"])], note="Recheck refunds").status_code == 200
    assert listing(client)["margin"]["status"] == "proposed"
    sources[0] = idea("margin", current={"margin": 5}, proposed={"margin": 12})
    assert post(client, "review", action="reject", items=[margin]).status_code == 409
    assert client.get("/manual" + URL).json()["items"] == []
    assert client.get("/production" + URL).status_code == 409


def test_execution_receipt_emergency_stop_and_compensation_guard(workspace):
    client, engine, account, _, _, _, _ = workspace
    refs = [reference(listing(client)[key]) for key in ("margin", "growth")]
    assert post(client, "review", action="approve", items=refs).status_code == 200
    keys = ["margin", "growth"]
    plan = post(client, "plan", keys=keys).json()
    assert len(plan["excluded"]) == 1 and len(plan["steps"]) == 1
    with Session(engine) as session, session.begin():
        control = State(emergency_stop=True, revision=1)
        persist(session, account, storage(session, account), control)
    assert post(client, "execute", keys=keys, token=plan["token"]).status_code == 409
    assert post(client, "review", action="approve", items=[reference(listing(client)["stock"])]).status_code == 409
    with Session(engine) as session, session.begin():
        persist(session, account, storage(session, account), State(revision=2))
    assert post(client, "execute", keys=keys, token=plan["token"]).status_code == 409
    plan = post(client, "plan", keys=keys).json()
    first = post(client, "execute", keys=keys, token=plan["token"])
    assert first.status_code == 200 and first.json()["results"][0]["result"] == "reviewed"
    assert post(client, "execute", keys=keys, token=plan["token"]).json() == first.json()
    assert listing(client)["margin"]["status"] == "reviewed"
    assert post(client, "revert", **reference(listing(client)["margin"])).status_code == 409
    with Session(engine) as session:
        assert session.scalar(sa.select(sa.func.count()).select_from(db.audit_history).where(
            db.audit_history.c.event == "recommendation_execution")) == 1


@pytest.mark.parametrize("today", [True, False])
def test_native_fences_record_failed_without_changing_financial_value(workspace, today):
    client, _, account, _, native, calls, _ = workspace
    native.append(idea("budget", source="budget", category="Budget optimization", dispatch="budget", source_id=15,
                       source_date=(NOW.astimezone(IST).date() - timedelta(days=0 if today else 1)),
                       current={"daily_paise": 100}, proposed={"daily_paise": 110}))
    assert post(client, "review", action="approve", items=[reference(listing(client)["budget"])]).status_code == 200
    plan = post(client, "plan", keys=["budget"]).json()
    applied = post(client, "execute", keys=["budget"], token=plan["token"]).json()
    assert applied["results"][0]["result"] == "failed"
    assert calls == ([(account, "budget", 15, "approve")] if today else [])
    history = client.get(URL).json()["history"]
    event = next(row for row in history if row["event"] == "recommendation_execution")
    assert event["detail"]["after"]["value"] == event["detail"]["before"]["value"] == {"daily_paise": 100}
