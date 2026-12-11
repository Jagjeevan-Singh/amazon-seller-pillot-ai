from datetime import datetime, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient
import pytest

from sellerpilot import schema as db
from sellerpilot.config import IST, Mode, Settings
from sellerpilot.db import open_engine
from sellerpilot.domain.operations import PriceScenario, StockPolicy, forecast, price_evaluation
from sellerpilot.domain.profit import Component, CostProfile, CostRule, Observation
from sellerpilot.import_repository import ImportRepository
from local_application import create_app
from sellerpilot.profit_repository import ProfitRepository
from sellerpilot.report_parser import ImportOptions, analyze

OPS = "/api/v1/operations"
HEADER = {"X-SellerPilot-Operations": "1"}
TODAY = datetime.now(IST).date()
D = Decimal


def observation(days=28):
    return Observation(days=days, orders=D(28), units=D(28), ad_spend=D(280), revenue=D(5600))


def costs(**changes):
    components = {component: CostRule(method="per_unit", amount=0) for component in Component
                  if component is not Component.OVERHEAD}
    components[Component.MANUFACTURING] = CostRule(method="per_unit", amount=100)
    components[Component.REFERRAL] = CostRule(method="percent_sales", amount=10)
    return CostProfile(revenue_basis="gross", sales_tax_basis="exclusive", sales_gst_rate_pct=18,
                       target_margin_pct=20, costs=components, **changes)


def test_inventory_forecast_preserves_unknown_and_excludes_known_stockouts():
    days = {TODAY - timedelta(days=i): 10 + i % 3 for i in range(1, 29)}
    snaps = {TODAY: {"available": 22, "inbound": None}, TODAY - timedelta(days=1): {"available": 0}}
    report = forecast(days, snaps, TODAY, StockPolicy())
    assert report["forecast_days"] == 27
    assert report["inventory_risk"] == "recovering"
    assert report["velocity"] > 10
    assert report["safety_stock"] > 0
    assert report["replenishment"] is None
    snaps[TODAY]["inbound"] = 0
    assert forecast(days, snaps, TODAY, StockPolicy())["replenishment"] > 0
    gaps = {day: units for day, units in days.items() if day < TODAY - timedelta(days=7)}
    assert forecast(gaps, snaps, TODAY, StockPolicy())["velocity"] is None
    days[TODAY - timedelta(days=9)] = None
    assert forecast(days, snaps, TODAY, StockPolicy())["velocity"] is None


def test_stock_protection_handles_excess_and_stale_snapshots():
    days = {TODAY - timedelta(days=i): 10 for i in range(1, 29)}
    snaps = {TODAY: {"available": 700, "inbound": 0}}
    high = forecast(days, snaps, TODAY, StockPolicy())
    assert high["reorder_point"] == 140 and high["coverage_days"] == 70
    assert high["inventory_risk"] == "excess" and high["replenishment"] == 0
    low = forecast(days, {TODAY: {"available": 30, "inbound": 1}}, TODAY, StockPolicy())
    assert low["inventory_risk"] == "critical"
    stale = forecast(days, {TODAY - timedelta(days=8): {"available": 3}}, TODAY, StockPolicy())
    assert stale["coverage_days"] is None and stale["inventory_risk"] == "unavailable"


def test_price_floor_uses_exact_tax_and_margin_basis():
    p = PriceScenario(price=D("157.14"), target_margin=D(20), price_basis="exclusive")
    result = price_evaluation(p, observation(), costs())
    assert result["minimum_price"] == D("157.15") and not result["qualified"]
    assert price_evaluation(p.model_copy(update={"price": D("157.15")}), observation(), costs())["qualified"]
    incl = price_evaluation(p.model_copy(update={"price_basis": "inclusive"}), observation(), costs())
    assert incl["minimum_price"] == D("185.43")
    profile = costs()
    profile.costs[Component.REFERRAL] = CostRule(method="percent_sales", amount=95)
    assert price_evaluation(p, observation(), profile)["minimum_price"] is None
    profile = costs()
    del profile.costs[Component.PACKAGING]
    assert price_evaluation(p, observation(), profile)["minimum_price"] is None


def test_pricing_requires_forward_costs_and_explicit_ad_cost_when_unavailable():
    p = PriceScenario(price=D(200), price_basis="exclusive")
    no_ads = observation().model_copy(update={"ad_spend": None})
    assert "ad cost" in price_evaluation(p, no_ads, costs())["reason"]
    explicit = p.model_copy(update={"ad_cost_per_unit": D(0)})
    assert price_evaluation(explicit, no_ads, costs())["qualified"]
    profile = costs()
    profile.costs[Component.REFERRAL] = CostRule(method="settlement", component_name="Referral fee")
    assert "forward cost" in price_evaluation(explicit, no_ads, profile)["reason"]


@pytest.fixture
def local(tmp_path):
    url = f"sqlite:///{(tmp_path / 'operations.db').as_posix()}"
    cfg = Settings(database_url=url, mode=Mode.MANUAL)
    engine = open_engine(url)
    db.metadata.create_all(engine)
    repo = ImportRepository(engine, Mode.MANUAL)
    with TestClient(create_app(cfg)) as client:
        yield client, cfg, engine, repo
    engine.dispose()


def imported(repo, kind, content):
    options = ImportOptions(kind=kind)
    base = content.encode()
    parsed = analyze(kind + ".csv", base, options)
    return repo.commit(kind + ".csv", base, options, parsed)


def test_manual_inventory_history_policy_and_dataset_scope(local):
    client, cfg, _, repo = local
    snapshots = "Date,SKU,Available,Reserved,Inbound\n" + f"{TODAY},OWN-X,54,7,10\n"
    imported(repo, "inventory", snapshots)
    units = "".join(f"{TODAY - timedelta(days=i)},OWN-X,1000,10,10\n" for i in range(1, 29))
    imported(repo, "sales_traffic", "Date,SKU,Total Sales,Orders,Units\n" + units)
    item = client.get(OPS + "/inventory").json()["products"][0]
    assert item["stock"]["reserved"] == 7 and item["stock"]["inbound"] == 10
    assert item["coverage_days"] == 5.4 and item["inventory_risk"] == "critical"
    assert client.put(OPS + f"/inventory/{item['id']}", headers=HEADER, json={"lead_days": 5}).status_code == 200
    assert client.get(OPS + "/inventory").json()["products"][0]["reorder_point"] == 50
    assert client.get(OPS + "/alerts").json()["alerts"][0]["path"] == "/inventory"
    with TestClient(create_app(cfg.model_copy(update={"mode": Mode.DEMO}))) as demo:
        assert demo.get(OPS + "/inventory").json()["products"] == []


def test_price_approval_rechecks_observed_quotes_and_is_idempotent(local):
    client, cfg, engine, repo = local
    prior = TODAY - timedelta(days=1)
    lines = f"Date,SKU,Price,Offer Basis,Tax Basis,Evidence\n{prior},OWN-X,190,item,exclusive,Operator quote A\n"
    imported(repo, "price_observations", lines)
    units = "".join(f"{TODAY - timedelta(days=i)},OWN-X,1000,4,5\n" for i in range(1, 29))
    imported(repo, "sales_traffic", "Date,SKU,Total Sales,Orders,Units\n" + units)
    price_data = client.get(OPS + "/pricing").json()
    sku = price_data["products"][0]["sku_id"]
    ProfitRepository(engine, cfg).save(sku, TODAY - timedelta(days=50), costs(confirm_no_ads=True))
    path = OPS + f"/pricing/{sku}/"
    params = {"price": "200", "price_basis": "exclusive", "target_margin": "20", "ad_cost_per_unit": "10"}
    preview = client.post(path + "preview", headers=HEADER, json=params).json()
    assert preview["minimum_price"] == "157.15" and preview["can_approve"]
    approve = {"scenario": params, "token": preview["token"], "approved": True}
    assert client.post(path + "approve", headers=HEADER, json={**approve, "approved": False}).status_code == 422
    newer = lines.splitlines()[0] + f"\n{TODAY},OWN-X,198,item,exclusive,Operator quote B\n"
    imported(repo, "price_observations", newer)
    assert client.post(path + "approve", headers=HEADER, json=approve).status_code == 409
    current = client.post(path + "preview", headers=HEADER, json=params).json()
    response = client.post(path + "approve", headers=HEADER, json={**approve, "token": current["token"]})
    assert response.status_code == 200, response.text
    assert response.json()["amazon"] == "unconnected"
    assert client.post(path + "approve", headers=HEADER, json={**approve, "token": current["token"]}).json() == response.json()
    assert len(client.get(OPS + "/pricing").json()["approvals"]) == 1


def test_competitor_watch_requires_evidence_and_honors_rollback(local):
    client, _, _, repo = local
    watch = {"asin": "B010ABC123", "label": "Observed coffee"}
    assert client.put(OPS + "/competitors", headers=HEADER, json=watch).status_code == 200
    expected = client.get(OPS + "/competitors").json()["competitors"]
    assert len(expected) == 1 and expected[0]["price_history"] == [] and expected[0]["catalog"] == []
    prices = f"Date,ASIN,Price,Offer Basis,Tax Basis,Evidence\n{TODAY},B010ABC123,99,item,inclusive,Authorized quote\n"
    data = imported(repo, "price_observations", prices)
    imported(repo, "research_catalog", f"Date,ASIN,Title,Brand,Category\n{TODAY},B010ABC123,Competitor pack,Example brand,Coffee\n")
    record = client.get(OPS + "/competitors").json()["competitors"][0]
    assert record["price_history"][0]["price"] == "99.0000" and record["catalog"][0]["title"] == "Competitor pack"
    repo.rollback(data["id"])
    assert client.get(OPS + "/competitors").json()["competitors"][0]["price_history"] == []
    assert client.put(OPS + "/competitors", headers=HEADER, json={**watch, "enabled": False}).status_code == 200
    assert client.get(OPS + "/competitors").json()["competitors"] == []
