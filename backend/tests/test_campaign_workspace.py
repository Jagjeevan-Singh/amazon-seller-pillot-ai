from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
import json

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from sqlalchemy.orm import Session

from sellerpilot.autopilot import create_autopilot_router
from sellerpilot.campaign_api import create_campaign_router
from sellerpilot.config import IST, Mode, Settings
from sellerpilot.db import open_engine
from sellerpilot.domain.campaigns import BudgetEdit, LaunchRequest, build_launch
from sellerpilot.domain.metrics import summarize
from sellerpilot.import_repository import locked_account
from local_application import create_app
from sellerpilot.planning_export import render_sp_workbook


ROOT = "/api/v1/campaign-workspace"
HEADER = {"X-SellerPilot-Campaigns": "1"}
TODAY = datetime.now(IST).date()
SKU = {"id": 1, "asin": "B012345678", "sku": "COFFEE-100", "max_cpc_paise": 450, "stock": 80, "target_margin_pct": "18"}


def launch(**extra):
    return LaunchRequest(**({"asin": SKU["asin"], "sku": SKU["sku"], "objective": "launch", "category": "Coffee",
        "daily_budget": 60_003, "campaign_minimum": 15_000, "bid_ceiling": 500, "target_margin_pct": "15",
        "start": TODAY + timedelta(days=2), "strategies": {"discovery", "exact", "defense"},
        "keywords": ["instant coffee", "Instant Coffee"], "brand_terms": ["bold brew coffee"]} | extra))


def make(request=None, product=None, names=None, existing=None):
    return build_launch(request or launch(), product or SKU, TODAY, names or set(), existing or set(), 80_000, False)


def test_launch_allocates_every_paisa_and_builds_parent_child_rows():
    plan = make()
    assert sum(x["daily_paise"] for x in plan["campaigns"]) == 60_003
    assert not plan["blockers"] and plan["warnings"]
    campaigns = [row for row in plan["rows"] if row["entity"] == "Campaign"]
    assert all(row["state"] == "paused" for row in campaigns)
    assert {row["targeting type"] for row in campaigns} == {"auto", "manual"}
    assert len({row["campaign id"] for row in campaigns}) == 3
    assert sum(row["entity"] == "Keyword" for row in plan["rows"]) == 2
    assert all(row["bid"] <= 450 for row in plan["rows"] if "bid" in row)


@pytest.mark.parametrize("settings, error", [
    ({"daily_budget": 30_000}, "minimum"),
    ({"negative_terms": ["instant"]}, "conflicts"),
    ({"competitor_asins": {"B012345678"}}, "competitor"),
    ({"strategies": {"retargeting"}}, "Retargeting"),
    ({"strategies": {"category"}}, "identifiers"),
])
def test_launch_validates_all_strategy_prerequisites(settings, error):
    with pytest.raises(ValueError, match=error):
        make(launch(**settings))


def test_launch_product_targets_and_missing_economics():
    request = launch(strategies={"competitor", "category", "launch"}, category_id="12345",
                     competitor_asins={"B098765432"}, launch_terms=["premium freeze dried"])
    plan = make(request)
    assert {row["product targeting expression"] for row in plan["rows"] if row["entity"] == "Product Targeting"} == {
        'asin="B098765432"', 'asin-category="12345"'}
    blocked = make(request, product=SKU | {"max_cpc_paise": None, "stock": 0})
    assert len(blocked["blockers"]) == 2
    with pytest.raises(ValueError, match="duplicates"):
        make(existing={("instant coffee", "exact")})


def workbook(rows, *, skip=None):
    wb = Workbook()
    sheet = wb.active
    sheet.title = "Sponsored Products Campaigns"
    columns = sorted(set().union(*(row.keys() for row in rows)) - {skip})
    sheet.append([name.title() for name in columns])
    sheet.append(["Example to replace"])
    output = BytesIO()
    wb.save(output)
    return output.getvalue()


def test_template_requires_exact_fields_and_preserves_cell_types():
    plan = make()
    with pytest.raises(ValueError, match="headers"):
        render_sp_workbook(workbook(plan["rows"], skip="daily budget"), plan["rows"])
    sheet = load_workbook(BytesIO(render_sp_workbook(workbook(plan["rows"]), plan["rows"]))).active
    headers = [cell.value.casefold() for cell in sheet[1]]
    assert sheet.cell(2, headers.index("daily budget") + 1).value == plan["rows"][0]["daily budget"] / 100
    assert sheet.max_row - 1 == len(plan["rows"])
    reference = sheet.cell(2, headers.index("campaign id") + 1)
    assert reference.data_type == "s" and "BB IN" in reference.value


def test_product_target_export_requires_an_account_example():
    plan = make(launch(strategies={"category"}, category_id="12345", daily_budget=30_000))
    template = workbook(plan["rows"])
    with pytest.raises(ValueError, match="expression type"):
        render_sp_workbook(template, plan["rows"], verify_target_examples=True)
    sample = load_workbook(BytesIO(template))
    sheet = sample.active
    column = next(cell.column for cell in sheet[1] if cell.value.casefold() == "product targeting expression")
    sheet.cell(2, column, 'asin-category="987"')
    buffer = BytesIO()
    sample.save(buffer)
    result = load_workbook(BytesIO(render_sp_workbook(buffer.getvalue(), plan["rows"], verify_target_examples=True))).active
    assert result.cell(result.max_row, column).value == 'asin-category="12345"'


class FixtureProvider:
    def load(self, session, account, start, end, today):
        empty = summarize([]).model_dump(mode="json")
        group = {"id": 7, "name": "Coffee", "external_id": "7210", "status": "enabled", "products": [],
                 "targets": [
                     {"id": 8, "kind": "keyword", "name": "dark espresso", "match": "broad", "status": "enabled",
                      "external_id": "9100", "bid_paise": 400, "metrics": empty},
                     {"id": 9, "kind": "negative", "name": "coffee pods", "match": "negative exact", "status": "enabled",
                      "external_id": "9200", "bid_paise": None, "metrics": empty},
                 ]}
        base = {"metrics": empty, "prior": empty, "external_id": "123456789012345678",
                "name": "Coffee discovery", "id": 5, "daily_paise": 30_000, "ad_type": "SP", "sku_ids": [1],
                "status": "enabled", "groups": [group], "sku_contribution": None}
        return {"campaigns": [base], "catalog": [SKU], "snapshot": {}, "start": start, "end": end}


@pytest.fixture
def clients(tmp_path, monkeypatch):
    from sellerpilot.recommendation_api import create_recommendation_router

    url = f"sqlite:///{(tmp_path / 'campaigns.db').as_posix()}"
    monkeypatch.setenv("SELLERPILOT_DATABASE_URL", url)
    command.upgrade(Config(str(Path(__file__).resolve().parents[1] / "alembic.ini")), "head")
    engine = open_engine(url)
    def connect(mode, real=False):
        if mode in {Mode.MANUAL, Mode.DEMO}:
            with Session(engine) as session, session.begin():
                locked_account(session, mode)
        app = FastAPI()
        settings = Settings(database_url=url, mode=mode)
        if real:
            return TestClient(create_app(settings))
        app.include_router(create_autopilot_router(engine, settings))
        actions = {}
        app.include_router(create_campaign_router(engine, settings, FixtureProvider(), actions=actions))
        app.include_router(create_recommendation_router(engine, settings, actions))
        return TestClient(app)
    yield connect
    engine.dispose()


def save_launch(client):
    form = launch().model_dump(mode="json")
    response = client.post(ROOT + "/launch/save", headers=HEADER, json=form)
    assert response.status_code == 200, response.text
    proposal = response.json()
    assert client.post(ROOT + "/launch/save", headers=HEADER, json=form).json()["id"] == proposal["id"]
    return proposal


def test_demo_requires_approval_and_creates_simulated_campaigns(clients):
    demo = clients(Mode.DEMO)
    manual = clients(Mode.MANUAL)
    draft = save_launch(demo)
    path = ROOT + f'/proposals/{draft["id"]}'
    assert demo.post(path + "/simulate", headers=HEADER).status_code == 409
    assert manual.post(path + "/approve", headers=HEADER).status_code == 404
    assert demo.post(path + "/approve", headers=HEADER).json()["status"] == "approved"
    assert demo.post(path + "/simulate", headers=HEADER).json()["status"] == "simulated"
    state = demo.get(ROOT).json()
    assert len([c for c in state["campaigns"] if c.get("simulated")]) == 3
    assert all(c["status"] == "paused" for c in state["campaigns"] if c.get("simulated"))
    assert state["history"][0]["amazon_confirmation"] is None


def test_centre_simulates_once_through_native_campaign_workflow(clients):
    demo = clients(Mode.DEMO)
    draft = save_launch(demo)
    centre = "/api/v1/recommendation-centre"
    headers = {"X-SellerPilot-Recommendations": "1"}
    response = demo.get(centre)
    assert response.status_code == 200, response.text
    key = f"proposal:{draft['id']}"
    item = next(item for item in response.json()["items"] if item["key"] == key)
    ref = {name: item[name] for name in ("key", "revision", "fingerprint")}
    assert demo.post(centre + "/review", headers=headers, json={"items": [ref], "action": "approve"}).status_code == 200
    assert demo.get(ROOT).json()["history"][0]["status"] == "pending"
    plan = demo.post(centre + "/plan", headers=headers, json={"keys": [key]}).json()
    payload = {"keys": [key], "token": plan["token"]}
    response = demo.post(centre + "/execute", headers=headers, json=payload)
    assert response.json()["results"][0]["result"] == "simulated", response.text
    assert demo.post(centre + "/execute", headers=headers, json=payload).json() == response.json()
    history = demo.get(ROOT).json()["history"]
    assert len(history) == 1 and history[0]["amazon_confirmation"] is None


def test_manual_export_has_no_amazon_confirmation_and_only_once(clients):
    client = clients(Mode.MANUAL)
    draft = save_launch(client)
    path = ROOT + f'/proposals/{draft["id"]}'
    file_path = ROOT + f'/file/{draft["id"]}'
    files = {"template": ("account-template.xlsx", workbook(draft["rows"]))}
    assert client.post(file_path, headers=HEADER, files=files).status_code == 409
    assert client.post(file_path + "?validate=true", headers=HEADER, files=files).json()["valid"]
    assert client.post(path + "/approve", headers=HEADER).status_code == 200
    assert client.post(path + "/simulate", headers=HEADER).status_code == 409
    export = client.post(file_path, headers=HEADER, files=files)
    assert export.status_code == 200 and len(export.headers["X-Workbook-SHA256"]) == 64
    assert client.get(ROOT).json()["history"][0]["status"] == "exported"
    assert client.get(ROOT).json()["history"][0]["amazon_confirmation"] is None
    assert client.get(path + "/observations").json()["observed"] == []
    assert client.post(file_path, headers=HEADER, files=files).status_code == 409
    assert client.post(ROOT + "/launch/preview", headers=HEADER,
        json=launch(daily_budget=65_000).model_dump(mode="json")).status_code == 422


def test_bulk_edit_bounds_scope_pause_and_capability_guards(clients):
    demo = clients(Mode.DEMO)
    bulk = demo.post(ROOT + "/edit/save", headers=HEADER, json={"campaigns": [5], "operation": "pause"}).json()
    assert bulk["rows"][0]["state"] == "paused"
    assert demo.post(ROOT + "/edit/preview", headers=HEADER, json={
        "campaigns": [5], "operation": "budget", "value_paise": 100_000}).json()["blockers"]
    bid = demo.post(ROOT + "/edit/preview", headers=HEADER, json={
        "campaigns": [5], "operation": "bid", "value_paise": 370, "entity_id": 8, "entity_kind": "keyword"}).json()
    assert not bid["blockers"] and bid["rows"][0]["keyword id"] == "9100"
    exclusion = demo.post(ROOT + "/edit/preview", headers=HEADER, json={
        "campaigns": [5], "operation": "archive_negative", "entity_id": 9, "entity_kind": "negative"}).json()
    assert not exclusion["blockers"] and exclusion["rows"][0]["state"] == "archived"
    assert demo.post(ROOT + f'/proposals/{bulk["id"]}/approve', headers=HEADER).status_code == 200
    assert demo.post(ROOT + f'/proposals/{bulk["id"]}/simulate', headers=HEADER).status_code == 200
    activation = demo.post(ROOT + "/edit/save", headers=HEADER, json={"campaigns": [5], "operation": "activate",
                                 "existing_daily_paise": 0, "account_limit_paise": 60_000}).json()
    assert not activation["blockers"] and activation["rows"][0]["state"] == "enabled"
    assert demo.post("/api/v1/autopilot/control/stop", headers={"X-SellerPilot-Autopilot": "1"}).status_code == 200
    assert demo.post(ROOT + f'/proposals/{activation["id"]}/approve', headers=HEADER).status_code == 409
    sandbox = clients(Mode.SANDBOX)
    assert not sandbox.get(ROOT).json()["capabilities"]["SP"]["drafts"]
    assert sandbox.post(ROOT + "/launch/preview", headers=HEADER, json=launch().model_dump(mode="json")).status_code == 403


def test_manual_hierarchy_preserves_source_grains_and_ignores_operation_intent(clients):
    client = clients(Mode.MANUAL, real=True)
    day = TODAY - timedelta(days=2)
    reports = [
        ("ad_campaigns", f"Date,Campaign ID,Campaign Name,Spend,Impressions,Clicks,7 Day Total Orders (#),7 Day Total Sales\n{day},1234,Owned coffee,100.25,1400,25,3,700\n"),
        ("ad_targeting", f"Date,Campaign ID,Ad Group ID,Keyword,Match Type,Clicks,Spend\n{day},1234,5678,instant coffee,exact,25,100.25\n"),
        ("ad_products", f"Date,Campaign ID,Ad Group ID,Advertised SKU,Advertised ASIN,Spend,Clicks\n{day},1234,5678,COFFEE,B012345678,100.25,25\n"),
        ("ad_bulk", f"Date,Campaign ID,Entity,Operation,State,Daily Budget\n{day},1234,Campaign,,enabled,350\n"
                    f"{day + timedelta(days=1)},1234,Campaign,Update,paused,500\n"),
    ]
    for kind, source in reports:
        response = client.post("/api/v1/imports/commit", headers={"X-SellerPilot-Import": "1"},
            files={"file": (kind + ".csv", source.encode())},
            data={"options": json.dumps({"kind": kind, "ad_type": "SP", "attribution_days": 7, "attribution_basis": "click"})})
        assert response.status_code == 201 and response.json()["status"] == "committed", response.text
    data = client.get(ROOT, params={"start": day.isoformat(), "end": day.isoformat()}).json()
    campaign = data["campaigns"][0]
    assert campaign["status"] == "enabled" and campaign["daily_paise"] == 35_000
    assert campaign["metrics"]["spend"] == "100.25" and campaign["metrics"]["cvr_pct"] == "12.00"
    assert campaign["prior"]["spend"] is None and campaign["groups"][0]["metrics"] is None
    assert campaign["groups"][0]["targets"][0]["metrics"]["clicks"] == 25
    assert campaign["groups"][0]["products"][0]["asin"] == "B012345678"
