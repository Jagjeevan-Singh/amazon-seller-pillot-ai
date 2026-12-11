"""Scoped SKU observations and versioned cost profiles."""

from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Session

import sellerpilot.schema as db
from sellerpilot.config import Mode
from sellerpilot.dashboard import ASSORTMENT, demo_business
from sellerpilot.domain.metrics import complete_total
from sellerpilot.domain.profit import Component, CostProfile, CostRule, Observation, ZERO
from sellerpilot.import_repository import find_account, locked_account
from sellerpilot.repository import DemoCampaignRepository

DEMO_PRODUCTS = {entry[0]: (index, *entry) for index, entry in enumerate(ASSORTMENT, 1)}


def grouped(rows, field):
    result = defaultdict(list)
    for row in rows:
        result[getattr(row, field)].append(row)
    return result


def exact_or_daily(rows, start, end):
    """One exact-period row or one complete daily series, never both."""
    exact = [row for row in rows if row.day == start and row.end_day == end]
    if exact:
        return exact if len(exact) == 1 else []
    daily = [row for row in rows if row.day == row.end_day]
    if len(daily) != (end - start).days + 1 or len({row.day for row in daily}) != len(daily):
        return []
    return daily


def cost_profiles(session, account, end):
    table = db.profit_cost_profiles.c
    return grouped(session.execute(sa.select(table.sku_id, table.id, table.effective_from, table.configuration).where(
        table.account_id == account, table.effective_from <= end
    ).order_by(table.effective_from.desc(), table.id.desc())), "sku_id")


def profile_at(versions, start, fallback):
    # A change inside the window must be reflected by selecting a narrower period.
    changed = bool(versions and versions[0].effective_from > start)
    active = next((row for row in versions if row.effective_from <= start), None)
    if not active:
        return fallback, None, None, changed
    return CostProfile.model_validate(active.configuration), active.id, active.effective_from, changed


def default_demo_profile(sku):
    _, _, _, _, _, price, *_ = DEMO_PRODUCTS[sku]
    # Fictional sample amounts in INR, tax-exclusive. No Amazon rates are assumed.
    samples = {
        Component.MANUFACTURING: ("per_unit", Decimal(price) * Decimal("0.32")),
        Component.PACKAGING: ("per_unit", 18),
        Component.SHIPPING: ("per_order", 14),
        Component.REFERRAL: ("per_order", 59),
        Component.CLOSING: ("per_order", 19),
        Component.FULFILLMENT: ("per_order", 35),
        Component.STORAGE: ("per_unit", 6),
        Component.DISCOUNTS: ("percent_sales", 0),
        Component.REFUNDS: ("percent_sales", 3),
        Component.RETURNS: ("per_order", 8),
        Component.OTHER: ("per_unit", 5),
        Component.OVERHEAD: ("per_order", 20),
    }
    return CostProfile(
        revenue_basis="gross", sales_tax_basis="exclusive", attributed_sales_tax_basis="exclusive",
        incrementality_pct=Decimal(65), target_margin_pct=Decimal(12), sku_attribution_confirmed=True,
        costs={key: CostRule(method=method, amount=amount) for key, (method, amount) in samples.items()},
    )


def demo_observations(engine, start, end, attribution):
    rows = DemoCampaignRepository(engine).daily_rows(start, end, attribution)
    business = demo_business(rows)
    if not business or len(business.series) != (end - start).days + 1:
        return {}
    paid = {
        "ad_spend": Decimal(sum(row.spend_minor for row in rows)) / 100,
        "ad_attributed_sales": Decimal(sum(row.sales_minor for row in rows)) / 100,
        "ad_attributed_orders": Decimal(sum(row.orders for row in rows)),
        "ad_clicks": Decimal(sum(row.clicks for row in rows)),
    }
    return {
        item.sku: Observation(
            days=(end - start).days + 1, revenue=item.revenue, orders=item.orders, units=item.orders,
            sales_source="demo_fixture", ads_source="demo_fixture",
            **{name: value * Decimal(DEMO_PRODUCTS[item.sku][4]) / 100 for name, value in paid.items()},
        )
        for item in business.products
    }


def imported_sales(session, account, start, end):
    table = db.sales_metrics.c
    query = sa.select(table.sku_id, table.asin_id, table.day, table.end_day, table.sales, table.orders, table.units).where(
        table.account_id == account, table.sku_id.is_not(None), table.day >= start, table.end_day <= end,
        sa.or_(table.day == table.end_day, sa.and_(table.day == start, table.end_day == end)),
    )
    return grouped(session.execute(query), "sku_id")


def imported_ads(session, account, start, end, attribution):
    facts, products = db.advertised_product_metrics.c, db.advertised_products.c
    joined = db.advertised_product_metrics.join(db.advertised_products, sa.and_(
        facts.account_id == products.account_id, facts.advertised_id == products.id,
    ))
    query = sa.select(
        products.sku_id, facts.advertised_id, facts.day, facts.end_day, facts.spend, facts.sales,
        facts.orders, facts.clicks, facts.attribution_days, facts.attribution_basis,
    ).select_from(joined).where(
        facts.account_id == account, products.sku_id.is_not(None), facts.day <= end, facts.end_day >= start,
    ).order_by(facts.id.desc())
    chosen = defaultdict(dict)
    for row in session.execute(query):
        key = (row.advertised_id, row.day, row.end_day)
        matched = row.attribution_days == attribution and row.attribution_basis == "click"
        prior = chosen[row.sku_id].get(key)
        if prior is None or (matched and not prior[0]):
            chosen[row.sku_id][key] = (matched, row)
    results = {}
    for sku_id, values in chosen.items():
        records = [row for _, row in values.values()]
        flags = {(row.advertised_id, row.day, row.end_day): matched for matched, row in values.values()}
        by_ad = grouped(records, "advertised_id")
        windows = [exact_or_daily(ad, start, end) for ad in by_ad.values()]
        if not all(windows):
            results[sku_id] = {"ads_source": "partial"}
            continue
        rows = [row for window in windows for row in window]
        matched = all(flags[(row.advertised_id, row.day, row.end_day)] for row in rows)
        results[sku_id] = {
            "ad_spend": complete_total(row.spend for row in rows),
            "ad_clicks": complete_total(row.clicks for row in rows),
            "ad_attributed_sales": complete_total(row.sales for row in rows) if matched else None,
            "ad_attributed_orders": complete_total(row.orders for row in rows) if matched else None,
            "ads_source": "imported_advertised_products" if matched else "imported_traffic_only",
        }
    return results


def source_costs(session, account, start, end, settlements_reconciled):
    costs = db.product_costs.c
    imported = grouped(session.execute(sa.select(costs.sku_id, costs.component, costs.unit_cost, costs.effective_from).where(
        costs.account_id == account, costs.effective_from <= end,
    ).order_by(costs.effective_from.desc())), "sku_id")
    rows = {}
    if settlements_reconciled:
        txn = db.settlement_transactions.c
        rows = grouped(session.execute(sa.select(txn.sku_id, txn.component, txn.amount, txn.amount_type, txn.transaction_type).where(
            txn.account_id == account, txn.sku_id.is_not(None), txn.day.between(start, end),
        )), "sku_id")
    return imported, rows


def transaction_matches(component, row):
    amount_type = (row.amount_type or "").lower()
    transaction = (row.transaction_type or "").lower()
    if component == Component.REFUNDS:
        return "refund" in transaction and "price" in amount_type
    if component == Component.DISCOUNTS:
        return "promotion" in amount_type or "discount" in amount_type
    return "fee" in amount_type


def matched_costs(profile, start, imported, settled):
    imported_values, actual_values = {}, {}
    for component, rule in profile.costs.items():
        if rule.method not in {"imported_unit", "settlement"}:
            continue
        name = rule.component_name.strip().casefold()
        if rule.method == "imported_unit":
            matches = [row for row in imported if (row.component or "").strip().casefold() == name]
            if matches and matches[0].effective_from <= start:
                latest = [row for row in matches if row.effective_from == matches[0].effective_from]
                if len(latest) == 1 and latest[0].unit_cost is not None:
                    imported_values[component] = latest[0].unit_cost
        else:
            amounts = [row.amount for row in settled if (row.component or "").strip().casefold() == name
                       and transaction_matches(component, row)]
            total = complete_total(amounts)
            if total is not None:
                actual_values[component] = -total
    return imported_values, actual_values


class ProfitRepository:
    def __init__(self, engine, settings):
        self.engine = engine
        self.mode = settings.mode
        self.attribution = settings.attribution_days

    def products(self, start, end, settlements_reconciled):
        synthetic = self.mode is Mode.DEMO
        with Session(self.engine) as session:
            account = find_account(session, self.mode)
            skus, asins = db.skus.c, db.asins.c
            catalog = session.execute(sa.select(skus.id, skus.sku, asins.asin).select_from(
                db.skus.outerjoin(db.asins, sa.and_(skus.account_id == asins.account_id, skus.asin_id == asins.id))
            ).where(skus.account_id == account).order_by(skus.sku)).all()
            versions = cost_profiles(session, account, end)
            demo = demo_observations(self.engine, start, end, self.attribution) if synthetic else {}
            sales = {} if synthetic else imported_sales(session, account, start, end)
            ads = {} if synthetic else imported_ads(session, account, start, end, self.attribution)
            imported, settled = source_costs(session, account, start, end, settlements_reconciled and not synthetic)
            codes = dict(session.execute(sa.select(asins.id, asins.asin).where(asins.account_id == account)).tuples().all())

        for sku in catalog:
            demo_match = synthetic and sku.sku in DEMO_PRODUCTS
            fallback = default_demo_profile(sku.sku) if demo_match else CostProfile()
            profile, profile_id, effective_from, changed = profile_at(versions.get(sku.id, []), start, fallback)
            imported_values, actual_values = matched_costs(profile, start, imported.get(sku.id, []), settled.get(sku.id, []))
            meta = {"sku_id": sku.id, "sku": sku.sku, "asin": sku.asin, "name": sku.sku}
            if demo_match:
                number, _, name, *_ = DEMO_PRODUCTS[sku.sku]
                meta.update(asin=f"DEMOCOF{number:03}", name=name)
                observation = demo.get(sku.sku, Observation(days=(end - start).days + 1))
                observation = observation.model_copy(update={"imported_unit": imported_values})
            else:
                rows = sales.get(sku.id, [])
                chosen = exact_or_daily(rows, start, end)
                related = {row.asin_id for row in rows if row.asin_id}
                if len(related) == 1:
                    mapped = codes.get(next(iter(related)))
                    meta["asin"] = mapped if not sku.asin or sku.asin == mapped else None
                elif len(related) > 1:
                    meta["asin"] = None
                ad = ads.get(sku.id, {})
                if not ad and profile.confirm_no_ads:
                    ad = {"ad_spend": ZERO, "ads_source": "owner_confirmed_no_ads"}
                observation = Observation(
                    days=(end - start).days + 1,
                    revenue=complete_total(row.sales for row in chosen),
                    orders=complete_total(row.orders for row in chosen),
                    units=complete_total(row.units for row in chosen),
                    sales_source="imported_sku_sales" if chosen else "partial" if rows else "unavailable",
                    imported_unit=imported_values, settled=actual_values, **ad,
                )
            yield meta, profile, profile_id, effective_from, changed, observation, demo_match and profile_id is None

    def save(self, sku_id, effective, profile):
        table = db.profit_cost_profiles
        with Session(self.engine) as session, session.begin():
            account = locked_account(session, self.mode)
            exists = session.scalar(sa.select(db.skus.c.id).where(db.skus.c.account_id == account, db.skus.c.id == sku_id))
            if not exists:
                return None
            now = datetime.now(timezone.utc)
            identifier = session.scalar(table.insert().values(
                account_id=account, sku_id=sku_id, effective_from=effective,
                configuration=profile.model_dump(mode="json"), created_at=now,
            ).returning(table.c.id))
            session.execute(db.audit_history.insert().values(
                account_id=account, event="profit_profile_saved", actor="local-operator", created_at=now,
                detail={"sku_id": sku_id, "profile_id": identifier, "effective_from": effective.isoformat()},
            ))
            return identifier
