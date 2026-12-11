"""Transactional report provenance, scoped dimensions and report projections."""

from datetime import datetime, timezone
from hashlib import sha256
from itertools import islice

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

import sellerpilot.schema as db
from sellerpilot.config import CURRENCY, MARKETPLACE, Mode
from sellerpilot.report_parser import MAX_ISSUES, Issue, ParsedReport, json_value
from sellerpilot.report_specs import REPORTS

BRAND_KEY = "bold-and-brew"
HISTORY_COLUMNS = tuple(
    db.import_jobs.c[key] for key in (
        "id", "kind", "filename", "sha256", "status", "created_at", "rolled_back_at",
        "coverage_start", "coverage_end", "row_count",
    )
)


class ImportConflict(ValueError):
    def __init__(self, message, job_id=None):
        super().__init__(message)
        self.job_id = job_id


def groups_of(records, size=400):
    items = iter(records)
    while batch := list(islice(items, size)):
        yield batch


def find_account(session, mode: Mode):
    return session.scalar(sa.select(db.seller_accounts.c.id).where(
        db.seller_accounts.c.dataset == mode.value,
        db.seller_accounts.c.marketplace_id == MARKETPLACE,
        db.seller_accounts.c.seller_key == BRAND_KEY,
    ))


def locked_account(session, mode: Mode):
    sqlite = session.bind.dialect.name == "sqlite"
    if sqlite:
        session.execute(sa.text("BEGIN IMMEDIATE"))
    insert = sqlite_insert if sqlite else pg_insert
    session.execute(insert(db.marketplaces).values(
        id=MARKETPLACE, currency=CURRENCY, timezone="Asia/Kolkata"
    ).on_conflict_do_nothing())
    session.execute(insert(db.seller_accounts).values(
        marketplace_id=MARKETPLACE, dataset=mode.value, seller_key=BRAND_KEY, name="Bold & Brew"
    ).on_conflict_do_nothing())
    account = find_account(session, mode)
    session.execute(sa.select(db.seller_accounts.c.id).where(db.seller_accounts.c.id == account).with_for_update())
    return account


def file_identity(content, sheet):
    digest = sha256(content).hexdigest()
    source = sha256((digest + "\0" + (sheet or "")).encode()).hexdigest()
    return digest, source


def find_duplicate(session, account, kind, source_key):
    table = db.import_jobs
    return session.scalar(sa.select(table.c.id).where(
        table.c.account_id == account, table.c.kind == kind, table.c.source_key == source_key,
        table.c.status == "committed",
    ))


def active_keys(session, account, family, rows):
    matches = {}
    table = db.import_keys
    for batch in groups_of(row.key for row in rows):
        matches.update(session.execute(sa.select(table.c.record_key, table.c.job_id).where(
            table.c.account_id == account, table.c.family == family, table.c.record_key.in_(batch),
        )).all())
    return matches


class Dimensions:
    def __init__(self, session, account):
        self.session = session
        self.account = account
        self.cache = {}

    def id(self, table, identity, **new_fields):
        token = (table.name, tuple(identity.items()))
        if token not in self.cache:
            clauses = [table.c.account_id == self.account]
            clauses += [table.c[key] == value for key, value in identity.items()]
            identifier = self.session.scalar(sa.select(table.c.id).where(*clauses))
            if identifier is None:
                identifier = self.session.scalar(table.insert().values(
                    account_id=self.account, **identity, **new_fields
                ).returning(table.c.id))
            self.cache[token] = identifier
        return self.cache[token]

    def commerce(self, values):
        asin = values.get("asin")
        sku = values.get("sku")
        asin_id = self.id(db.asins, {"asin": asin}) if asin else None
        sku_id = None
        if sku:
            key = ("asin:" + asin) if asin else ("sku:" + sku)
            product_id = self.id(db.products, {"product_key": key})
            sku_id = self.id(db.skus, {"sku": sku}, product_id=product_id, asin_id=asin_id)
        return sku_id, asin_id

    def ads(self, values):
        profile = self.id(db.advertising_profiles, {"profile_key": values["profile"]})
        campaign = group = None
        if values.get("campaign"):
            campaign = self.id(db.campaigns, {"profile_id": profile, "ad_type": values["ad_type"],
                                             "campaign_key": values["campaign"]})
        if values.get("group") and campaign:
            group = self.id(db.ad_groups, {"campaign_id": campaign, "group_key": values["group"]})
        return profile, campaign, group

    def advertising_items(self, values, group, sku, asin):
        keyword = target = advertised = None
        if group and values.get("keyword"):
            keyword = self.id(db.keywords, {"ad_group_id": group, "keyword": values["keyword"],
                                            "match_type": values.get("match") or "unspecified"})
        if group and values.get("target"):
            target = self.id(db.product_targets, {"ad_group_id": group, "expression": values["target"]})
        if group and (values.get("ad") or sku or asin):
            key = values.get("ad") or ("sku:" + values["sku"] if sku else "asin:" + values["asin"])
            advertised = self.id(db.advertised_products, {"ad_group_id": group, "ad_key": key},
                                 sku_id=sku, asin_id=asin)
        return keyword, target, advertised


def project_ads(table, values, dimensions, sku, asin):
    profile, campaign, group = dimensions.ads(values)
    if table is db.bulk_operations:
        entity = values["entity"]
        negative_keyword = negative_target = None
        scope = f"group:{group}" if group is not None else "campaign"
        negative = entity.startswith(("negative", "campaign negative"))
        keyword, target, advertised = (None, None, None) if negative else dimensions.advertising_items(values, group, sku, asin)
        if negative and "target" in entity:
            negative_target = dimensions.id(db.negative_product_targets, {
                "campaign_id": campaign, "scope_key": scope, "expression": values["target"],
            }, ad_group_id=group)
        elif negative:
            negative_keyword = dimensions.id(db.negative_keywords, {
                "campaign_id": campaign, "scope_key": scope, "keyword": values["keyword"],
                "match_type": values.get("match") or "unspecified",
            }, ad_group_id=group)
        return dict(
            profile_id=profile, campaign_id=campaign, ad_group_id=group, entity=entity,
            day=values.get("day"), operation=values.get("operation"), record_id=values.get("record_id"),
            state=values.get("state"), bid=values.get("bid"), daily_budget=values.get("budget"),
            negative_keyword_id=negative_keyword, negative_target_id=negative_target,
            keyword_id=keyword, target_id=target, advertised_id=advertised,
        )
    keyword, target, advertised = dimensions.advertising_items(values, group, sku, asin)
    base = dict(campaign_id=campaign, day=values["day"], end_day=values["end_day"], spend=values.get("spend"))
    if table is db.campaign_budgets:
        return dict(base, daily_budget=values["budget"])
    base.update(
        attribution_days=values["attribution_days"], attribution_basis=values["attribution_basis"],
        sales=values.get("ad_sales"), orders=values.get("ad_orders"),
        impressions=values.get("impressions"), clicks=values.get("clicks"),
    )
    if table in (db.daily_ad_metrics, db.hourly_ad_metrics):
        base["campaign_name"] = values.get("campaign_name")
        if table is db.hourly_ad_metrics:
            base["hour"] = values["hour"]
    elif table is db.advertised_product_metrics:
        base["advertised_id"] = advertised
    elif table is db.placement_metrics:
        base["placement_id"] = dimensions.id(db.placements, {"placement": values["placement"]})
    else:
        base.update(ad_group_id=group, keyword_id=keyword, target_id=target)
        if table is db.search_term_metrics:
            base["term_id"] = dimensions.id(db.search_terms, {"term": values["term"]})
    return base


def project_commerce(table, values, dimensions, sku, asin):
    if table is db.price_observations:
        return dict(sku_id=sku, asin_id=asin, day=values["day"], price=values["offer_price"],
                    offer_type=values["offer_type"], tax_basis=values["tax_basis"], evidence=values["price_evidence"])
    if table is db.keyword_source_facts:
        term = values.get("term") or values.get("recommended_term")
        return dict(asin_id=asin, term_id=dimensions.id(db.search_terms, {"term": term}) if term else None,
                    day=values["day"], end_day=values["end_day"], query_volume=values.get("research_volume"),
                    impressions=values.get("asin_impressions", values.get("impressions")),
                    clicks=values.get("asin_clicks", values.get("clicks")), orders=values.get("asin_purchases", values.get("orders")),
                    title=values.get("research_title"), brand=values.get("research_brand"), category=values.get("research_category"),
                    suggested_bid=values.get("suggested_bid"))
    if table is db.sales_metrics:
        keys = ("day", "end_day", "sales", "orders", "units", "sessions", "page_views")
        return dict({key: values.get(key) for key in keys}, sku_id=sku, asin_id=asin)
    if table is db.inventory_levels:
        keys = ("day", "location", "available", "reserved", "inbound")
        return dict({key: values.get(key) for key in keys}, sku_id=sku)
    if table is db.product_costs:
        return dict(sku_id=sku, effective_from=values["day"],
                    unit_cost=values["unit_cost"], component=values.get("component"))
    if table is db.brand_queries:
        keys = ("day", "end_day", "impressions", "clicks", "orders")
        return dict(
            {key: values.get(key) for key in keys}, asin_id=asin,
            term_id=dimensions.id(db.search_terms, {"term": values["term"]}),
            query_volume=values.get("volume"), query_rank=values.get("rank"),
        )
    order = dimensions.id(db.sales_orders, {"order_key": values["order"]}) if values.get("order") else None
    if table is db.orders:
        return dict(order_id=order, line_key=values.get("line") or "sku:" + values["sku"],
                    sku_id=sku, day=values.get("day"), units=values.get("units"), amount=values.get("amount"))
    settlement = dimensions.id(db.settlements, {"settlement_key": values["settlement"]}) if values.get("settlement") else None
    keys = ("day", "transaction_type", "amount_type", "component", "amount")
    return dict({key: values.get(key) for key in keys}, settlement_id=settlement, sku_id=sku,
                order_id=order, transaction_key=values.get("transaction"))


def write_projections(session, account, job, spec, rows):
    dimensions = Dimensions(session, account)
    table = spec.table
    records = []
    for row in rows:
        values = row.values
        sku, asin = dimensions.commerce(values)
        project = project_ads if "ad_type" in spec.fields else project_commerce
        projection = project(table, values, dimensions, sku, asin)
        if "currency" in table.c:
            projection["currency"] = values["currency"]
        records.append(dict(projection, account_id=account, job_id=job, row_no=row.row_no))
    if not records:
        return
    if table is not db.settlement_transactions:
        session.execute(table.insert(), records)
        return
    # Refunds and fees retain their settlement transaction as the exact parent line.
    transactions = session.execute(table.insert().returning(table.c.id, table.c.row_no), records)
    ids = {row_no: identifier for identifier, row_no in transactions}
    for record in records:
        parent = dict(account_id=account, transaction_id=ids[record["row_no"]], amount=record["amount"])
        if "refund" in (record.get("transaction_type") or "").lower():
            session.execute(db.refunds.insert().values(**parent, order_id=record["order_id"]))
        amount_type = (record.get("amount_type") or "").lower()
        if "fee" in amount_type and record.get("component"):
            session.execute(db.fee_components.insert().values(**parent, component=record["component"]))


def audit(session, account, job, event, count):
    session.execute(db.audit_history.insert().values(
        account_id=account, job_id=job, event=event, actor="local-operator",
        created_at=datetime.now(timezone.utc), detail={"row_count": count},
    ))


def utc_history(row):
    record = dict(row)
    for key in ("created_at", "rolled_back_at"):
        when = record[key]
        if when and when.tzinfo is None:
            record[key] = when.replace(tzinfo=timezone.utc)
    return record


class ImportRepository:
    def __init__(self, engine, dataset=Mode.MANUAL):
        self.engine = engine
        self.dataset = dataset

    def duplicates(self, filename_bytes, options, parsed):
        _, source_key = file_identity(filename_bytes, parsed.raw.sheet)
        family = REPORTS[options.kind].family
        with Session(self.engine) as session:
            account = find_account(session, self.dataset)
            if account is None:
                return None, {}
            return (find_duplicate(session, account, options.kind, source_key),
                    active_keys(session, account, family, parsed.rows))

    def commit(self, filename, content, options, parsed: ParsedReport, *, seed=False):
        if seed and self.dataset is not Mode.DEMO:
            raise ValueError("Seed writes require the Demo account")
        digest, source_key = file_identity(content, parsed.raw.sheet)
        spec = REPORTS[options.kind]
        with Session(self.engine) as session, session.begin():
            account = locked_account(session, self.dataset)
            duplicate = find_duplicate(session, account, options.kind, source_key)
            if duplicate:
                if seed:
                    return None
                raise ImportConflict("This file and worksheet have already been committed", duplicate)
            overlaps = active_keys(session, account, spec.family, parsed.rows)
            records = parsed.rows
            issues, error_count = list(parsed.issues), parsed.error_count
            if seed:
                if issues:
                    raise ValueError("Invalid synthetic report fixture")
                records = [row for row in records if row.key not in overlaps]
                if not records:
                    return None
            else:
                for row in records:
                    if row.key in overlaps:
                        if len(issues) < MAX_ISSUES:
                            issues.append(Issue(row.row_no, None, f"Record overlaps committed import #{overlaps[row.key]}"))
                        error_count += 1
            status = "rejected" if error_count else "committed"
            coverage_start, coverage_end = parsed.coverage
            metadata = options.model_dump(mode="json")
            metadata.update(sheet=parsed.raw.sheet, mapping=parsed.mapping, headers=parsed.raw.headers,
                            error_count=error_count, reported_periods=parsed.reported_periods,
                            projected_rows=len(records) if status == "committed" else 0)
            job = session.scalar(db.import_jobs.insert().values(
                account_id=account, kind=options.kind, filename=filename, sha256=digest,
                source_key=source_key, status=status, original=content, options=metadata,
                row_count=len(parsed.raw.rows), created_at=datetime.now(timezone.utc),
                coverage_start=coverage_start, coverage_end=coverage_end,
            ).returning(db.import_jobs.c.id))
            if issues:
                session.execute(db.import_errors.insert(), [
                    dict(account_id=account, job_id=job, row_no=item.row_no, field=item.field, message=item.message[:250])
                    for item in issues
                ])
            if status == "committed":
                session.execute(db.import_rows.insert(), [
                    dict(account_id=account, job_id=job, row_no=row.row_no, original=row.original,
                         normalized={k: json_value(v) for k, v in row.values.items()})
                    for row in records
                ])
                session.execute(db.import_keys.insert(), [
                    dict(account_id=account, family=spec.family, record_key=row.key, job_id=job, row_no=row.row_no)
                    for row in records
                ])
                write_projections(session, account, job, spec, records)
            audit(session, account, job, "report_" + status, len(records))
            return {"id": job, "status": status, "row_count": len(parsed.raw.rows), "error_count": error_count,
                    "projected_rows": metadata["projected_rows"], "coverage_start": coverage_start, "coverage_end": coverage_end}

    def history(self, limit, offset):
        with Session(self.engine) as session:
            account = find_account(session, self.dataset)
            jobs = db.import_jobs.c
            query = sa.select(*HISTORY_COLUMNS).where(jobs.account_id == account)
            return [utc_history(row) for row in session.execute(
                query.order_by(jobs.created_at.desc(), jobs.id.desc()).limit(limit).offset(offset)
            ).mappings()]

    def detail(self, job):
        with Session(self.engine) as session:
            account = find_account(session, self.dataset)
            table = db.import_jobs.c
            item = session.execute(sa.select(*HISTORY_COLUMNS, table.options).where(
                table.account_id == account, table.id == job
            )).mappings().one_or_none()
            if item is None:
                return None
            errors = db.import_errors.c
            issues = session.execute(sa.select(errors.row_no, errors.field, errors.message).where(
                errors.account_id == account, errors.job_id == job
            ).order_by(errors.id)).mappings()
            return dict(utc_history(item), issues=[dict(issue) for issue in issues])

    def original(self, job):
        with Session(self.engine) as session:
            account = find_account(session, self.dataset)
            table = db.import_jobs.c
            return session.execute(sa.select(table.filename, table.original).where(
                table.account_id == account, table.id == job, sa.func.length(table.original) > 0,
            )).one_or_none()

    def rollback(self, job):
        with Session(self.engine) as session, session.begin():
            account = locked_account(session, self.dataset)
            jobs = db.import_jobs
            selector = (jobs.c.account_id == account, jobs.c.id == job)
            item = session.execute(sa.select(jobs.c.kind, jobs.c.status, jobs.c.row_count).where(*selector)).one_or_none()
            if item is None:
                return None
            if item.status == "rolled_back":
                return {"id": job, "status": "rolled_back"}
            if item.status != "committed":
                raise ImportConflict("Only committed imports can be rolled back", job)
            table = REPORTS[item.kind].table
            if table is db.settlement_transactions:
                ids = sa.select(table.c.id).where(table.c.account_id == account, table.c.job_id == job)
                for child in (db.refunds, db.fee_components):
                    session.execute(child.delete().where(child.c.account_id == account, child.c.transaction_id.in_(ids)))
            session.execute(table.delete().where(table.c.account_id == account, table.c.job_id == job))
            keys = db.import_keys
            session.execute(keys.delete().where(keys.c.account_id == account, keys.c.job_id == job))
            session.execute(jobs.update().where(*selector).values(
                status="rolled_back", rolled_back_at=datetime.now(timezone.utc),
            ))
            audit(session, account, job, "report_rolled_back", item.row_count)
            return {"id": job, "status": "rolled_back"}
