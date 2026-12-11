from copy import deepcopy
from datetime import date, datetime, timedelta
from pathlib import Path
import json

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from sellerpilot import schema as db
from sellerpilot.autopilot import Config, create_autopilot_router, scoped_rule
from sellerpilot.config import IST, Mode, Settings
from sellerpilot.db import open_engine
from sellerpilot.domain.autopilot import BidPoint, Evidence, Row, Rule, Strategy, posterior, recommend, replay, response_fit
from sellerpilot.import_repository import locked_account
from local_application import create_app

TODAY = date(2026, 12, 1)
HEADER = {"X-SellerPilot-Autopilot": "1"}


def sample(today=TODAY, campaign=1, sku=1):
    return Evidence(
        "keyword:1", "Coffee exact", campaign, sku, "exact", True,
        rows=[Row(today - timedelta(days=i), 2500, 100, 12, 80_000, 500_000) for i in range(1, 75)],
        bids=[BidPoint(today - timedelta(days=50), 600)], multiplier_bps=11_500,
        stock=100, stock_day=today, target_cpa=6000, break_even_cpa=8500,
        contribution=14000, reported_sales_comparable=True,
    )


def test_delayed_conversions_are_excluded_from_credible_rate_and_spend():
    e = sample()
    baseline = recommend(e, Rule(), TODAY, 7, 1000, 5_000_000)
    e.rows = [Row(r.day, 100_000, 5000, 5000, 900, 50_000) if (TODAY - r.day).days <= 7 else r for r in e.rows]
    assert recommend(e, Rule(), TODAY, 7, 1000, 5_000_000) == baseline
    assert baseline["period"]["end"] == "2026-11-23"
    assert baseline["evidence"]["clicks"] == 3000
    assert baseline["action"] == "decrease"
    assert baseline["proposed_paise"] == 540
    assert baseline["proposed_paise"] <= baseline["safety"]["profitable_base_cap_paise"]
    assert baseline["effect"]["lower_paise_per_day"] <= baseline["effect"]["upper_paise_per_day"]


def test_increase_requires_positive_contribution_fit_and_daily_headroom():
    e = sample()
    start = TODAY - timedelta(days=37)
    e.bids = [BidPoint(start + timedelta(days=i * 10), bid) for i, bid in enumerate((400, 500, 600))]
    e.rows = []
    e.target_cpa, e.break_even_cpa = 10_000, 12_000
    for i in range(30):
        clicks = (60, 90, 125)[i // 10]
        e.rows.append(Row(start + timedelta(days=i), 2500, clicks, clicks // 5, clicks * 300, clicks * 3000))
    result = recommend(e, Rule(), TODAY, 7, 1_000, 1_000_000)
    assert result["action"] == "increase" and result["proposed_paise"] == 660
    assert result["effect"]["lower_paise_per_day"] > 0
    assert result["safety"]["daily_reserve_paise"] > 0
    for risk in ("critical", "recovering"):
        e.inventory_risk = risk
        guarded = recommend(e, Rule(), TODAY, 7, 1_000, 1_000_000)
        assert guarded["action"] == "hold"
        assert any(word in guarded["reason"].lower() for word in ("stock", "inventory"))
    e.inventory_risk = None
    limited = recommend(e, Rule(), TODAY, 7, 1_000, 1_000 + result["safety"]["daily_reserve_paise"] - 1)
    assert limited["action"] == "hold" and "headroom" in limited["reason"]
    e.bids = e.bids[-1:]
    unverified = recommend(e, Rule(), TODAY, 7, 1_000, 1_000_000)
    assert unverified["action"] == "hold" and "observational response" in unverified["reason"]


@pytest.mark.parametrize(("key", "value", "message"), [
    ("target_cpa", None, "costs"), ("contribution", -1, "nonpositive"),
    ("stock", 0, "Stock shortage"), ("multiplier_bps", None, "maximum effective"),
    ("bids", [BidPoint(TODAY, 600)], "cooldown"),
])
def test_evidence_gates(key, value, message):
    e = sample()
    setattr(e, key, value)
    result = recommend(e, Rule(), TODAY, 7, 0, 500_000)
    assert result["action"] == "hold"
    assert message in result["reason"]


def test_daily_limit_and_effective_placement_ceiling():
    e = sample()
    assert "daily account limit" in recommend(e, Rule(), TODAY, 7, 500, 500)["reason"]
    e.multiplier_bps = 30_000
    result = recommend(e, Rule(), TODAY, 7, 0, 500_000)
    assert result["action"] == "hold"
    assert "profitable ceiling" in result["reason"]


def test_sparse_evidence_and_bounded_experiment():
    e = sample()
    e.target_cpa = 300_000
    e.rows = [Row(TODAY - timedelta(days=9), 100, 2, 0, 100, 0)]
    default = recommend(e, Rule(), TODAY, 7, 0, 5_000_000)
    assert default["action"] == "hold"
    assert "Collect more" in default["reason"]
    policy = Rule(strategy=Strategy.LAUNCH, conversion_prior_pct=15, exploration_daily_paise=4000)
    action = recommend(e, policy, TODAY, 7, 0, 5_000_000)
    assert action["action"] == "experiment"
    assert 600 < action["proposed_paise"] <= 630
    assert action["confidence"] == "low" and action["approval_required"]
    assert recommend(e, policy, TODAY, 7, None, 5_000_000)["action"] == "hold"
    assert recommend(e, policy, TODAY, 7, 499, 500)["action"] == "hold"
    e.rows = [Row(TODAY - timedelta(days=9), 100, 2, None, 100, None)]
    assert recommend(e, policy, TODAY, 7, 0, 10_000)["conversion_posterior"] is None


def test_statistical_interval_replay_and_response():
    small = posterior(3, 25, 4)
    large = posterior(300, 2500, 4)
    assert small[2] - small[1] > large[2] - large[1]
    e = sample()
    assert replay(e, Rule(), TODAY, 7)["folds"] > 0
    assert 0 <= replay(e, Rule(), TODAY, 7)["brier_score"] <= 1
    e.bids = [BidPoint(TODAY - timedelta(days=days), price) for days, price in ((60, 100), (48, 400), (36, 900))]
    e.rows = [Row(TODAY - timedelta(days=days), 1000, (10 if days > 48 else 20 if days > 36 else 30), 1, 500, 1000)
              for days in range(25, 60)]
    model = response_fit(e.rows, e.bids)
    assert model and model["diminishing_returns"] and model["regimes"] == 3
    assert response_fit(e.rows, e.bids[:2]) is None


def test_target_scope_cannot_loosen_global_controls():
    e = sample()
    config = Config(account=Rule(max_bid=800, increase_pct=8), overrides={
        "campaign:1": Rule(strategy=Strategy.CLEARANCE, max_bid=700),
        "product:1": Rule(strategy=Strategy.GROWTH),
        "target:keyword:1": Rule(strategy=Strategy.CUSTOM, custom_goal="efficiency", max_bid=4000, increase_pct=20),
    })
    rule = scoped_rule(config, e)
    assert (rule.strategy, rule.max_bid, rule.increase_pct) == (Strategy.CUSTOM, 700, 8)


@pytest.fixture
def service(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'autopilot.db').as_posix()}"
    monkeypatch.setenv("SELLERPILOT_DATABASE_URL", url)
    command.upgrade(AlembicConfig(str(Path(__file__).resolve().parents[1] / "alembic.ini")), "head")
    engine = open_engine(url)

    def client(mode, real_provider=False):
        if real_provider:
            return TestClient(create_app(Settings(database_url=url, mode=mode, enable_jobs=False)))
        with Session(engine) as session, session.begin():
            account = locked_account(session, mode)
            profile = session.scalar(db.advertising_profiles.insert().values(
                account_id=account, profile_key="test-profile").returning(db.advertising_profiles.c.id))
            campaign = session.scalar(db.campaigns.insert().values(account_id=account, profile_id=profile, ad_type="SP",
                                               campaign_key="coffee").returning(db.campaigns.c.id))
            sku = session.scalar(db.skus.insert().values(account_id=account, sku="BEANS").returning(db.skus.c.id))

        class TestProvider:
            def load(self, today, observations, simulations, spend_verified):
                e = sample(today, campaign, sku)
                if e.key in simulations:
                    point = simulations[e.key]
                    e.bids.append(BidPoint(point.day, point.bid))
                return [e], [{"id": campaign, "label": "Coffee"}], [{"id": sku, "sku": "BEANS"}], 1000

        app = FastAPI()
        from sellerpilot.recommendation_api import create_recommendation_router

        settings = Settings(database_url=url, mode=mode)
        actions = {}
        app.include_router(create_autopilot_router(engine, settings, TestProvider(), actions=actions))
        app.include_router(create_recommendation_router(engine, settings, actions))
        return TestClient(app), campaign

    yield client
    engine.dispose()


def test_approval_audits_idempotency_and_emergency_stop(service):
    client, campaign = service(Mode.DEMO)
    root = "/api/v1/autopilot"
    initial = client.get(root).json()["state"]["configuration"]
    assert initial["mode"] == "recommendation_only"
    assert client.post(root + "/run").status_code == 403
    assert client.post(root + "/run", headers=HEADER).json()["plans"][0]["action"] == "hold"
    settings = {**initial, "mode": "approval_required", "eligible_campaigns": [campaign]}
    assert client.put(root + "/settings", headers=HEADER, json=settings).status_code == 200
    original = client.post(root + "/run", headers=HEADER).json()["plans"][0]
    plan_id = original["id"]
    assert client.post(root + "/run", headers=HEADER).json()["plans"][0]["id"] == plan_id
    assert client.post(root + "/control/stop", headers=HEADER).json()["emergency_stop"]
    assert client.post(root + "/run", headers=HEADER).status_code == 409
    assert client.post(root + f"/approve/{plan_id}", headers=HEADER).status_code == 409
    assert client.post(root + "/control/resume", headers=HEADER).status_code == 409
    assert client.post(root + "/control/reset", headers=HEADER).status_code == 200
    assert client.post(root + "/control/resume", headers=HEADER).status_code == 200
    new_id = client.post(root + "/run", headers=HEADER).json()["plans"][0]["id"]
    assert new_id != plan_id
    assert client.post(root + f"/approve/{new_id}", headers=HEADER).json()["decision"] == "simulated"
    assert client.post(root + f"/approve/{new_id}", headers=HEADER).json()["decision"] == "simulated"
    result = client.post(root + "/run", headers=HEADER).json()["plans"][0]
    assert result["action"] == "hold" and "cooldown" in result["reason"]


def test_centre_reverts_only_the_expected_demo_bid(service, monkeypatch):
    from sellerpilot.campaign_provider import LocalCampaignProvider

    client, campaign = service(Mode.DEMO)
    monkeypatch.setattr(LocalCampaignProvider, "load",
                        lambda *args: {"campaigns": [{"id": campaign, "status": "enabled"}]})
    automatic = "/api/v1/autopilot"
    centre = "/api/v1/recommendation-centre"
    headers = {"X-SellerPilot-Recommendations": "1"}
    config = client.get(automatic).json()["state"]["configuration"]
    config.update(mode="approval_required", eligible_campaigns=[campaign], limit_paise=1_000_000)
    assert client.put(automatic + "/settings", headers=HEADER, json=config).status_code == 200
    proposed = client.post(automatic + "/run", headers=HEADER).json()["plans"][0]
    key = f"proposal:{proposed['id']}"

    def reference():
        row = next(row for row in client.get(centre).json()["items"] if row["key"] == key)
        return {name: row[name] for name in ("key", "revision", "fingerprint")}, row["status"]

    assert client.post(centre + "/review", headers=headers, json={"action": "approve", "items": [reference()[0]]}).status_code == 200
    plan = client.post(centre + "/plan", headers=headers, json={"keys": [key]}).json()
    result = client.post(centre + "/execute", headers=headers, json={"keys": [key], "token": plan["token"]})
    assert result.json()["results"][0]["result"] == "simulated", result.text
    assert client.get(automatic).json()["state"]["simulations"][proposed["target"]]["bid"] == proposed["proposed_paise"]
    current, status = reference()
    assert status == "simulated"
    assert client.post(centre + "/revert", headers=headers, json=current).json()["status"] == "reverted"
    assert client.post(centre + "/revert", headers=headers, json=current).json()["status"] == "reverted"
    assert not client.get(automatic).json()["state"]["simulations"]
    assert reference()[1] == "reverted"


def test_manual_approval_never_executes_and_restricted_is_demo_only(service):
    client, campaign = service(Mode.MANUAL)
    root = "/api/v1/autopilot"
    initial = client.get(root).json()["state"]["configuration"]
    assert client.put(root + "/settings", headers=HEADER, json={**initial, "mode": "restricted_automatic"}).status_code == 422
    assert client.put(root + "/settings", headers=HEADER, json={**initial, "mode": "approval_required",
                       "eligible_campaigns": [campaign], "limit_paise": 1_000_000}).status_code == 200
    report = client.post(root + "/run", headers=HEADER).json()["plans"][0]
    assert report["action"] == "decrease"
    assert client.post(root + f'/approve/{report["id"]}', headers=HEADER).json()["decision"] == "approved_for_review"
    assert not client.get(root).json()["state"]["simulations"]


def test_restricted_mode_and_analysis_are_distinct(service):
    client, campaign = service(Mode.DEMO)
    root = "/api/v1/autopilot"
    initial = client.get(root).json()["state"]["configuration"]
    assert client.put(root + "/settings", headers=HEADER, json={**initial, "mode": "analysis_only",
                       "eligible_campaigns": [campaign]}).status_code == 200
    analysis = client.post(root + "/run", headers=HEADER).json()["plans"][0]
    assert analysis["action"] == "analysis" and analysis["proposed_paise"] is None and "id" not in analysis
    assert client.put(root + "/settings", headers=HEADER, json={**initial, "mode": "restricted_automatic",
                       "eligible_campaigns": [campaign]}).status_code == 200
    restricted = client.post(root + "/run", headers=HEADER).json()["plans"][0]
    assert restricted["confidence"] == "high" and restricted["decision"] == "simulated"
    assert restricted["approval_required"] is False


def test_imported_target_respects_attribution_window_and_missing_costs(service):
    client = service(Mode.MANUAL, real_provider=True)
    today = datetime.now(IST).date()
    mature_day = today - timedelta(days=18)
    root = "/api/v1/autopilot"
    columns = "Date,Campaign ID,Ad Group Name,Product Targeting Expression,Clicks,Impressions,Spend"
    for window, clicks in ((14, 250), (7, 50)):
        source = (f"{columns},{window} Day Total Orders (#),{window} Day Total Sales\n"
                  f"{mature_day},1234,Discover coffee,asin=B012345678,{clicks},1000,200,3,900\n")
        options = {"kind": "ad_targeting", "ad_type": "SP", "attribution_days": window, "attribution_basis": "click"}
        result = client.post("/api/v1/imports/commit", headers={"X-SellerPilot-Import": "1"},
                             files={"file": ("targeting.csv", source.encode())}, data={"options": json.dumps(options)})
        assert result.status_code == 201 and result.json()["status"] == "committed", result.text
    snapshot = client.get(root).json()
    target = snapshot["targets"][0]
    assert len(snapshot["targets"]) == 1 and snapshot["spent_paise"] is None
    observation = {"bids": [{"day": str(today - timedelta(days=20)), "bid": 450}], "multiplier_bps": 12_000}
    assert client.put(root + "/observation/" + target["id"], headers=HEADER, json=observation).status_code == 200
    config = {**snapshot["state"]["configuration"], "eligible_campaigns": [target["campaign"]]}
    assert client.put(root + "/settings", headers=HEADER, json=config).status_code == 200
    plan = client.post(root + "/run", headers=HEADER).json()["plans"][0]
    assert plan["evidence"]["clicks"] == 50 and plan["evidence"]["conversions"] == 3
    assert plan["current_paise"] == 450 and plan["action"] == "hold"
    assert "Reliable product costs" in plan["reason"]

