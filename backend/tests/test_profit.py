import csv
from datetime import date
from decimal import Decimal
from io import BytesIO, StringIO
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pydantic import ValidationError

from sellerpilot.config import Mode, Settings
from sellerpilot.db import open_engine
from sellerpilot.domain.profit import Component, CostProfile, CostRule, InputTax, Observation, calculate
from sellerpilot.domain.safety import BidPolicy, BidProposal, bid_violations
from sellerpilot.import_repository import ImportRepository
from local_application import create_app
from sellerpilot.profit_scenario import Scenario, simulate
from sellerpilot.report_parser import ImportOptions, analyze


D = Decimal
DAY = date(2025, 11, 29)
WINDOW = {"start": DAY.isoformat(), "end": DAY.isoformat()}
HEADER = {"X-SellerPilot-Profit": "1"}


def zero_costs():
    return {component: CostRule(method="per_unit", amount=0) for component in Component if component != Component.OVERHEAD}


def profile(**fields):
    return CostProfile(**{
        "revenue_basis": "gross", "sales_tax_basis": "exclusive", "attributed_sales_tax_basis": "exclusive",
        "sku_attribution_confirmed": True, "incrementality_pct": 50, "target_margin_pct": 10,
        "costs": zero_costs(), **fields,
    })


def test_gst_refund_advertising_and_contribution_calculations():
    costs = zero_costs() | {
        Component.MANUFACTURING: CostRule(method="per_unit", amount=10),
        Component.DISCOUNTS: CostRule(method="per_order", amount=5),
        Component.REFUNDS: CostRule(method="settlement", component_name="Principal"),
        Component.PACKAGING: CostRule(method="per_order", amount="11.80", tax=InputTax(gst_rate_pct=18, recoverable_pct=50)),
        Component.REFERRAL: CostRule(method="percent_sales", amount=10),
        Component.RETURNS: CostRule(method="per_order", amount=1),
        Component.OVERHEAD: CostRule(method="per_day", amount=2),
    }
    economics = profile(
        costs=costs, sales_tax_basis="inclusive", sales_gst_rate_pct=18,
        settlement_adjustment_tax_basis="inclusive", attributed_sales_tax_basis="inclusive",
        ad_cost_tax=InputTax(gst_rate_pct=18, recoverable_pct=100),
    )
    values = Observation(
        days=5, revenue=1180, orders=10, units=20, ad_spend=118, ad_attributed_sales=472,
        ad_attributed_orders=4, ad_clicks=100, settled={Component.REFUNDS: D("118")},
    )
    result = calculate(values, economics)
    assert result.gross_revenue == D("1000.00")
    assert result.net_sales == D("850.00")
    assert result.ads_spend == D("100.00")
    assert result.contribution_before_ads == D("446.00")
    assert result.contribution_after_ads == D("346.00")
    assert result.operating_profit == D("336.00")
    assert result.profit_per_order == D("34.60")
    assert result.ad_attributed_sales == D("400.00")
    assert result.incremental_sales_estimate == D("200.00")
    assert result.break_even_acos_pct == D("22.30")
    assert result.target_acos_pct == D("18.05")
    assert result.maximum_ad_cost_per_order == D("18.05")
    assert result.profitable_cpc == D("0.72")
    assert result.tacos_pct == D("11.76")
    assert result.acos_pct == D("25.00")
    assert result.observed_cvr_pct == D("4.00")
    assert result.refund_amount == D("100.00")
    assert result.return_impact == D("110.00")
    assert result.return_adjusted_margin_pct == D("40.71")
    assert result.signal.eligible and result.signal.maximum_cpc_paise == 72
    assert result.warnings == []


def test_zero_sales_keep_fixed_costs_and_withhold_denominator_metrics():
    costs = zero_costs() | {Component.STORAGE: CostRule(method="per_day", amount=3),
                            Component.OVERHEAD: CostRule(method="per_day", amount=2)}
    result = calculate(Observation(days=2, revenue=0, orders=0, units=0, ad_spend=0, ad_attributed_sales=0),
                       profile(costs=costs))
    assert result.net_sales == D("0.00")
    assert result.contribution_after_ads == D("-6.00")
    assert result.operating_profit == D("-10.00")
    assert result.profit_per_order is result.tacos_pct is result.acos_pct is result.profitable_cpc is None
    assert any("negative" in warning for warning in result.warnings)


def test_refunds_already_in_net_revenue_are_not_deducted_again():
    costs = zero_costs() | {Component.REFUNDS: CostRule(method="settlement", component_name="Principal")}
    result = calculate(Observation(revenue=900, orders=3, units=3, ad_spend=0, settled={Component.REFUNDS: 100}),
                       profile(revenue_basis="net", settlement_adjustment_tax_basis="exclusive", costs=costs))
    assert result.gross_revenue is None
    assert result.net_sales == result.contribution_after_ads == D(900)
    assert result.refund_amount == D(100)


def test_missing_costs_and_missing_ad_charge_keep_profit_unknown():
    costs = zero_costs()
    del costs[Component.MANUFACTURING]
    result = calculate(Observation(revenue=1000, orders=10, units=10), profile(costs=costs))
    assert result.net_sales == D(1000)
    assert result.contribution_before_ads is result.contribution_after_ads is result.operating_profit is None
    assert any("manufacturing" in warning for warning in result.warnings)
    assert not result.signal.eligible


def test_negative_margin_impossible_target_and_unconfirmed_attribution():
    costs = zero_costs() | {Component.MANUFACTURING: CostRule(method="per_order", amount=110)}
    observation = Observation(revenue=100, orders=1, units=1, ad_spend=10, ad_attributed_sales=100,
                              ad_attributed_orders=1, ad_clicks=10)
    loss = calculate(observation, profile(costs=costs, target_margin_pct=20))
    assert loss.contribution_after_ads == D(-20)
    assert loss.maximum_ad_cost_per_order == 0
    assert any("impossible" in warning for warning in loss.warnings)
    unknown = calculate(observation, profile(sku_attribution_confirmed=False))
    assert unknown.acos_pct == D(10)
    assert unknown.incremental_sales_estimate is unknown.maximum_ad_cost_per_order is None
    assert not unknown.signal.eligible


def test_invalid_gst_and_duplicate_imported_components_are_rejected():
    with pytest.raises(ValidationError, match="actual GST rate"):
        InputTax(recoverable_pct=100)
    with pytest.raises(ValidationError, match="allocated once"):
        profile(costs={
            Component.MANUFACTURING: CostRule(method="imported_unit", component_name="COGS"),
            Component.OTHER: CostRule(method="imported_unit", component_name=" cogs "),
        })


def test_scenario_adds_incremental_orders_and_uses_input_costs():
    economics = profile()
    observation = Observation(days=5, orders=10)
    assumptions = Scenario(
        unit_price=100, orders_without_incremental_ads=10, units_per_order=1,
        ad_clicks=100, conversion_pct=10, incrementality_pct=40, ad_spend=60,
        manufacturing_per_unit=25, referral_pct=10, fulfillment_per_order=2, closing_per_order=1,
    )
    result = simulate(economics, observation, assumptions)
    assert result["estimated_incremental_orders"] == D(4)
    assert result["estimated_total_orders"] == D(14)
    assert result["observation"].ad_attributed_sales == D(1000)
    assert result["metrics"].net_sales == D(1400)
    assert result["metrics"].contribution_after_ads == D(808)
    assert result["metrics"].signal.eligible is False
    assert economics.costs[Component.MANUFACTURING].amount == 0
    with pytest.raises(ValidationError):
        Scenario.model_validate({**assumptions.model_dump(), "units_per_order": 0})


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    database = tmp_path / "profit.db"
    url = f"sqlite:///{database.as_posix()}"
    monkeypatch.setenv("SELLERPILOT_DATABASE_URL", url)
    command.upgrade(Config(str(Path(__file__).resolve().parents[1] / "alembic.ini")), "head")
    engine = open_engine(url)
    imports = ImportRepository(engine)

    def commit(kind, data, **fields):
        options = ImportOptions(kind=kind, **fields)
        content = data.encode()
        return imports.commit(kind + ".csv", content, options, analyze(kind + ".csv", content, options))

    sale = commit("sales_traffic", "Date,SKU,ASIN,Ordered Product Sales,Orders,Units Ordered\n"
                  f"{DAY},COFFEE,B012345678,1200,10,12\n{DAY},=DANGEROUS,B099999999,100,1,1\n")
    fees = commit("settlements", "Posted Date,Settlement ID,SKU,Transaction Type,Amount Type,Amount Description,Amount\n"
                  f"{DAY},S1,COFFEE,Order,ItemFees,ReferralFee,-43\n{DAY},S1,COFFEE,Refund,ItemPrice,Principal,-130\n")
    cost = commit("product_costs", "Effective From,SKU,Unit Cost,Cost Component\n2025-01-01,COFFEE,27,COGS\n")
    ads = commit("ad_products", "Date,Campaign ID,Ad Group ID,Advertised SKU,Spend,Clicks,7 Day Total Sales,7 Day Total Orders\n"
                 f"{DAY},SP1,G1,COFFEE,50,20,360,3\n", attribution_days=7, attribution_basis="click", ad_type="SP")
    assert all(job["status"] == "committed" for job in (sale, fees, cost, ads))
    with TestClient(create_app(Settings(database_url=url, mode=Mode.MANUAL, attribution_days=7, enable_jobs=False))) as client:
        yield client, imports, fees["id"], url
    engine.dispose()


def sku(report):
    return next(row for row in report["products"] if row["sku"] == "COFFEE")


def test_manual_source_reconciliation_versions_and_profit_guard(ledger):
    client, imports, fee_id, _ = ledger
    initial = sku(client.get("/api/v1/profit", params=WINDOW).json())
    assert initial["metrics"]["contribution_after_ads"] is None
    sku_id = initial["sku_id"]
    rules = zero_costs() | {
        Component.MANUFACTURING: CostRule(method="imported_unit", component_name="COGS"),
        Component.REFERRAL: CostRule(method="settlement", component_name="ReferralFee"),
        Component.REFUNDS: CostRule(method="settlement", component_name="Principal"),
    }
    economics = profile(costs=rules, settlement_adjustment_tax_basis="exclusive")
    request = {"effective_from": DAY.isoformat(), "profile": economics.model_dump(mode="json")}
    assert client.post(f"/api/v1/profit/{sku_id}/profile", json=request).status_code == 403
    saved = client.post(f"/api/v1/profit/{sku_id}/profile", json=request, headers=HEADER)
    assert saved.status_code == 201, saved.text
    result = sku(client.get("/api/v1/profit", params=WINDOW).json())
    assert result["metrics"]["contribution_after_ads"] is None
    full_window = {**WINDOW, "settlements_reconciled": "true"}
    report = client.get("/api/v1/profit", params=full_window).json()
    result = sku(report)
    assert result["profile_id"] == saved.json()["id"]
    assert result["asin"] == "B012345678"
    assert result["observation"]["sales_source"] == "imported_sku_sales"
    assert result["metrics"]["net_sales"] == "1070.00"
    assert result["metrics"]["contribution_after_ads"] == "653.00"
    assert report["asins"][0]["metrics"]["contribution_after_ads"] == "653.00"
    costs = {line["component"]: line for line in result["metrics"]["costs"]}
    assert costs["referral"]["source"] == "settlement_actual"
    assert costs["manufacturing"]["source"] == "imported_cost"
    signal = client.get(f"/api/v1/profit/{sku_id}/optimization", params=full_window).json()
    assert signal["maximum_cpc_paise"] == 447
    assert signal["maximum_ad_cost_per_order"] == "29.80"
    assert signal["mode"] == "manual" and signal["sku_id"] == sku_id
    from sellerpilot.domain.profit import ProfitSignal
    assert "bid_exceeds_profit_ceiling" in bid_violations(BidProposal(400, 450, True), BidPolicy(1, 2000, 100),
                                                        Mode.MANUAL, ProfitSignal.model_validate(signal))
    assert "profit_signal_mode_mismatch" in bid_violations(BidProposal(400, 450, True), BidPolicy(1, 2000, 100),
                                                          Mode.DEMO, ProfitSignal.model_validate(signal))
    split = sku(client.get("/api/v1/profit", params={**full_window, "start": "2025-11-28"}).json())
    assert split["profile_changed"] and split["metrics"]["contribution_after_ads"] is None
    imports.rollback(fee_id)
    assert sku(client.get("/api/v1/profit", params=full_window).json())["metrics"]["contribution_after_ads"] is None


def test_csv_xlsx_export_neutralizes_spreadsheet_formula_and_keeps_nulls(ledger):
    client, _, _, _ = ledger
    exported = client.get("/api/v1/profit/export", params={**WINDOW, "format": "csv"})
    rows = list(csv.DictReader(StringIO(exported.content.decode("utf-8-sig"))))
    assert rows[0]["sku"] == "'=DANGEROUS"
    assert rows[0]["contribution_after_ads"] == ""
    workbook = client.get("/api/v1/profit/export", params={**WINDOW, "format": "xlsx"})
    sheet = load_workbook(BytesIO(workbook.content), read_only=True).active
    assert sheet["G2"].value == "=DANGEROUS"
    assert sheet["G2"].data_type == "s"
    asin = client.get("/api/v1/profit/export", params={**WINDOW, "grain": "asin"}).content.decode("utf-8-sig")
    assert "B012345678" in asin


def test_manual_products_do_not_leak_into_demo_or_production(ledger):
    _, _, _, url = ledger
    with TestClient(create_app(Settings(database_url=url, mode=Mode.DEMO, enable_jobs=False))) as demo:
        assert demo.get("/api/v1/profit", params=WINDOW).json()["products"] == []
    with TestClient(create_app(Settings(database_url=url, mode=Mode.PRODUCTION, enable_jobs=False))) as production:
        assert production.get("/api/v1/profit", params=WINDOW).status_code == 403
