from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO, StringIO
from pathlib import Path
import csv
import json
import os

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from openpyxl import Workbook

import sellerpilot.schema as tables
from sellerpilot.config import IST, Mode, Settings
from sellerpilot.db import open_engine
from sellerpilot.domain.metrics import Fact, summarize, tacos
from sellerpilot.import_repository import ImportRepository
from local_application import create_app
from sellerpilot.report_parser import ImportOptions, analyze
from sellerpilot.report_specs import REPORTS
from sellerpilot.repository import DemoCampaignRepository
from sellerpilot.seed import seed_all

HEADER = {"X-SellerPilot-Import": "1"}
DAY = "2025-10-11"

ADS = {"Date": DAY, "Campaign ID": "1234", "Campaign Name": "Coffee campaign",
       "Spend": "12.1245", "Impressions": "200", "Clicks": "4", "7 Day Total Sales": "100.16",
       "7 Day Total Orders (#)": "2"}
SCOPE = {"ad_type": "SP", "attribution_days": 7, "attribution_basis": "click"}
EXAMPLES = {
    "sp_search_terms": dict(ADS, **{"Ad Group ID": "5678", "Customer Search Term": "instant coffee", "Keyword": "coffee", "Match Type": "EXACT"}),
    "ad_campaigns": ADS,
    "ad_hourly": dict(ADS, Hour="13"),
    "ad_products": dict(ADS, **{"Ad Group Name": "Discover coffee", "Advertised ASIN": "B012345678", "Advertised SKU": "COF100"}),
    "ad_targeting": dict(ADS, **{"Ad Group Name": "Discover coffee", "Product Targeting Expression": "asin=B012345678"}),
    "ad_placements": dict(ADS, Placement="Top of search"),
    "ad_budgets": {"Date": DAY, "Campaign ID": "1234", "Daily Budget": "500", "Spend": "30"},
    "sb_campaigns": ADS,
    "sd_campaigns": ADS,
    "ad_bulk": {"Campaign ID": "1234", "Entity": "Negative Product Targeting", "Operation": "Create",
                "Product Targeting Expression": "asin=B012345678"},
    "business": {"Date": DAY, "Ordered Product Sales": "1,00,001.2345", "Total Order Items": "21"},
    "sales_traffic": {"Start Date": DAY, "End Date": "2025-10-13", "(Child) ASIN": "B012345678",
                      "Units Ordered": "23", "Sessions - Total": "120"},
    "inventory": {"Snapshot Date": DAY, "seller-sku": "COF100", "afn-fulfillable-quantity": "11"},
    "price_observations": {"Date": DAY, "SKU": "COF100", "Price": "599.90", "Offer Basis": "item",
                           "Tax Basis": "inclusive", "Evidence": "Authorized fixture"},
    "settlements": {"posted-date": DAY, "settlement-id": "s1", "order-id": "123-456",
                    "transaction-type": "Refund", "amount-type": "ItemFees",
                    "amount-description": "ReferralFee", "amount": "(₹129.90)"},
    "transactions": {"posted-date": DAY, "transaction-id": "tx2", "order-id": "123-456",
                     "transaction-type": "Order", "amount-description": "Principal", "amount": "₹799.10"},
    "orders": {"Purchase Date": DAY, "Amazon Order ID": "123-456", "Order Item ID": "8", "SKU": "COF100", "Quantity": "2"},
    "brand_analytics": {"Reporting Date": DAY, "Search Query": "premium coffee", "Search Query Volume": "430"},
    "search_query_performance": {"Reporting Date": DAY, "Search Query": "premium coffee", "ASIN": "B012345678", "Search Query Volume": "430", "ASIN Clicks": "18"},
    "search_catalog_performance": {"Reporting Date": DAY, "ASIN": "B012345678", "Impressions": "1000", "Clicks": "24"},
    "keyword_recommendations": {"Reporting Date": DAY, "Keyword": "coffee", "ASIN": "B012345678", "Suggested Bid": "7.50"},
    "research_catalog": {"Reporting Date": DAY, "ASIN": "B012345678", "Item Name": "Pure Coffee", "Brand Name": "Example"},
    "product_costs": {"Effective From": DAY, "SKU": "COF100", "Unit Cost": "240.0540", "Cost Component": "COGS"},
}


def csv_bytes(rows):
    stream = StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode()


def xlsx_bytes(rows, sheet="Sheet"):
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = sheet
    fields = list(rows[0])
    worksheet.append(fields)
    for row in rows:
        worksheet.append([row[key] for key in fields])
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def send(client, endpoint, content, options, filename="coffee.csv", headers=HEADER):
    return client.post("/api/v1/imports/" + endpoint, headers=headers,
                       files={"file": (filename, content)}, data={"options": json.dumps(options)})


@pytest.fixture(scope="module")
def import_db(tmp_path_factory):
    path = tmp_path_factory.mktemp("imports") / "imports.db"
    url = os.environ.get("SELLERPILOT_TEST_POSTGRES_URL") or f"sqlite:///{path.as_posix()}"
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("SELLERPILOT_DATABASE_URL", url)
        command.upgrade(Config(str(Path(__file__).resolve().parents[1] / "alembic.ini")), "head")
    engine = open_engine(url)
    yield url, engine
    engine.dispose()


@pytest.fixture(scope="module")
def client(import_db):
    url, _ = import_db
    settings = Settings(database_url=url, mode=Mode.MANUAL, enable_jobs=False, requests_per_minute=10_000)
    with TestClient(create_app(settings)) as test:
        yield test


@pytest.mark.parametrize("kind", REPORTS)
@pytest.mark.parametrize("extension,encode", [("csv", csv_bytes), ("xlsx", xlsx_bytes)])
def test_each_pipeline_round_trips(client, import_db, kind, extension, encode):
    assert set(EXAMPLES) == set(REPORTS)
    filename = "coffee." + extension
    original = encode([EXAMPLES[kind]])
    options = dict(SCOPE, kind=kind)
    preview = send(client, "preview", original, options, filename)
    assert preview.status_code == 200, preview.text
    assert preview.json()["error_count"] == 0, preview.json()
    assert preview.json()["date_start"] == (None if kind == "ad_bulk" else DAY)
    committed = send(client, "commit", original, options, filename)
    assert committed.status_code == 201, committed.text
    job = committed.json()
    assert job["status"] == "committed", job
    assert job["projected_rows"] == 1
    job_id = job["id"]
    _, engine = import_db
    fact = REPORTS[kind].table
    with engine.connect() as connection:
        row = connection.execute(sa.select(fact).where(fact.c.job_id == job_id)).mappings().one()
        lineage = connection.execute(sa.select(tables.import_rows).where(
            tables.import_rows.c.job_id == job_id,
        )).mappings().one()
        assert row["row_no"] == lineage["row_no"] == 2
        assert row["account_id"] == lineage["account_id"]
        if kind == "business":
            assert row["sales"] == Decimal("100001.2345")
            assert row["orders"] is None
        if kind == "inventory":
            assert row["available"] == 11
            assert row["reserved"] is None
        if kind == "settlements":
            assert row["amount"] == Decimal("-129.9000")
            assert connection.scalar(sa.select(tables.refunds.c.id).where(tables.refunds.c.transaction_id == row["id"]))
            assert connection.scalar(sa.select(tables.fee_components.c.id).where(tables.fee_components.c.transaction_id == row["id"]))
        if kind == "ad_bulk":
            assert row["negative_target_id"] is not None
        if kind == "sb_campaigns":
            assert connection.scalar(sa.select(tables.campaigns.c.ad_type).where(
                tables.campaigns.c.id == row["campaign_id"]
            )) == "SB"
    assert client.get(f"/api/v1/imports/{job_id}/original").content == original
    assert client.get(f"/api/v1/imports/{job_id}").json()["options"]["mapping"]
    assert client.post(f"/api/v1/imports/{job_id}/rollback", headers=HEADER).json()["status"] == "rolled_back"
    assert client.post(f"/api/v1/imports/{job_id}/rollback", headers=HEADER).json()["status"] == "rolled_back"
    with engine.connect() as connection:
        assert connection.scalar(sa.select(sa.func.count()).select_from(fact).where(fact.c.job_id == job_id)) == 0
        assert connection.scalar(sa.select(sa.func.count()).select_from(tables.import_rows).where(
            tables.import_rows.c.job_id == job_id
        )) == 1


def test_mapped_worksheets_and_formula_rejection(client):
    book = Workbook()
    first = book.active
    first.title = "Readme"
    first.append(["Local pricing workbook"])
    second = book.create_sheet("Costs")
    second.append(["Pricing table"])
    second.append(["When", "Variant", "My Costs"])
    second.append([date(2025, 11, 2), "CUSTOM-COF", 112.225])
    third = book.create_sheet("Other costs")
    third.append(["When", "Variant", "My Costs"])
    third.append([date(2025, 11, 3), "CUSTOM-COF", 115.225])
    fourth = book.create_sheet("Formula")
    fourth.append(["When", "Variant", "My Costs"])
    fourth.append([date(2025, 11, 4), "CUSTOM-COF", "=2+2"])
    output = BytesIO()
    book.save(output)
    content = output.getvalue()
    args = dict(kind="product_costs", mapping={"day": 0, "sku": 1, "unit_cost": 2})
    preview = send(client, "preview", content, dict(args, sheet="Costs", header_row=2), "multi.xlsx").json()
    assert preview["sheets"] == ["Readme", "Costs", "Other costs", "Formula"]
    assert preview["rows"][0]["row_no"] == 3
    first_job = send(client, "commit", content, dict(args, sheet="Costs", header_row=2), "multi.xlsx")
    assert first_job.json()["status"] == "committed"
    another = send(client, "commit", content, dict(args, sheet="Other costs"), "multi.xlsx")
    assert another.json()["status"] == "committed"
    formula = send(client, "commit", content, dict(args, sheet="Formula"), "multi.xlsx").json()
    assert formula["status"] == "rejected"
    detail = client.get(f"/api/v1/imports/{formula['id']}").json()
    assert "Paste formula results" in detail["issues"][0]["message"]


def test_blank_first_worksheet_preserves_sheet_selection(client):
    book = Workbook()
    book.active.title = "Blank"
    sheet = book.create_sheet("Usable")
    sheet.append(["Effective From", "SKU", "Unit Cost"])
    sheet.append([date(2025, 11, 2), "SWITCH-COF", 123.50])
    output = BytesIO()
    book.save(output)
    options = {"kind": "product_costs"}
    blank = send(client, "preview", output.getvalue(), options, "sheets.xlsx")
    assert blank.status_code == 200
    assert blank.json()["sheets"] == ["Blank", "Usable"]
    assert blank.json()["error_count"] == 1
    usable = send(client, "preview", output.getvalue(), {**options, "sheet": "Usable"}, "sheets.xlsx")
    assert usable.json()["valid_rows"] == 1


def test_preview_distinguishes_absent_partial_and_zero_values(client):
    first = dict(ADS, **{"7 Day Total Sales": "", "7 Day Total Orders (#)": "0", "Clicks": ""})
    second = dict(first, **{"Campaign ID": "other", "7 Day Total Orders (#)": ""})
    value = send(client, "preview", csv_bytes([first, second]), dict(SCOPE, kind="ad_campaigns")).json()
    assert value["valid_rows"] == 2
    assert value["reported_periods"] == 1
    assert set(value["unavailable_fields"]) == {"ad_sales", "clicks"}
    assert value["partial_fields"] == {"ad_orders": 1}


def test_overlap_detection_and_concurrent_commit(client):
    content = csv_bytes([dict(ADS, **{"Campaign ID": "race"})])
    options = dict(SCOPE, kind="ad_campaigns")
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: send(client, "commit", content, options), range(2)))
    assert sorted(response.status_code for response in results) == [201, 409]
    job_id = next(response.json()["id"] for response in results if response.status_code == 201)
    assert send(client, "preview", content, options).json()["duplicate_of"] == job_id

    overlap = csv_bytes([dict(ADS, **{"Campaign ID": "race", "Spend": "48"}),
                         dict(ADS, **{"Campaign ID": "valid", "Spend": "55"})])
    rejected = send(client, "commit", overlap, options).json()
    assert rejected["status"] == "rejected"
    assert rejected["projected_rows"] == 0
    assert client.post(f"/api/v1/imports/{job_id}/rollback", headers=HEADER).status_code == 200
    replacement = send(client, "commit", overlap, options).json()
    assert replacement["projected_rows"] == 2
    client.post(f"/api/v1/imports/{replacement['id']}/rollback", headers=HEADER)


def test_manual_dashboard_preserves_missing_and_uses_one_grain(client):
    day = "2025-09-28"
    def commit(kind, fields, **kwargs):
        return send(client, "commit", csv_bytes([{"Date": day, **fields}]),
                    {"kind": kind, **kwargs}).json()
    ad_options = dict(ad_type="SP", attribution_days=7, attribution_basis="click")
    ad = commit("ad_campaigns", {"Campaign ID": "scoped", "Spend": "25.75", "Clicks": "5"}, **ad_options)
    for kind, row in {
        "ad_targeting": {"Campaign ID": "scoped", "Ad Group ID": "group", "Keyword": "coffee", "Spend": "25.75"},
        "business": {"Ordered Product Sales": "200.00", "Orders": "2"},
        "sales_traffic": {"Seller SKU": "CARD", "Ordered Product Sales": "90", "Orders": "1"},
        "inventory": {"Seller SKU": "CARD", "Available": "14"},
    }.items():
        assert commit(kind, row, **(ad_options if kind == "ad_targeting" else {}))["status"] == "committed"
    response = client.get("/api/v1/dashboard", params={"start": day, "end": day})
    data = response.json()
    assert response.status_code == 200, data
    metrics = data["current"]["metrics"]
    assert metrics["spend"] == "25.75"
    assert metrics["cpc"] == "5.15"
    assert metrics["ad_sales"] is None
    assert metrics["acos_pct"] is None
    assert len(data["current"]["campaigns"]) == 1
    assert data["business"]["total_sales"] == "200.0000"
    assert data["business"]["tacos_pct"] == "12.88"
    assert data["business"]["contribution_profit"] is None
    assert data["inventory"][0]["days_cover"] is None
    client.post(f"/api/v1/imports/{ad['id']}/rollback", headers=HEADER)
    assert client.get("/api/v1/dashboard", params={"start": day, "end": day}).json()["current"]["series"] == []


def test_unsupported_currency_attribution_and_request_rejection(client, import_db):
    original = csv_bytes([dict(ADS, Currency="USD")])
    options = dict(SCOPE, kind="ad_campaigns")
    assert send(client, "preview", original, options, headers={}).status_code == 403
    assert send(client, "preview", original, options, headers={**HEADER, "Sec-Fetch-Site": "cross-site"}).status_code == 403
    preview = send(client, "preview", original, options).json()
    assert preview["error_count"] > 0
    assert "only INR" in preview["issues"][0]["message"]
    invalid = send(client, "preview", b"Invalid workbook", options, "wrong.xlsx")
    assert invalid.status_code == 422
    mapped = send(client, "preview", csv_bytes([ADS]), {
        **options, "attribution_days": 14, "mapping": {"ad_sales": 6},
    }).json()
    assert any("conflicts with the selected attribution" in issue["message"] for issue in mapped["issues"])
    for mode in (Mode.DEMO, Mode.PRODUCTION, Mode.SANDBOX):
        other = create_app(Settings(database_url=import_db[0], mode=mode, enable_jobs=False))
        with TestClient(other) as connection:
            assert send(connection, "commit", original, options).status_code == 403
            assert connection.get("/api/v1/imports").status_code == 403


def test_demo_fixtures_are_reproducible_and_isolated(import_db):
    import_url, engine = import_db
    on_day = datetime.now(IST).date()
    repository = DemoCampaignRepository(engine)
    seed_all(repository, 7, on_day)
    seed_all(repository, 7, on_day)
    owner = ImportRepository(engine, Mode.MANUAL)
    options = ImportOptions(kind="product_costs")
    content = csv_bytes([{"Effective From": DAY, "SKU": "SCOPE-ISOLATION", "Unit Cost": "100"}])
    owner_job = owner.commit("isolation.csv", content, options, analyze("isolation.csv", content, options))["id"]
    with engine.connect() as connection:
        accounts = tables.seller_accounts.c
        account = connection.scalar(sa.select(accounts.id).where(accounts.dataset == "demo"))
        table = tables.daily_ad_metrics.c
        assert connection.scalar(sa.select(sa.func.count(sa.distinct(table.day))).where(table.account_id == account)) == 180
        assert connection.scalar(sa.select(sa.func.count()).where(table.account_id == account)) == 900
        assert connection.scalar(sa.select(sa.func.count()).where(
            tables.search_term_metrics.c.account_id == account, tables.search_term_metrics.c.orders == 0,
        )) > 0
        assert connection.scalar(sa.select(sa.func.count()).where(
            tables.target_metrics.c.account_id == account, tables.target_metrics.c.sales.is_(None),
        )) == 180
        assert connection.scalar(sa.select(sa.func.count()).where(tables.fee_components.c.account_id == account)) == 360
    assert ImportRepository(engine, Mode.DEMO).detail(owner_job) is None
    with pytest.raises(sa.exc.IntegrityError), engine.begin() as connection:
        connection.execute(tables.import_rows.insert().values(
            account_id=account, job_id=owner_job, row_no=10, original=[], normalized={},
        ))
    with TestClient(create_app(Settings(database_url=import_url, mode=Mode.PRODUCTION, enable_jobs=False))) as production:
        assert production.get("/api/v1/dashboard").json()["current"]["series"] == []


def test_metric_contract_keeps_zeros_and_unknown_distinct():
    known = summarize([Fact(101, 400, 50, 2, 0), Fact(99, 600, 150, 3, 1)])
    assert known.acos_pct == Decimal("20.00")
    assert known.roas == Decimal("5.00")
    assert known.ctr_pct == Decimal("2.50")
    assert known.cvr_pct == Decimal("20.00")
    assert known.cpc == Decimal("0.40")
    unknown = summarize([Fact(100, None, None, 2, None), Fact(100, 200, 50, 2, 0)])
    assert unknown.acos_pct is unknown.roas is unknown.ctr_pct is unknown.cvr_pct is None
    assert unknown.cpc == Decimal("0.50")
    assert summarize([Fact(100, 0, 10, 2, 0)]).cvr_pct == Decimal("0.00")
    assert tacos(2500, 10_000) == Decimal("25.00")
    assert tacos(None, 10_000) is None
    assert tacos(2500, 0) is None
