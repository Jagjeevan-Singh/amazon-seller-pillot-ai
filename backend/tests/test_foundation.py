from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from sellerpilot.config import IST, Mode, Settings
from sellerpilot.db import open_engine
from sellerpilot.domain.metrics import Fact, summarize
from sellerpilot.domain.safety import BidPolicy, BidProposal, bid_violations
from local_application import create_app
from sellerpilot.repository import DemoCampaignRepository
from sellerpilot.seed import seed


@pytest.fixture
def demo_settings(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'store.db').as_posix()}"
    monkeypatch.setenv("SELLERPILOT_DATABASE_URL", url)
    settings = Settings(database_url=url, mode=Mode.DEMO, attribution_days=7, enable_jobs=False)
    command.upgrade(Config(str(Path(__file__).resolve().parents[1] / "alembic.ini")), "head")
    engine = open_engine(url)
    repo = DemoCampaignRepository(engine)
    today = datetime.now(IST).date()
    seed(repo, 7, today)
    seed(repo, 7, today)
    assert len(repo.daily_rows(today, today, 7)) == 5
    assert repo.daily_rows(today, today, 14) == []
    engine.dispose()
    return settings


def test_metrics_use_weighted_totals_and_decimal():
    result = summarize([Fact(99, 200, 150, 2, 1), Fact(1, 800, 50, 1, 1)])
    assert result.spend == Decimal("1.00")
    assert result.acos_pct == Decimal("10.00")
    assert result.ctr_pct == Decimal("1.50")
    assert summarize([]).roas is None


def test_health_and_overview(demo_settings):
    with TestClient(create_app(demo_settings)) as client:
        assert client.get("/health/live").json() == {"status": "ok"}
        assert client.get("/health/ready").json()["database"] == "sqlite"
        result = client.get("/api/v1/overview?days=7")
        assert result.headers["X-Request-ID"]
        data = result.json()
        assert data["mode"] == "demo"
        assert data["currency"] == "INR"
        assert data["timezone"] == "Asia/Kolkata"
        assert (date.fromisoformat(data["end"]) - date.fromisoformat(data["start"])).days == 6
        assert len(data["series"]) == 7
        assert len(data["campaigns"]) == 5
        assert Decimal(data["metrics"]["spend"]) == sum(
            Decimal(day["metrics"]["spend"]) for day in data["series"]
        )
        assert client.get("/api/v1/overview?days=0").status_code == 422


@pytest.mark.parametrize("mode", [Mode.MANUAL, Mode.SANDBOX, Mode.PRODUCTION])
def test_demo_isolated_from_other_modes(demo_settings, mode):
    with TestClient(create_app(demo_settings.model_copy(update={"mode": mode}))) as client:
        data = client.get("/api/v1/overview").json()
        assert data["mode"] == mode.value
        assert data["campaigns"] == []
        statuses = client.get("/api/v1/integrations").json()["capabilities"]
        assert all(item["status"] != "available" for item in statuses)
        dashboard = client.get("/api/v1/dashboard").json()
        assert dashboard["current"]["mode"] == mode
        assert dashboard["business"] is None
        assert dashboard["previous"] is None
        assert dashboard["latest_fact_day"] is None
        assert dashboard["last_sync_at"] is None
        assert dashboard["inventory"] == []


def test_dashboard_comparison_and_demo_business_reconcile(demo_settings):
    with TestClient(create_app(demo_settings)) as client:
        response = client.get("/api/v1/dashboard?days=90")
        assert response.status_code == 200
        result = response.json()
        current, previous = result["current"], result["previous"]
        assert len(current["series"]) == len(previous["series"]) == 90
        assert len(result["inventory"]) == 4
        assert result["latest_fact_day"] == current["end"]
        assert result["last_sync_at"] is None
        assert date.fromisoformat(current["start"]) - date.fromisoformat(previous["end"]) == timedelta(days=1)
        business = result["business"]
        assert Decimal(business["total_sales"]) == sum(Decimal(product["revenue"]) for product in business["products"])
        assert Decimal(business["contribution_profit"]) == sum(Decimal(day["contribution_profit"]) for day in business["series"])
        assert business["orders"] == sum(product["orders"] for product in business["products"])
        assert Decimal(current["metrics"]["cpc"]) > 0
        assert Decimal(current["metrics"]["cvr_pct"]) > 0


def test_dashboard_validates_dates_and_withholds_incomplete_comparison(demo_settings):
    with TestClient(create_app(demo_settings)) as client:
        assert client.get("/api/v1/dashboard?start=2020-01-01").status_code == 422
        assert client.get("/api/v1/dashboard?start=2020-02-01&end=2020-01-01").status_code == 422
        assert client.get("/api/v1/dashboard?start=2020-01-01&end=2020-04-01").status_code == 422
        assert client.get("/api/v1/dashboard?days=0").status_code == 422
        today = datetime.now(IST).date()
        earliest = today - timedelta(days=179)
        empty = client.get("/api/v1/dashboard", params={"start": "2020-01-01", "end": "2020-01-02"}).json()
        assert empty["business"] is None
        assert empty["current"]["series"] == []
        custom = client.get("/api/v1/dashboard", params={"start": earliest, "end": earliest + timedelta(days=2)}).json()
        assert len(custom["current"]["series"]) == 3
        assert custom["previous"] is None
        assert custom["previous_business"] is None


def test_readiness_requires_migration_and_rate_limit(tmp_path):
    settings = Settings(database_url=f"sqlite:///{(tmp_path / 'empty.db').as_posix()}", requests_per_minute=1)
    with TestClient(create_app(settings)) as client:
        assert client.get("/health/ready").status_code == 503
        assert client.get("/api/v1/integrations").status_code == 200
        blocked = client.get("/api/v1/integrations")
        assert blocked.status_code == 429
        assert blocked.headers["Retry-After"] == "60"
        assert client.get("/health/live").status_code == 200


def test_deterministic_bid_gate():
    policy = BidPolicy(100, 1000, 20)
    assert bid_violations(BidProposal(500, 600, True), policy, Mode.DEMO) == ()
    assert bid_violations(BidProposal(500, 900, False), policy, Mode.PRODUCTION) == (
        "execution_disabled", "operator_approval_required", "change_exceeds_limit"
    )
