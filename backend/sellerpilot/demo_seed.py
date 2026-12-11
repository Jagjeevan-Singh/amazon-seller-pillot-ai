"""Reproducible normalized reports for the synthetic seller account."""

import csv
import io
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from sellerpilot.config import Mode
from sellerpilot.dashboard import ASSORTMENT, demo_business
from sellerpilot.import_repository import ImportRepository
from sellerpilot.report_parser import ImportOptions, analyze


def dated_reports(rows):
    business = demo_business(rows)
    by_day = defaultdict(list)
    for row in rows:
        by_day[row.day].append(row)
        yield "ad_campaigns", {
            "day": row.day, "campaign": row.campaign_id, "campaign_name": row.campaign_name,
            "ad_type": "SB" if row.campaign_type == "Sponsored Brands" else "SP",
            "spend": Decimal(row.spend_minor) / 100, "ad_sales": Decimal(row.sales_minor) / 100,
            "impressions": row.impressions, "clicks": row.clicks, "ad_orders": row.orders,
        }
        if row.campaign_type != "Sponsored Products":
            continue
        tags = ("instant coffee", "strong roast coffee", "coffee recipe")
        for index, term in enumerate(tags):
            # The tail term consistently uses clicks without an attributed sale.
            traffic_pct, revenue_pct = ((50, 75), (32, 25), (18, 0))[index]
            yield "sp_search_terms", {
                "day": row.day, "campaign": row.campaign_id, "group": "instant-coffee",
                "term": term, "keyword": "instant coffee", "match": "broad",
                "spend": Decimal(row.spend_minor * traffic_pct // 100) / 100,
                "ad_sales": Decimal(row.sales_minor * revenue_pct // 100) / 100,
                "impressions": row.impressions * traffic_pct // 100,
                "clicks": row.clicks * traffic_pct // 100, "ad_orders": row.orders * revenue_pct // 100,
            }
        if row.campaign_id == "sp-coffee":
            yield "ad_targeting", {
                "day": row.day, "campaign": row.campaign_id, "group": "instant-coffee",
                "target": "close-match", "spend": Decimal(row.spend_minor) / 100,
                "impressions": row.impressions, "clicks": row.clicks,
                "ad_sales": None, "ad_orders": None,
            }
    if business is None:
        return
    for i, point in enumerate(business.series):
        yield "business", {"day": point.day, "sales": point.total_sales, "orders": point.orders}
        for item in demo_business(by_day[point.day]).products:
            yield "sales_traffic", {"day": point.day, "sku": item.sku, "sales": item.revenue,
                                     "orders": item.orders, "units": item.orders}
        for sku, _, _, _, price, baseline, cover in ASSORTMENT:
            variation = point.day.toordinal() % 19 - 9
            # Every month French Vanilla drops below a week's sample cover.
            available = 0 if cover <= 5 and point.day.day <= 2 else max(0, baseline + variation * (1 if cover <= 5 else 4))
            yield "inventory", {"day": point.day, "sku": sku, "available": available,
                                "reserved": available // 12, "inbound": 80 if cover <= 5 else available // 8}
            if point.day.toordinal() % 7 == 0:
                yield "price_observations", {"day": point.day, "sku": sku, "asin": "", "offer_price": price,
                                             "offer_type": "item", "tax_basis": "exclusive", "price_evidence": "Synthetic seller price"}
        if point.day.toordinal() % 7 == 0:
            for k, asin in enumerate(("DEMOCP0001", "DEMOCP0002")):
                price = 490 + k * 130 + (point.day.toordinal() // 7 % 5) * 22
                yield "price_observations", {"day": point.day, "sku": "", "asin": asin, "offer_price": price,
                                             "offer_type": "item", "tax_basis": "exclusive", "price_evidence": "Synthetic market observation"}
            if i == 0 or point.day.day <= 7:
                yield "research_catalog", {"day": point.day, "asin": "DEMOCP0001", "research_title": "Demo Highland Instant Coffee",
                                           "research_brand": "Synthetic Highland", "research_category": "Instant coffee"}
        for component, percent in (("Referral fee", 13), ("Fulfilment fee", 8)):
            yield "settlements", {
                "day": point.day, "settlement": point.day.strftime("demo-%Y-%m"),
                "transaction": f"{point.day}/{component}", "transaction_type": "Service Fee",
                "amount_type": "Marketplace Fees", "component": component,
                "amount": -(point.total_sales * percent / 100).quantize(Decimal("0.0001")),
            }


def write_fixture(repo, kind, rows, attribution):
    headers = list(rows[0])
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=headers, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    original = stream.getvalue().encode()
    options = ImportOptions(
        kind=kind, mapping={header: index for index, header in enumerate(headers)},
        attribution_days=attribution, attribution_basis="click", ad_type="SP", profile="demo-india",
    )
    filename = f"demo-{kind}.csv"
    repo.commit(filename, original, options, analyze(filename, original, options), seed=True)


def seed_normalized(repository, attribution, end):
    rows = repository.daily_rows(end - timedelta(days=179), end, attribution)
    normalized = ImportRepository(repository.engine, Mode.DEMO)
    fixtures = defaultdict(list)
    for kind, record in dated_reports(rows):
        fixtures[kind].append(record)
    for kind, records in fixtures.items():
        write_fixture(normalized, kind, records, attribution)
    # Effective dates are stable across seed runs and can predate the report window.
    write_fixture(normalized, "product_costs", [
        {"day": "2020-01-01", "sku": sku, "unit_cost": Decimal(price) * Decimal("0.32"), "component": "COGS"}
        for sku, _, _, _, price, _, _ in ASSORTMENT
    ], attribution)
