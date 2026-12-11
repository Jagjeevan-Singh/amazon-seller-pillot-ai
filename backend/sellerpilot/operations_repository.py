"""Scoped stock, sales, price and monitored catalog records."""
from collections import defaultdict
from datetime import timedelta

import sqlalchemy as sa

from sellerpilot import schema as db
from sellerpilot.domain.operations import StockPolicy, forecast
from sellerpilot.listing_repository import products

STOCK = "inventory:"
WATCH = "competitor-watch:"
PRICE = "price-review:"


def configuration(session, account, key):
    table = db.automation_policies.c
    return session.execute(sa.select(table.id, table.configuration).where(
        table.account_id == account, table.policy_key == key)).mappings().one_or_none()


def set_configuration(session, account, key, values):
    row = configuration(session, account, key)
    table = db.automation_policies
    if row:
        session.execute(table.update().where(table.c.account_id == account, table.c.id == row["id"])
                        .values(configuration=values))
    else:
        session.execute(table.insert().values(account_id=account, policy_key=key,
                                              status="ready", configuration=values))


def configurations(session, account, prefix):
    table = db.automation_policies.c
    return session.execute(sa.select(table.policy_key, table.configuration)
                           .where(table.account_id == account, table.policy_key.startswith(prefix))
                           .order_by(table.id.desc())).all()


def committed(table):
    job = db.import_jobs.c
    c = table.c
    return (table.join(db.import_jobs, sa.and_(job.id == c.job_id, job.account_id == c.account_id)),
            job.status == "committed")


def stock_series(session, account, today):
    t = db.inventory_levels
    c = t.c
    source, active = committed(t)
    snapshots = defaultdict(lambda: defaultdict(list))
    query = sa.select(c.sku_id, c.day, c.location, c.available, c.reserved, c.inbound,
                      c.job_id, c.row_no).select_from(source).where(
        c.account_id == account, active, c.day.between(today - timedelta(days=60), today))
    for row in session.execute(query):
        snapshots[row.sku_id][row.day].append(row)
    result = defaultdict(dict)
    for sku_id, days in snapshots.items():
        for day, entries in days.items():
            # An aggregate wins over location slices. Ambiguous locations are not summed.
            chosen = next((row for row in entries if row.location.casefold() in {"unspecified", "all", "total"}), None)
            aggregate_count = sum(row.location.casefold() in {"unspecified", "all", "total"} for row in entries)
            if aggregate_count > 1:
                values = None
            else:
                values = chosen or (entries[0] if len(entries) == 1 else None)
            result[sku_id][day] = {
                "day": day, "location": values.location if values else "Multiple locations · unverified total",
                "available": values.available if values else None, "reserved": values.reserved if values else None,
                "inbound": values.inbound if values else None, "job_id": values.job_id if values else None,
                "row_no": values.row_no if values else None,
            }
    return result


def sales_series(session, account, today):
    t = db.sales_metrics
    c = t.c
    source, active = committed(t)
    result = defaultdict(lambda: defaultdict(list))
    stmt = sa.select(c.sku_id, c.day, c.units).select_from(source).where(
        c.account_id == account, active, c.currency == "INR", c.sku_id.is_not(None),
        c.day == c.end_day, c.day.between(today - timedelta(days=60), today - timedelta(days=1)))
    for sku_id, day, units in session.execute(stmt):
        result[sku_id][day].append(units)
    return {sku_id: {day: rows[0] if len(rows) == 1 else None for day, rows in days.items()}
            for sku_id, days in result.items()}


def inventory(session, account, today, *, include_history=True):
    stocks, sales = stock_series(session, account, today), sales_series(session, account, today)
    policies = {key[len(STOCK):]: StockPolicy.model_validate(value) for key, value in configurations(session, account, STOCK)}
    output = []
    for product in products(session, account, limit=None):
        sku_id = product["id"]
        policy = policies.get(str(sku_id), StockPolicy())
        current, demand = stocks[sku_id], sales.get(sku_id, {})
        latest = max(current, default=None)
        output.append({
            **product, "policy": policy, "stock": current.get(latest),
            **forecast(demand, current, today, policy),
        })
        if include_history:
            output[-1]["history"] = [{**current.get(day, {"day": day}), "units": demand.get(day)}
                                      for day in sorted(current.keys() | demand.keys())]
    return output


def prices(session, account, today):
    t = db.price_observations
    c, a = t.c, db.asins.c
    source, active = committed(t)
    source = source.outerjoin(db.asins, sa.and_(a.id == c.asin_id, a.account_id == c.account_id))
    stmt = sa.select(t, a.asin).select_from(source).where(c.account_id == account, active, c.currency == "INR",
        c.day.between(today - timedelta(days=179), today)).order_by(c.day.desc(), c.id.desc())
    groups = defaultdict(list)
    for row in session.execute(stmt).mappings():
        groups[row["sku_id"] or row["asin"]].append({
            key: row[key] for key in ("day", "price", "currency", "offer_type", "tax_basis", "evidence", "job_id", "row_no")
        })
    return groups


def tracked(session, account, today, price_rows):
    t, a, j = db.keyword_source_facts.c, db.asins.c, db.import_jobs.c
    watchlist = {key[len(WATCH):]: values for key, values in configurations(session, account, WATCH)
                 if values.get("enabled")}
    if not watchlist:
        return []
    source, active = committed(db.keyword_source_facts)
    source = source.join(db.asins, sa.and_(a.id == t.asin_id, a.account_id == t.account_id))
    stmt = sa.select(a.asin, t.day, t.title, t.brand, t.category, t.job_id, t.row_no).select_from(source).where(
        t.account_id == account, active, j.kind == "research_catalog", a.asin.in_(watchlist),
        t.day.between(today - timedelta(days=179), today)).order_by(t.day.desc(), t.id.desc())
    catalog = defaultdict(list)
    for row in session.execute(stmt).mappings():
        catalog[row["asin"]].append(dict(row))
    return [{"asin": asin, "label": watchlist[asin]["label"], "catalog": catalog[asin][:40],
             "price_history": price_rows[asin][:180]} for asin in watchlist]


def comparable(rows, offer_type, tax_basis):
    return [row for row in rows if row["offer_type"] == offer_type and row["tax_basis"] == tax_basis]
