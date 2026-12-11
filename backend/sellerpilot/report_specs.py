"""Supported report layouts and aliases. Explicit mappings override suggestions."""

from dataclasses import dataclass
from types import MappingProxyType

import sellerpilot.schema as db


@dataclass(frozen=True)
class Field:
    label: str
    kind: str
    aliases: tuple[str, ...]
    limit: int = 180


def field(label, *aliases, type="text", limit=180):
    return Field(label, type, aliases, limit)


FIELDS = MappingProxyType({
    "offer_price": field("Observed price", "Price", "Offer Price", type="nonnegative_money"),
    "offer_type": field("Offer basis", "Offer Basis", "Offer Type", type="offer_type"),
    "tax_basis": field("Price tax basis", "Tax Basis", type="price_tax"),
    "price_evidence": field("Authorized observation source", "Evidence", "Source", "Observation Source"),
    "research_volume": field("Observed search query volume", "Search Query Volume", "Query Volume", type="count"),
    "asin_impressions": field("ASIN impressions", "ASIN Impressions", "ASIN Impression Count", "Impressions: ASIN Count", type="count"),
    "asin_clicks": field("ASIN clicks", "ASIN Clicks", "ASIN Click Count", "Clicks: ASIN Count", type="count"),
    "asin_purchases": field("ASIN purchases", "ASIN Purchases", "ASIN Purchase Count", "Purchases: ASIN Count", type="count"),
    "research_title": field("Catalog item title", "Item Name", "Product Title", "Title", limit=500),
    "research_brand": field("Catalog brand", "Brand Name", "Brand"),
    "research_category": field("Catalog category", "Browse Node Name", "Category", "Product Type"),
    "suggested_bid": field("Amazon suggested bid", "Suggested Bid", "Suggested Bid (INR)", "Recommended Bid", type="nonnegative_money"),
    "recommended_term": field("Recommended keyword", "Keyword", "Keyword Text", "Recommended Keyword", "Search Term", limit=500),
    "day": field("Start / record date", "Date", "Start Date", "Reporting Date", "Snapshot Date", "Posted Date", "Posted Date Time", "Purchase Date", "Effective From", "Settlement Start Date", "Settlement End Date", "Reporting Date", type="date"),
    "end_day": field("End date", "End Date", "Period End", "End Date (Inclusive)", type="date"),
    "hour": field("Hour (IST)", "Hour", "Hour of Day", type="hour"),
    "currency": field("Currency", "Currency Code", "Currency", type="currency"),
    "marketplace": field("Marketplace", "Country", "Marketplace", "Marketplace ID", "Marketplace Name", type="marketplace"),
    "ad_type": field("Ad channel", "Product", "Ad Product", "Campaign Type", "Advertising Channel", type="channel"),
    "profile": field("Advertising profile", "Profile ID", "Advertiser ID", "Profile"),
    "campaign": field("Campaign identifier", "Campaign ID", "Campaign Name", "Campaign"),
    "campaign_name": field("Campaign display name", "Campaign Name (Informational only)", "Campaign Name"),
    "group": field("Ad group identifier", "Ad Group ID", "Ad Group Name", "Ad Group"),
    "sku": field("Seller SKU", "Advertised SKU", "Seller SKU", "Merchant SKU", "SKU", "MSKU", "Seller-SKU"),
    "asin": field("ASIN", "Advertised ASIN", "Child ASIN", "(Child) ASIN", "ASIN", type="asin"),
    "ad": field("Ad identifier", "Ad ID", "Product Ad ID"),
    "term": field("Customer search term", "Customer Search Term", "Search Term", "Search Query", limit=500),
    "keyword": field("Keyword", "Keyword Text", "Keyword"),
    "match": field("Match type", "Match Type", limit=35),
    "target": field("Target expression", "Product Targeting Expression", "Resolved Product Targeting Expression", "Targeting", "Target", limit=500),
    "placement": field("Placement", "Placement", "Placement Classification"),
    "spend": field("Ad spend", "Spend", "Cost", "Ad Spend", "Total Cost", type="nonnegative_money"),
    "ad_sales": field("Total attributed sales", "Sales", "Total Sales", "Ad Sales", "Attributed Sales", type="nonnegative_money"),
    "ad_orders": field("Attributed orders", "Purchases", "Orders", "Total Orders", "Total Orders (#)", "Attributed Orders", type="count"),
    "impressions": field("Impressions", "Impressions", type="count"),
    "clicks": field("Clicks", "Clicks", type="count"),
    "budget": field("Daily budget", "Daily Budget", type="nonnegative_money"),
    "bid": field("Bid", "Bid", "Max Bid", type="nonnegative_money"),
    "entity": field("Bulk entity", "Entity", "Record Type"),
    "operation": field("Bulk operation", "Operation"),
    "record_id": field("Bulk record ID", "Record ID", "Keyword ID", "Product Targeting ID", "Ad ID", "Portfolio ID", "Placement"),
    "state": field("State", "State", "Status"),
    "sales": field("Ordered sales", "Ordered Product Sales", "Ordered Product Sales - Total", "Total Sales", type="nonnegative_money"),
    "orders": field("Order count", "Total Orders", "Orders", type="count"),
    "units": field("Units", "Units", "Units Ordered", "Quantity Purchased", "Quantity", type="count"),
    "sessions": field("Sessions", "Sessions - Total", "Sessions", type="count"),
    "page_views": field("Page views", "Page Views - Total", "Page Views", type="count"),
    "location": field("Inventory location / condition", "Fulfilment Center", "Fulfillment Center", "Warehouse", "Location", "Condition"),
    "available": field("Available inventory", "AFN Fulfillable Quantity", "Fulfillable Quantity", "Available", "Available Quantity", type="count"),
    "reserved": field("Reserved inventory", "AFN Reserved Quantity", "Reserved Quantity", "Reserved", type="count"),
    "inbound": field("Inbound inventory", "Inbound Quantity", "Inbound", type="count"),
    "settlement": field("Settlement identifier", "Settlement ID", "Settlement-ID", "Settlement"),
    "transaction": field("Transaction identifier", "Transaction ID", "Transaction-ID", "Refund ID", "Adjustment ID"),
    "transaction_type": field("Transaction type", "Transaction Type", "Transaction-Type", "Type"),
    "order": field("Order identifier", "Amazon Order ID", "Order ID", "Order-ID"),
    "line": field("Order line identifier", "Order Item ID", "Order Item Code", "Order-Item-Code", "Merchant Order Item ID"),
    "amount_type": field("Amount type", "Amount Type", "Amount-Type"),
    "component": field("Fee or cost component", "Amount Description", "Amount-Description", "Fee Type", "Cost Component", "Component"),
    "amount": field("Amount", "Amount", "Total Amount", "Transaction Amount", "Item Price", type="money"),
    "volume": field("Search query volume", "Search Query Volume", "Query Volume", "Search Volume", type="count"),
    "rank": field("Search query rank", "Search Frequency Rank", "Search Query Rank", type="count"),
    "unit_cost": field("Unit cost", "Unit Cost", "Product Cost", "Cost per Unit", "Cost", type="nonnegative_money"),
})


@dataclass(frozen=True)
class ReportSpec:
    label: str
    table: object
    family: str
    fields: tuple[str, ...]
    required: tuple[tuple[str, ...], ...]
    measures: tuple[str, ...] = ()
    channel: str | None = None


MEASURES = ("spend", "ad_sales", "impressions", "clicks", "ad_orders")
SCOPE = ("marketplace", "currency")
AD_FIELDS = ("day", "end_day", "profile", "campaign", "campaign_name", "ad_type")
SALES_FIELDS = ("day", "end_day", "sku", "asin", "sales", "orders", "units", "sessions", "page_views")


def ads(label, table, family, extra=(), require=(), channel=None):
    return ReportSpec(label, table, family, AD_FIELDS + extra + MEASURES + SCOPE,
                      (("day",), ("campaign",), *require), MEASURES, channel)


def report(label, table, family, fields, required, measures=()):
    return ReportSpec(label, table, family, fields + SCOPE, required, measures)


REPORTS = MappingProxyType({
    "sp_search_terms": ads("Sponsored Products search terms", db.search_term_metrics, "search_terms",
                           ("group", "term", "keyword", "match", "target"), (("group",), ("term",)), "SP"),
    "ad_campaigns": ads("Campaign performance", db.daily_ad_metrics, "campaigns"),
    "ad_hourly": ads("Hourly campaign performance", db.hourly_ad_metrics, "hourly_campaigns", ("hour",), (("hour",),)),
    "ad_products": ads("Advertised products", db.advertised_product_metrics, "advertised_products",
                       ("group", "sku", "asin", "ad"), (("group",), ("sku", "asin", "ad"))),
    "ad_targeting": ads("Targeting performance", db.target_metrics, "targeting",
                         ("group", "keyword", "match", "target"), (("group",), ("keyword", "target"))),
    "ad_placements": ads("Placement performance", db.placement_metrics, "placements",
                         ("placement",), (("placement",),)),
    "ad_budgets": ReportSpec("Campaign budgets", db.campaign_budgets, "budgets",
                            AD_FIELDS + ("budget", "spend") + SCOPE, (("day",), ("campaign",), ("budget",))),
    "sb_campaigns": ads("Sponsored Brands campaign performance", db.daily_ad_metrics, "campaigns", channel="SB"),
    "sd_campaigns": ads("Display campaign performance", db.daily_ad_metrics, "campaigns", channel="SD"),
    "ad_bulk": report("Amazon Ads bulk operations", db.bulk_operations, "bulk",
                      ("day", "profile", "campaign", "group", "ad_type", "entity", "operation", "record_id",
                       "state", "sku", "asin", "ad", "keyword", "match", "target", "bid", "budget"),
                      (("entity",), ("record_id", "campaign", "sku", "asin", "keyword", "target"))),
    "business": report("Business report", db.sales_metrics, "sales", SALES_FIELDS, (("day",),), SALES_FIELDS[4:]),
    "sales_traffic": report("Sales and traffic", db.sales_metrics, "sales", SALES_FIELDS, (("day",),), SALES_FIELDS[4:]),
    "inventory": report("Inventory snapshot", db.inventory_levels, "inventory",
                        ("day", "sku", "asin", "location", "available", "reserved", "inbound"),
                        (("day",), ("sku",)), ("available", "reserved", "inbound")),
    "settlements": report("Settlement details", db.settlement_transactions, "transactions",
                          ("day", "settlement", "transaction", "transaction_type", "order", "line", "sku", "amount_type", "component", "amount"),
                          (("day",), ("settlement",), ("amount",))),
    "transactions": report("Transaction details", db.settlement_transactions, "transactions",
                           ("day", "settlement", "transaction", "transaction_type", "order", "line", "sku", "amount_type", "component", "amount"),
                           (("day",), ("transaction", "order"), ("amount",))),
    "orders": report("Order lines", db.orders, "orders",
                     ("day", "order", "line", "sku", "asin", "amount", "units"),
                     (("order",), ("line", "sku")), ("amount", "units")),
    "brand_analytics": report("Brand Analytics search queries", db.brand_queries, "brand_queries",
                              ("day", "end_day", "term", "asin", "volume", "rank", "impressions", "clicks", "orders"),
                              (("day",), ("term",)), ("volume", "rank", "impressions", "clicks", "orders")),
    "search_query_performance": report("Search Query Performance", db.keyword_source_facts, "search_query_performance",
        ("day", "end_day", "term", "asin", "research_volume", "asin_impressions", "asin_clicks", "asin_purchases"),
        (("day",), ("asin",), ("term",)), ("research_volume", "asin_impressions", "asin_clicks", "asin_purchases")),
    "search_catalog_performance": report("Search Catalog Performance", db.keyword_source_facts, "search_catalog_performance",
        ("day", "end_day", "asin", "impressions", "clicks", "orders"), (("day",), ("asin",)), ("impressions", "clicks", "orders")),
    "keyword_recommendations": report("Amazon Ads keyword recommendations", db.keyword_source_facts, "keyword_recommendations",
        ("day", "end_day", "asin", "recommended_term", "suggested_bid"), (("day",), ("recommended_term",))),
    "research_catalog": report("Authorized catalog observations", db.keyword_source_facts, "research_catalog",
        ("day", "end_day", "asin", "research_title", "research_brand", "research_category"), (("day",), ("asin",)),
        ("research_title", "research_brand", "research_category")),
    "price_observations": report("Authorized price observations", db.price_observations, "prices",
        ("day", "sku", "asin", "offer_price", "offer_type", "tax_basis", "price_evidence"),
        (("day",), ("sku", "asin"), ("offer_price",), ("offer_type",), ("tax_basis",), ("price_evidence",))),
    "product_costs": report("Product costs", db.product_costs, "product_costs",
                            ("day", "sku", "asin", "component", "unit_cost"),
                            (("day",), ("sku",), ("unit_cost",))),
})
