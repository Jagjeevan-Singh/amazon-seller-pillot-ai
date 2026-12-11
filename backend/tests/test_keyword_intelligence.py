from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
import json

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest

from sellerpilot.config import IST, Mode, Settings
from sellerpilot.domain.keywords import analyze, long_tail
from sellerpilot.local_embeddings import embeddings
from local_application import create_app
from sellerpilot.profit_api import Window


TODAY = datetime.now(IST).date()
MATURE = TODAY - timedelta(days=16)
KEY = "/api/v1/keyword-intelligence"
HEADERS = {"X-SellerPilot-Keywords": "1"}
ASIN = "B012345678"
COMPETITOR = "B098765432"


def test_local_language_analysis_uses_boundaries_and_no_generated_measurements():
    terms = {"bold brew coffee": None, "coffee recipe": None, "instant coffee": None, "iced coffee pack": None}
    result = analyze(terms, "coffee freeze dried", ["bold brew"], "instant coffee, iced coffee")
    assert result["bold brew coffee"]["branded"]
    assert result["coffee recipe"]["intent"] == "Informational"
    assert result["instant coffee"]["listing_coverage"] == "Exact phrase"
    assert result["iced coffee pack"]["listing_coverage"] == "Missing"
    assert "freeze dried instant coffee" in long_tail(terms, "coffee", ["freeze dried"])


def test_cloud_model_references_are_never_contacted(monkeypatch):
    import sellerpilot.local_embeddings as adapter
    def forbidden(*args, **kwargs):
        pytest.fail("Embedding adapter contacted an unsafe name")
    monkeypatch.setattr(adapter, "build_opener", forbidden)
    for model in ("test:cloud", "remote/model", ""):
        assert embeddings(Settings(embedding_model=model), ["coffee"]) is None


@pytest.fixture
def clients(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'keywords.db').as_posix()}"
    monkeypatch.setenv("SELLERPILOT_DATABASE_URL", url)
    command.upgrade(Config(str(Path(__file__).resolve().parents[1] / "alembic.ini")), "head")
    def app(mode=Mode.MANUAL):
        return TestClient(create_app(Settings(database_url=url, mode=mode, requests_per_minute=1000)))
    return app


def upload(client, kind, content):
    options = {"kind": kind, "ad_type": "SP", "attribution_days": 7, "attribution_basis": "click"}
    response = client.post("/api/v1/imports/commit", headers={"X-SellerPilot-Import": "1"},
                           files={"file": (kind + ".csv", content.encode())}, data={"options": json.dumps(options)})
    assert response.status_code == 201 and response.json()["status"] == "committed", response.text
    return response.json()["id"]


def setup_product(client):
    upload(client, "ad_products", f"Date,Campaign ID,Ad Group ID,Advertised SKU,Advertised ASIN,Clicks\n{MATURE},1234,5678,COFFEE,{ASIN},33\n")
    item = client.get(KEY).json()["catalog"][0]
    assert item["asin"] == ASIN
    response = client.put(KEY + "/product/" + str(item["id"]), headers=HEADERS,
                          json={"description": "Coffee instant and roast", "listing": "Instant coffee",
                                "brands": ["bold brew"], "attributes": ["freeze dried"]})
    assert response.status_code == 200
    return item["id"]


def scope(sku=None):
    return {"sku_id": sku, "start": str(MATURE - timedelta(days=8)), "end": str(TODAY)}


def test_authorized_sources_scope_maturity_volume_and_catalog_grain(clients):
    client = clients()
    sku = setup_product(client)
    terms = f"Date,Campaign ID,Ad Group ID,Customer Search Term,Clicks,Spend,7 Day Total Orders (#)\n{MATURE},1234,5678,instant coffee,33,33,11\n{TODAY},1234,5678,instant coffee,12,24,3\n"
    ads_job = upload(client, "sp_search_terms", terms)
    upload(client, "search_query_performance", f"Date,ASIN,Search Query,Search Query Volume,ASIN Clicks\n{MATURE},{ASIN},instant coffee,1500,7\n")
    upload(client, "search_catalog_performance", f"Date,ASIN,Impressions,Clicks\n{MATURE},{ASIN},9910,94\n")
    upload(client, "keyword_recommendations", f"Date,ASIN,Keyword,Suggested Bid\n{MATURE},{ASIN},dark roast coffee,4.50\n")
    result = client.post(KEY + "/research", headers=HEADERS, json=scope(sku)).json()
    row = next(r for r in result["rows"] if r["term"] == "instant coffee")
    assert row["orders"]["value"] == 11 and row["orders"]["references"] == [[ads_job, 2]]
    assert row["volume"]["value"] == 1500 and row["volume"]["source"] == "Search Query Performance"
    assert row["cvr"]["value"] is not None and row["listing_coverage"]["value"] == "Exact phrase"
    assert len(result["catalog_performance"]) == 1
    assert result["catalog_performance"][0]["value"]["impressions"] == 9910
    suggested = next(r for r in result["rows"] if r["term"] == "dark roast coffee")
    assert float(suggested["suggested_bid"]["value"]) == 4.5 and suggested["volume"]["value"] is None
    idea = next(r for r in result["rows"] if r["generated_from"])
    assert idea["volume"]["value"] is None and idea["orders"]["value"] is None


def test_reverse_requires_exact_association_and_suppresses_unknowns(clients):
    client = clients()
    sku = setup_product(client)
    upload(client, "brand_analytics", f"Date,Search Query,ASIN,Search Frequency Rank\n{MATURE},premium coffee,{COMPETITOR},222\n")
    upload(client, "search_query_performance", f"Date,Search Query,ASIN,Search Query Volume\n{MATURE},premium coffee,{ASIN},800\n")
    upload(client, "research_catalog", f"Date,ASIN,Item Name,Brand\n{MATURE},{COMPETITOR},Other Roast,Other Brand\n")
    upload(client, "ad_targeting", f"Date,Campaign ID,Ad Group ID,Targeting,Clicks\n{MATURE},1234,5678,asin={COMPETITOR},8\n")
    params = scope(sku)
    result = client.get(KEY + "/reverse/" + COMPETITOR, params=params).json()
    assert result["catalog"]["value"]["title"] == "Other Roast"
    assert result["associations"][0]["term"] == "premium coffee"
    assert result["associations"][0]["evidence"]["value"]["volume"] is None
    assert result["listing_gaps"] == ["premium coffee"] and len(result["own_targeting"]) == 1
    unknown = client.get(KEY + "/reverse/B000000000", params=params).json()
    assert unknown["catalog"]["value"] is None and unknown["listing_gaps"] == []


def test_saved_collections_harvest_gate_and_import_rollback(clients, monkeypatch):
    import sellerpilot.keyword_api as api
    client = clients()
    sku = setup_product(client)
    job = upload(client, "sp_search_terms", f"Date,Campaign ID,Ad Group ID,Search Term,Clicks,Spend,7 Day Total Orders (#)\n{MATURE},1234,5678,instant coffee,100,100,20\n")
    payload = {"terms": ["Instant Coffee"], "scope": scope(sku)}
    assert client.post(KEY + "/bulk", headers=HEADERS, json={**payload, "action": "approve"}).status_code == 409
    assert client.post(KEY + "/bulk", headers=HEADERS, json={**payload, "action": "list", "value": "Launch"}).status_code == 200
    assert client.get(KEY).json()["items"]["instant coffee"]["lists"] == ["Launch"]
    monkeypatch.setattr(api, "profit_signals", lambda *args: ({sku: Decimal(80)}, Window(start=MATURE, end=MATURE)))
    assert client.post(KEY + "/bulk", headers=HEADERS, json={**payload, "action": "approve"}).status_code == 200
    handoff = client.get(KEY + f"/handoffs/{sku}").json()
    assert handoff[0]["term"] == "instant coffee"
    assert clients(Mode.DEMO).get(KEY).json()["items"] == {}
    assert client.post(f"/api/v1/imports/{job}/rollback", headers={"X-SellerPilot-Import": "1"}).status_code == 200
    assert client.get(KEY + f"/handoffs/{sku}").json() == []
