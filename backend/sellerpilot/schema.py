"""Normalized seller data. Dates and timestamps on report facts preserve source grain."""

from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.types import TypeDecorator

from sellerpilot.db import Base

metadata = Base.metadata


class Money(TypeDecorator):
    """Decimal(18,4) on PostgreSQL and exact ten-thousandths on SQLite."""

    impl = sa.Numeric(18, 4)
    cache_ok = True

    def load_dialect_impl(self, dialect):
        return dialect.type_descriptor(sa.BigInteger() if dialect.name == "sqlite" else self.impl)

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        amount = Decimal(value)
        scaled = amount * 10_000
        if scaled != scaled.to_integral_value() or abs(scaled) >= 10**18:
            raise ValueError("Money requires at most 14 integral and 4 fractional digits")
        return int(scaled) if dialect.name == "sqlite" else amount

    def process_result_value(self, value, dialect):
        if value is None or dialect.name != "sqlite":
            return value
        return (Decimal(value) / 10_000).quantize(Decimal("0.0001"))

    def __repr__(self):
        return 'sa.Numeric(18, 4).with_variant(sa.BigInteger(), "sqlite")'


def string(name, size=180, *, required=False):
    return sa.Column(name, sa.String(size), nullable=not required)


def day(name="day", *, required=False):
    return sa.Column(name, sa.Date, nullable=not required)


def number(name):
    return sa.Column(name, sa.BigInteger)


def money(name):
    return sa.Column(name, Money())


def timestamp(name, *, required=False):
    return sa.Column(name, sa.DateTime(timezone=True), nullable=not required)


def identity(*columns):
    return sa.UniqueConstraint("account_id", *columns)


def scope_fk(column, parent):
    return sa.ForeignKeyConstraint(["account_id", column], [parent + ".account_id", parent + ".id"])


def ranked(name, parent, *, required=False):
    return sa.Column(name, sa.Integer, nullable=not required), scope_fk(name, parent)


def scoped(name, *columns):
    return sa.Table(
        name, metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("seller_accounts.id"), nullable=False, index=True),
        identity("id"), *columns,
    )


def source(name, *columns):
    return scoped(
        name, *columns,
        sa.Column("job_id", sa.Integer, nullable=False),
        sa.Column("row_no", sa.Integer, nullable=False),
        sa.ForeignKeyConstraint(
            ["account_id", "job_id", "row_no"],
            ["import_rows.account_id", "import_rows.job_id", "import_rows.row_no"],
        ),
        identity("job_id", "row_no"),
    )


marketplaces = sa.Table(
    "marketplaces", metadata,
    sa.Column("id", sa.String(2), primary_key=True),
    string("currency", 3, required=True), string("timezone", 60, required=True),
)
seller_accounts = sa.Table(
    "seller_accounts", metadata,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("marketplace_id", sa.String(2), sa.ForeignKey("marketplaces.id"), nullable=False),
    string("dataset", 12, required=True), string("seller_key", required=True), string("name", required=True),
    sa.UniqueConstraint("marketplace_id", "dataset", "seller_key"),
    sa.CheckConstraint("dataset in ('demo','manual','sandbox','production')"),
)
import_jobs = scoped(
    "import_jobs", string("kind", 42, required=True), string("filename", 200, required=True),
    string("sha256", 64, required=True), string("source_key", 64, required=True),
    string("status", 16, required=True), sa.Column("original", sa.LargeBinary, nullable=False),
    sa.Column("options", sa.JSON, nullable=False),
    timestamp("created_at", required=True), timestamp("rolled_back_at"),
    day("coverage_start"), day("coverage_end"),
    sa.Column("row_count", sa.Integer, nullable=False),
    sa.CheckConstraint("status in ('committed','rejected','rolled_back')"),
    sa.Index("ix_import_jobs_history", "account_id", "created_at"),
)
sa.Index(
    "uq_active_import_file", import_jobs.c.account_id, import_jobs.c.kind, import_jobs.c.source_key,
    unique=True, postgresql_where=import_jobs.c.status == "committed", sqlite_where=import_jobs.c.status == "committed",
)
import_rows = sa.Table(
    "import_rows", metadata,
    sa.Column("account_id", sa.Integer, primary_key=True),
    sa.Column("job_id", sa.Integer, primary_key=True),
    sa.Column("row_no", sa.Integer, primary_key=True),
    scope_fk("job_id", "import_jobs"),
    sa.Column("original", sa.JSON, nullable=False),
    sa.Column("normalized", sa.JSON, nullable=False),
)
import_keys = sa.Table(
    "import_keys", metadata,
    sa.Column("account_id", sa.Integer, primary_key=True),
    sa.Column("family", sa.String(42), primary_key=True),
    sa.Column("record_key", sa.String(64), primary_key=True),
    sa.Column("job_id", sa.Integer, nullable=False),
    sa.Column("row_no", sa.Integer, nullable=False),
    sa.ForeignKeyConstraint(
        ["account_id", "job_id", "row_no"],
        ["import_rows.account_id", "import_rows.job_id", "import_rows.row_no"],
    ),
    sa.Index("ix_import_keys_job", "account_id", "job_id"),
)
import_errors = scoped(
    "import_errors", *ranked("job_id", "import_jobs", required=True),
    number("row_no"), string("field", 80), string("message", 250, required=True),
    sa.Index("ix_import_errors_job", "account_id", "job_id"),
)
audit_history = scoped(
    "audit_history", *ranked("job_id", "import_jobs"), string("event", 60, required=True),
    string("actor", required=True), timestamp("created_at", required=True),
    sa.Column("detail", sa.JSON, nullable=False),
    sa.Index("ix_audit_history_time", "account_id", "created_at"),
)

advertising_profiles = scoped("advertising_profiles", string("profile_key", required=True), identity("profile_key"))
asins = scoped("asins", string("asin", 10, required=True), identity("asin"))
products = scoped("products", string("product_key", required=True), string("title"), identity("product_key"))
skus = scoped(
    "skus", string("sku", required=True), *ranked("product_id", "products"),
    *ranked("asin_id", "asins"), identity("sku"),
)
product_variations = scoped(
    "product_variations", *ranked("parent_id", "products", required=True),
    *ranked("child_id", "products", required=True), string("theme"),
    identity("parent_id", "child_id"), sa.CheckConstraint("parent_id <> child_id"),
)
product_costs = source(
    "product_costs", *ranked("sku_id", "skus", required=True), day("effective_from", required=True),
    money("unit_cost"), string("component"), string("currency", 3, required=True),
    sa.Index("ix_product_cost_lookup", "account_id", "sku_id", "effective_from"),
)
profit_cost_profiles = scoped(
    "profit_cost_profiles", *ranked("sku_id", "skus", required=True), day("effective_from", required=True),
    sa.Column("configuration", sa.JSON, nullable=False), timestamp("created_at", required=True),
    sa.Index("ix_profit_profiles_lookup", "account_id", "sku_id", "effective_from", "id"),
)

campaigns = scoped(
    "campaigns", *ranked("profile_id", "advertising_profiles", required=True),
    string("ad_type", 4, required=True), string("campaign_key", required=True),
    identity("profile_id", "ad_type", "campaign_key"),
)
ad_groups = scoped(
    "ad_groups", *ranked("campaign_id", "campaigns", required=True),
    string("group_key", required=True), identity("campaign_id", "group_key"),
)
advertised_products = scoped(
    "advertised_products", *ranked("ad_group_id", "ad_groups", required=True),
    *ranked("sku_id", "skus"), *ranked("asin_id", "asins"), string("ad_key", required=True),
    identity("ad_group_id", "ad_key"),
)
keywords = scoped(
    "keywords", *ranked("ad_group_id", "ad_groups", required=True), string("keyword", required=True),
    string("match_type", 35, required=True), identity("ad_group_id", "keyword", "match_type"),
)
search_terms = scoped("search_terms", string("term", 500, required=True), identity("term"))
product_targets = scoped(
    "product_targets", *ranked("ad_group_id", "ad_groups", required=True),
    string("expression", 500, required=True), identity("ad_group_id", "expression"),
)
negative_keywords = scoped(
    "negative_keywords", *ranked("campaign_id", "campaigns", required=True), *ranked("ad_group_id", "ad_groups"),
    string("keyword", required=True), string("match_type", 35, required=True), string("scope_key", required=True),
    identity("campaign_id", "scope_key", "keyword", "match_type"),
)
negative_product_targets = scoped(
    "negative_product_targets", *ranked("campaign_id", "campaigns", required=True),
    *ranked("ad_group_id", "ad_groups"), string("expression", 500, required=True), string("scope_key", required=True),
    identity("campaign_id", "scope_key", "expression"),
)
placements = scoped("placements", string("placement", required=True), identity("placement"))

def ad_measurements():
    return (
        day(required=True), day("end_day", required=True), sa.Column("attribution_days", sa.SmallInteger),
        string("attribution_basis", 12, required=True),
        string("currency", 3, required=True), money("spend"), money("sales"),
        number("impressions"), number("clicks"), number("orders"),
        sa.CheckConstraint("end_day >= day"),
        sa.CheckConstraint("attribution_days is null or attribution_days between 1 and 30"),
        sa.CheckConstraint("attribution_basis in ('click','view','mixed','unspecified')"),
        sa.CheckConstraint("spend >= 0 and sales >= 0 and impressions >= 0 and clicks >= 0 and orders >= 0"),
    )


daily_ad_metrics = source(
    "daily_ad_metrics", *ranked("campaign_id", "campaigns", required=True), string("campaign_name"),
    *ad_measurements(), sa.Index("ix_daily_ads_lookup", "account_id", "day", "attribution_days"),
)
hourly_ad_metrics = source(
    "hourly_ad_metrics", *ranked("campaign_id", "campaigns", required=True), string("campaign_name"),
    sa.Column("hour", sa.SmallInteger, nullable=False), sa.CheckConstraint("hour between 0 and 23"),
    *ad_measurements(), sa.Index("ix_hourly_ads_lookup", "account_id", "day", "hour"),
)
search_term_metrics = source(
    "search_term_metrics", *ranked("campaign_id", "campaigns", required=True),
    *ranked("ad_group_id", "ad_groups", required=True), *ranked("term_id", "search_terms", required=True),
    *ranked("keyword_id", "keywords"), *ranked("target_id", "product_targets"), *ad_measurements(),
    sa.Index("ix_search_term_date", "account_id", "day"),
)
target_metrics = source(
    "target_metrics", *ranked("campaign_id", "campaigns", required=True),
    *ranked("ad_group_id", "ad_groups", required=True), *ranked("keyword_id", "keywords"),
    *ranked("target_id", "product_targets"), *ad_measurements(),
    sa.Index("ix_target_date", "account_id", "day"),
)
advertised_product_metrics = source(
    "advertised_product_metrics", *ranked("campaign_id", "campaigns", required=True),
    *ranked("advertised_id", "advertised_products", required=True), *ad_measurements(),
    sa.Index("ix_advertised_product_date", "account_id", "day"),
)
placement_metrics = source(
    "placement_metrics", *ranked("campaign_id", "campaigns", required=True),
    *ranked("placement_id", "placements", required=True), *ad_measurements(),
    sa.Index("ix_placement_date", "account_id", "day"),
)
campaign_budgets = source(
    "campaign_budgets", *ranked("campaign_id", "campaigns", required=True), day(required=True), day("end_day", required=True),
    money("daily_budget"), money("spend"), string("currency", 3, required=True),
)
bulk_operations = source(
    "bulk_operations", *ranked("profile_id", "advertising_profiles", required=True),
    *ranked("campaign_id", "campaigns"), *ranked("ad_group_id", "ad_groups"),
    *ranked("negative_keyword_id", "negative_keywords"), *ranked("negative_target_id", "negative_product_targets"),
    *ranked("keyword_id", "keywords"), *ranked("target_id", "product_targets"),
    *ranked("advertised_id", "advertised_products"),
    day(), string("entity", required=True), string("operation"), string("record_id"), string("state"),
    money("bid"), money("daily_budget"), string("currency", 3, required=True),
)
sales_metrics = source(
    "sales_metrics", day(required=True), day("end_day", required=True),
    *ranked("sku_id", "skus"), *ranked("asin_id", "asins"), string("currency", 3, required=True),
    money("sales"), number("orders"), number("units"), number("sessions"), number("page_views"),
    sa.CheckConstraint("end_day >= day"), sa.Index("ix_sales_lookup", "account_id", "day"),
)
sales_orders = scoped("sales_orders", string("order_key", required=True), identity("order_key"))
orders = source(
    "orders", *ranked("order_id", "sales_orders", required=True), string("line_key", required=True),
    *ranked("sku_id", "skus"), day(), number("units"), money("amount"), string("currency", 3, required=True),
    sa.Index("ix_orders_lookup", "account_id", "order_id"),
)
settlements = scoped("settlements", string("settlement_key", required=True), identity("settlement_key"))
settlement_transactions = source(
    "settlement_transactions", *ranked("settlement_id", "settlements"),
    *ranked("sku_id", "skus"), *ranked("order_id", "sales_orders"), day(required=True), string("transaction_key"),
    string("transaction_type"), string("amount_type"), string("component"), money("amount"),
    string("currency", 3, required=True), sa.Index("ix_settlement_transactions_lookup", "account_id", "day"),
)
refunds = scoped(
    "refunds", *ranked("transaction_id", "settlement_transactions", required=True),
    *ranked("order_id", "sales_orders"), money("amount"), identity("transaction_id"),
)
fee_components = scoped(
    "fee_components", *ranked("transaction_id", "settlement_transactions", required=True),
    string("component", required=True), money("amount"), identity("transaction_id"),
)
inventory_levels = source(
    "inventory_levels", *ranked("sku_id", "skus", required=True), day(required=True),
    string("location", required=True), number("available"), number("reserved"), number("inbound"),
    sa.Index("ix_inventory_lookup", "account_id", "sku_id", "day"),
)
listing_versions = scoped(
    "listing_versions", *ranked("sku_id", "skus", required=True), sa.Column("version", sa.Integer, nullable=False),
    string("title", 500), sa.Column("attributes", sa.JSON, nullable=False),
    timestamp("created_at", required=True), identity("sku_id", "version"),
)
competitor_observations = scoped(
    "competitor_observations", *ranked("asin_id", "asins", required=True),
    timestamp("observed_at", required=True), string("source", required=True), money("price"),
    string("currency", 3, required=True), string("availability"), identity("asin_id", "observed_at", "source"),
)
brand_queries = source(
    "brand_queries", *ranked("term_id", "search_terms", required=True), *ranked("asin_id", "asins"),
    day(required=True), day("end_day", required=True), number("query_volume"), number("query_rank"),
    number("impressions"), number("clicks"), number("orders"),
    sa.Index("ix_brand_queries_lookup", "account_id", "day"),
)

price_observations = source(
    "price_observations", *ranked("sku_id", "skus"), *ranked("asin_id", "asins"), day(required=True),
    money("price"), string("currency", 3, required=True), string("offer_type", 12, required=True),
    string("tax_basis", 12, required=True), string("evidence", 180, required=True),
    sa.CheckConstraint("(sku_id is null) <> (asin_id is null)"), sa.CheckConstraint("price > 0"),
    sa.Index("ix_price_history", "account_id", "sku_id", "asin_id", "day"),
)

keyword_source_facts = source(
    "keyword_source_facts", *ranked("term_id", "search_terms"), *ranked("asin_id", "asins"),
    day(required=True), day("end_day", required=True), number("query_volume"),
    number("impressions"), number("clicks"), number("orders"),
    string("title", 500), string("brand"), string("category"), money("suggested_bid"),
    sa.CheckConstraint("end_day >= day"), sa.Index("ix_keyword_source_lookup", "account_id", "asin_id", "day"),
)

automation_policies = scoped(
    "automation_policies", string("policy_key", required=True), string("status", 30, required=True),
    sa.Column("configuration", sa.JSON, nullable=False), identity("policy_key"),
)
daypart_jobs = scoped(
    "daypart_jobs", *ranked("campaign_id", "campaigns", required=True),
    *ranked("policy_id", "automation_policies", required=True),
    number("revision"), timestamp("slot", required=True), timestamp("expires", required=True),
    string("status", 24, required=True), number("multiplier"),
    string("reason", 220, required=True), timestamp("recorded_at", required=True),
    sa.Column("import_jobs", sa.JSON, nullable=False),
    identity("campaign_id", "slot", "revision"),
    sa.CheckConstraint("status in ('simulated','pending','blocked','missed','expired','superseded')"),
    sa.Index("ix_daypart_jobs_history", "account_id", "campaign_id", "slot"),
)

automation_schedules = scoped(
    "automation_schedules", *ranked("policy_id", "automation_policies", required=True),
    string("timezone", 60, required=True), string("schedule", required=True),
    sa.Column("enabled", sa.Boolean, nullable=False), identity("policy_id", "timezone", "schedule"),
)
optimization_recommendations = scoped(
    "optimization_recommendations", *ranked("policy_id", "automation_policies"),
    *ranked("campaign_id", "campaigns"), string("kind", required=True),
    timestamp("created_at", required=True), sa.Column("proposal", sa.JSON, nullable=False),
)

recommendation_reviews = scoped(
    "recommendation_reviews", string("item_key", 180, required=True), string("fingerprint", 64, required=True),
    string("state", 24, required=True), sa.Column("revision", sa.Integer, nullable=False),
    sa.Column("note", sa.Text, nullable=False), timestamp("snoozed_until"),
    timestamp("updated_at", required=True), sa.Column("snapshot", sa.JSON, nullable=False),
    identity("item_key"),
)
amc_records = scoped(
    "amc_records", string("kind", 20, required=True), string("record_key", 40, required=True),
    string("state", 24, required=True), sa.Column("revision", sa.Integer, nullable=False),
    sa.Column("payload", sa.JSON, nullable=False), timestamp("created_at", required=True),
    timestamp("updated_at", required=True), identity("kind", "record_key"),
    sa.Index("ix_amc_records_history", "account_id", "kind", "updated_at"),
)
security_users = scoped(
    "security_users", string("username", 64, required=True), string("email", 320), string("full_name", 160), string("role", 16, required=True),
    string("password_hash", 256, required=True), sa.Column("totp_envelope", sa.LargeBinary, nullable=False),
    sa.Column("password_history", sa.JSON, nullable=False),
    sa.Column("changed", sa.BigInteger, nullable=False), sa.Column("totp_step", sa.BigInteger, nullable=False),
    sa.Column("failures", sa.Integer, nullable=False), sa.Column("locked_until", sa.BigInteger, nullable=False),
    sa.Column("active", sa.Boolean, nullable=False), sa.Column("approved", sa.Boolean, nullable=False, server_default=sa.true()),
    timestamp("created_at"), timestamp("last_login"), identity("username"),
    sa.CheckConstraint("role in ('owner','operator','viewer')"),
)
security_sessions = scoped(
    "security_sessions", *ranked("user_id", "security_users", required=True), string("token_digest", 64, required=True),
    sa.Column("created", sa.BigInteger, nullable=False), sa.Column("seen", sa.BigInteger, nullable=False),
    sa.Column("rotation_only", sa.Boolean, nullable=False), sa.UniqueConstraint("token_digest"),
    sa.Index("ix_security_sessions_user", "account_id", "user_id"),
)
security_vault = scoped(
    "security_vault", string("name", 48, required=True), sa.Column("envelope", sa.LargeBinary, nullable=False),
    sa.Column("rotated", sa.BigInteger, nullable=False), identity("name"),
)
security_password_resets = scoped(
    "security_password_resets", *ranked("user_id", "security_users", required=True),
    string("token_digest", 64, required=True), timestamp("created_at", required=True),
    timestamp("expires_at", required=True), timestamp("used_at"), string("method", 24, required=True),
    identity("token_digest"), sa.Index("ix_security_resets_expiry", "account_id", "expires_at"),
)
security_recovery_codes = scoped(
    "security_recovery_codes", *ranked("user_id", "security_users", required=True),
    string("code_digest", 64, required=True), timestamp("created_at", required=True),
    timestamp("used_at"), identity("code_digest"),
)
approval_requests = scoped(
    "approval_requests", *ranked("recommendation_id", "optimization_recommendations", required=True),
    string("state", 24, required=True), timestamp("requested_at", required=True),
    timestamp("decided_at"), string("decided_by"),
)
execution_records = scoped(
    "execution_records", *ranked("approval_id", "approval_requests", required=True),
    string("idempotency_key", required=True), string("state", 24, required=True),
    timestamp("created_at", required=True), timestamp("completed_at"),
    string("provider_receipt"), identity("idempotency_key"),
)
notification_preferences = scoped(
    "notification_preferences", string("event", required=True), string("channel", 32, required=True),
    sa.Column("enabled", sa.Boolean, nullable=False), identity("event", "channel"),
)

report_templates = scoped(
    "report_templates", string("name", 100, required=True), sa.Column("revision", sa.Integer, nullable=False),
    sa.Column("spec", sa.JSON, nullable=False), sa.Column("schedule", sa.JSON, nullable=False),
    timestamp("schedule_from", required=True), timestamp("updated_at", required=True), identity("name"),
)
report_runs = scoped(
    "report_runs", *ranked("template_id", "report_templates", required=True), timestamp("slot", required=True),
    string("status", 20, required=True), sa.Column("attempt", sa.Integer, nullable=False),
    timestamp("lease_until", required=True), timestamp("finished_at"), sa.Column("spec", sa.JSON, nullable=False),
    sa.Column("snapshot", sa.JSON), string("error", 120), identity("template_id", "slot"),
    sa.CheckConstraint("status in ('running','complete','failed','missed')"),
    sa.Index("ix_report_runs_scope_status", "account_id", "status", "slot"),
)
report_alerts = scoped(
    "report_alerts", string("kind", 32, required=True), string("subject", 180, required=True),
    string("fingerprint", 64, required=True), string("title", 180, required=True), string("detail", 500, required=True),
    string("path", 60, required=True), timestamp("created_at", required=True), timestamp("read_at"),
    sa.Column("deliveries", sa.JSON, nullable=False), identity("fingerprint"),
    sa.Index("ix_report_alerts_scope_kind", "account_id", "kind", "subject", "created_at"),
)
external_api_connections = scoped(
    "external_api_connections", string("provider", 40, required=True), string("state", 24, required=True),
    timestamp("last_sync_at"), string("reference"), identity("provider"),
    sa.Column("revision", sa.Integer, nullable=False, server_default="0"),
    sa.Column("configuration", sa.JSON),
    timestamp("last_verified_at"),
)
integration_jobs = scoped(
    "integration_jobs", string("request_key", 40, required=True), string("kind", 20, required=True),
    string("source", 24, required=True), string("state", 24, required=True),
    sa.Column("cursor", sa.BigInteger, nullable=False), sa.Column("summary", sa.JSON, nullable=False),
    timestamp("finished_at", required=True), identity("request_key"),
    sa.Index("ix_integration_jobs_history", "account_id", "source", "kind", "id"),
)
