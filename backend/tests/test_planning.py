from datetime import date, datetime, timedelta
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

from sellerpilot import schema as db
from sellerpilot.config import IST, Mode, Settings
from sellerpilot.db import open_engine
from sellerpilot.domain.autopilot import Row
from sellerpilot.domain.budget import BudgetSettings, CampaignEvidence, CampaignLimits, budget_plan
from sellerpilot.domain.negation import Destination, NegationSettings, TermEvidence, term_candidates
from sellerpilot.import_repository import locked_account
from local_application import create_app
from sellerpilot.planning_api import create_planning_router
from sellerpilot.planning_export import bulk_workbook
from sellerpilot.planning_provider import PlanningEvidence

TODAY = date(2026, 12, 1)
PATH = "/api/v1/planning"
HEADERS = {"X-SellerPilot-Planning": "1"}


def campaigns(today=TODAY):
    rows = [Row(today - timedelta(days=day), 1200, 100, 20, 11_000 if day in (2, 4, 6) else 10_000, 60_000)
            for day in range(1, 40)]
    budgets = {today - timedelta(days=day): 12_000 if day in (2, 4, 6) else 10_000 for day in range(1, 8)}
    return [CampaignEvidence(1, "Profitable", rows, budgets, 140, 3000, "12345", "SP"),
            CampaignEvidence(2, "Waste", [Row(r.day, 1200, 100, 0, r.spend, 0) for r in rows],
                             budgets, 90, 3000, "56789", "SP")]


def budget_rules(today=TODAY, **kwargs):
    return BudgetSettings(daily_limit=kwargs.pop("daily_limit", 20_000),
                          monthly_target=kwargs.pop("monthly_target", 31 * 20_000), campaigns={
                          1: CampaignLimits(current=10_000, minimum=7000, maximum=12_000, updated_on=today),
                          2: CampaignLimits(current=10_000, minimum=7000, maximum=12_000, updated_on=today,
                                            goal="launch", commitment=9200)}, **kwargs)


def test_scipy_allocation_respects_pacing_reserve_commitment_and_movement():
    result = budget_plan(campaigns(), budget_rules(launch_reserve=9300, monthly_target=620_000), TODAY, 7,
                         20_000, 30, autopilot_limit=19_900)
    assert result["after_paise"] == 19_900
    profitable, waste = result["allocations"]
    assert profitable["proposed"] == 10_600
    assert waste["proposed"] == 9300
    assert result["conditional_monthly_paise"] <= 620_000
    assert profitable["conditional_effect"]["spend_delta_range_paise"][0] == 0


def test_never_funds_increase_without_stock_or_higher_delivery():
    rows = campaigns()
    rows[0].stock = 0
    result = budget_plan(rows, budget_rules(), TODAY, 7, 0, 31)
    assert result["allocations"][0]["proposed"] == 9000
    rows[0].stock = 40
    rows[0].budgets = {key: 10_000 for key in rows[0].budgets}
    no_extra = budget_plan(rows, budget_rules(), TODAY, 7, 0, 31)
    assert no_extra["allocations"][0]["proposed"] <= 10_000
    scoped = budget_plan(campaigns(), budget_rules(), TODAY, 7, 0, 31, eligible={2})
    assert scoped["allocations"][0]["proposed"] == 10_000


def test_infeasible_reserves_and_missing_pacing_return_explanations():
    assert "cannot" in budget_plan(campaigns(), budget_rules(launch_reserve=15_000), TODAY, 7, 0, 31)["error"]
    assert "spend" in budget_plan(campaigns(), budget_rules(), TODAY, 7, None, 31)["error"]
    assert "commitments" in budget_plan(campaigns(), budget_rules(daily_limit=500), TODAY, 7, 0, 31)["error"]


def term(text="printer ink", today=TODAY, group=10, mature_orders=0, clicks=10, siblings=1):
    return TermEvidence(text, 1, group, 8, "Bold Brew instant coffee roast",
                        [Row(today - timedelta(days=day), 100, clicks, mature_orders, clicks * 200, mature_orders * 1200)
                         for day in range(8, 38)], 3000, 60, "12345", str(group), siblings)


GROUPS = {10: {"sku": 8, "campaign": 1, "campaign_key": "12345", "group_key": "10"},
          11: {"sku": 8, "campaign": 2, "campaign_key": "56789", "group_key": "11"}}


def test_negation_exact_phrase_sparse_protection_and_open_attribution():
    e = term()
    config = NegationSettings(irrelevant_phrases=["printer ink"])
    assert term_candidates([e], config, TODAY, 7, GROUPS, {}, set())[0]["match_type"] == "negative phrase"
    # A distinct relevant long-tail observation blocks the broader phrase.
    long_tail = term("printer ink delivery", group=11, clicks=1)
    rows = term_candidates([e, long_tail], config, TODAY, 7, GROUPS, {}, set())
    assert [p["match_type"] for p in rows] == ["negative exact"]
    assert term_candidates([e], NegationSettings(protected=["printer"]), TODAY, 7, GROUPS, {}, set()) == []
    assert not term_candidates([term(clicks=1)], config, TODAY, 7, GROUPS, {}, set())
    e.rows.insert(0, Row(TODAY - timedelta(days=3), 200, 100, 50, 50_000, 100_000))
    assert term_candidates([e], config, TODAY, 7, GROUPS, {}, set())[0]["metrics"]["orders"] == 0
    e.rows.append(Row(TODAY - timedelta(days=70), 200, 100, 1, 100, 100_000))
    assert term_candidates([e], config, TODAY, 7, GROUPS, {}, set())[0]["action"] == "review_efficiency"
    retained = term_candidates([term("authentic mochas with flavored coffee")], NegationSettings(), TODAY, 7, GROUPS, {}, set())
    assert retained[0]["action"] == "review_efficiency"


def test_harvest_same_sku_and_overlap_can_never_authorize_exclusion():
    e = term("strong coffee", mature_orders=3, siblings=2)
    config = NegationSettings(destinations={8: Destination(ad_group=11, bid_paise=100, manual_confirmed=True)})
    found = term_candidates([e], config, TODAY, 7, GROUPS, {}, set())
    assert found[0]["action"] == "harvest"
    assert found[0]["destination_group"] == 11
    duplicate = term_candidates([e], config, TODAY, 7, GROUPS, {11: {"strong coffee"}}, set())[0]
    assert duplicate["action"] == "review_overlap" and not duplicate["approval_required"]
    assert term_candidates([term("b012345678")], config, TODAY, 7, GROUPS, {}, set()) == []


def template():
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sponsored Products Campaigns"
    sheet.append(["Product", "Entity", "Operation", "Campaign ID", "Ad Group ID", "State", "Keyword Text", "Match Type", "Bid"])
    sheet.append(["Example to discard"])
    result = BytesIO()
    workbook.save(result)
    return result.getvalue()


def test_clean_template_preserves_ids_and_disables_formula_cells():
    operation = {"action": "negate", "campaign_key": "00000123", "group_key": "123456789012345678",
                 "keyword": "=not a formula", "match_type": "negative exact"}
    output = bulk_workbook(template(), [(1, operation)])
    sheet = load_workbook(BytesIO(output)).active
    assert sheet.max_row == 2
    assert sheet["D2"].value == "00000123" and sheet["E2"].data_type == "s"
    assert sheet["G2"].data_type == "s" and sheet["B2"].value == "Negative Keyword"
    with pytest.raises(ValueError):
        bulk_workbook(b"not a spreadsheet", [(1, operation)])


class FixtureProvider:
    def load(self, session, account, today, include_terms=True):
        return PlanningEvidence(campaigns(today), [term(today=today)] if include_terms else [],
            GROUPS, {}, {8: {"sku": "COFFEE"}}, 0, 27)


@pytest.fixture
def suites(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'planning.db').as_posix()}"
    monkeypatch.setenv("SELLERPILOT_DATABASE_URL", url)
    command.upgrade(Config(str(Path(__file__).resolve().parents[1] / "alembic.ini")), "head")
    engine = open_engine(url)
    def make(mode, real_provider=False):
        from sellerpilot.autopilot import create_autopilot_router
        server = FastAPI()
        settings = Settings(database_url=url, mode=mode)
        if real_provider:
            return TestClient(create_app(settings))
        if mode == Mode.MANUAL:
            with Session(engine) as session, session.begin():
                account = locked_account(session, mode)
                profile = session.scalar(db.advertising_profiles.insert().values(
                    account_id=account, profile_key="test").returning(db.advertising_profiles.c.id))
                session.execute(db.campaigns.insert().values(id=1, account_id=account, profile_id=profile,
                                                              campaign_key="12345", ad_type="SP"))
        server.include_router(create_autopilot_router(engine, settings))
        server.include_router(create_planning_router(engine, settings, FixtureProvider()))
        return TestClient(server)
    yield make
    engine.dispose()


def set_negation(client, configuration=None):
    config = configuration or NegationSettings(irrelevant_phrases=["printer ink"])
    assert client.put(PATH + "/negation/settings", headers=HEADERS, json=config.model_dump(mode="json")).status_code == 200


def test_local_approval_export_withdrawal_and_isolation(suites):
    manual, demo = suites(Mode.MANUAL), suites(Mode.DEMO)
    set_negation(manual)
    assert manual.post(PATH + "/negation/run").status_code == 403
    data = manual.post(PATH + "/negation/run", headers=HEADERS).json()
    identifier, = data["ids"]
    assert manual.post(PATH + "/negation/run", headers=HEADERS).json()["ids"] == [identifier]
    assert demo.get(PATH + "/recommendations").json() == []
    review = PATH + "/negation/review-file"
    assert manual.post(review, headers=HEADERS, json={"ids": [identifier]}).status_code == 409
    prefix = PATH + f"/negation/{identifier}"
    assert demo.post(prefix + "/approve", headers=HEADERS).status_code == 404
    assert manual.post(prefix + "/approve", headers=HEADERS).json()["status"] == "approved"
    exported = manual.post(PATH + "/negation/bulk-file", headers=HEADERS,
                           files={"template": ("official.xlsx", template())}, data={"selection": f'{{"ids":[{identifier}]}}'})
    assert exported.status_code == 200
    assert load_workbook(BytesIO(exported.content)).active["G2"].value == "printer ink"
    assert manual.get(PATH + "/recommendations").json()[0]["status"] == "exported"
    assert manual.post(prefix + "/withdraw", headers=HEADERS).json()["status"] == "withdrawn_after_export"
    assert manual.post(review, headers=HEADERS, json={"ids": [identifier]}).status_code == 409


def test_settings_revision_and_emergency_stop_block_review(suites):
    demo = suites(Mode.DEMO)
    today = datetime.now(IST).date()
    config = budget_rules(today, daily_limit=19_900).model_dump(mode="json")
    assert demo.put(PATH + "/budget/settings", headers=HEADERS, json=config).status_code == 200
    body = demo.post(PATH + "/budget/run", headers=HEADERS).json()
    identifier, = body["ids"]
    assert demo.put(PATH + "/budget/settings", headers=HEADERS, json=config).status_code == 200
    assert demo.post(PATH + f"/budget/{identifier}/approve", headers=HEADERS).status_code == 409
    fresh, = demo.post(PATH + "/budget/run", headers=HEADERS).json()["ids"]
    assert demo.post(PATH + f"/budget/{fresh}/approve", headers=HEADERS).json()["status"] == "approved"
    assert demo.put(PATH + "/budget/settings", headers=HEADERS, json=config).status_code == 200
    replacement, = demo.post(PATH + "/budget/run", headers=HEADERS).json()["ids"]
    blocked = demo.post(PATH + f"/budget/{replacement}/approve", headers=HEADERS)
    assert blocked.status_code == 409 and "already approved" in blocked.json()["detail"]
    assert demo.post(PATH + f"/budget/{fresh}/withdraw", headers=HEADERS).json()["status"] == "withdrawn"
    assert demo.post("/api/v1/autopilot/control/stop", headers={"X-SellerPilot-Autopilot": "1"}).status_code == 200
    assert demo.post(PATH + f"/budget/{replacement}/approve", headers=HEADERS).status_code == 409
    assert demo.post(PATH + "/budget/run", headers=HEADERS).status_code == 409


def test_manual_provider_uses_imported_budget_and_search_term_grains(suites):
    client = suites(Mode.MANUAL, real_provider=True)
    observed = datetime.now(IST).date() - timedelta(days=20)
    reports = {
        "ad_budgets": ("Date,Campaign ID,Daily Budget,Spend\n", f"{observed},1234,350,290\n"),
        "sp_search_terms": ("Date,Campaign ID,Ad Group ID,Customer Search Term,Keyword,Match Type,Clicks,Spend,7 Day Total Orders (#)\n",
                            f"{observed},1234,5678,herbal tea,coffee,BROAD,50,300,0\n"),
    }
    for kind, (header, row) in reports.items():
        result = client.post("/api/v1/imports/commit", headers={"X-SellerPilot-Import": "1"},
            files={"file": (kind + ".csv", (header + row).encode())},
            data={"options": json.dumps({"kind": kind, "ad_type": "SP", "attribution_days": 7, "attribution_basis": "click"})})
        assert result.status_code == 201 and result.json()["status"] == "committed", result.text
    budget = client.get(PATH + "/budget").json()
    assert budget["campaigns"][0]["latest_budget_paise"] == 35_000
    assert client.get(PATH + "/negation").json()["terms"] == 1
    set_negation(client)
    assert client.post(PATH + "/negation/run", headers=HEADERS).json()["ids"] == []
