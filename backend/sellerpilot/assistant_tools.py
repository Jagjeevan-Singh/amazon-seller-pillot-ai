"""Read-only business tools over existing account-scoped application services."""
from collections import defaultdict
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Session

from sellerpilot import listing_repository as listings, schema as db
from sellerpilot.config import IST, Mode
from sellerpilot.dashboard import demo_business
from sellerpilot.domain.assistant import Column, Evidence, Tool, display
from sellerpilot.domain.listing import audit
from sellerpilot.domain.metrics import ratio, summarize
from sellerpilot.import_repository import find_account
from sellerpilot.keyword_provider import ad_metrics, ads, economics
from sellerpilot.manual_read import ManualRepository
from sellerpilot.operations_repository import inventory
from sellerpilot.profit_api import Window, build_report
from sellerpilot.profit_repository import ProfitRepository, imported_sales
from sellerpilot.repository import DemoCampaignRepository
from sellerpilot.service import overview

MAX_SOURCE_ROWS = 24000
MAX_RANKED = 12
LABELS = {
    Tool.ACCOUNT: ("Account performance", "/", "Campaign reporting and matching click attribution"),
    Tool.CAMPAIGN: ("Campaign analysis", "/campaigns", "Daily campaign reports and Profit Intelligence"),
    Tool.PROFIT: ("Product contribution", "/profit", "Profit Intelligence and effective-dated product costs"),
    Tool.KEYWORD: ("Search-term performance", "/keywords", "Search-term reports and matched product economics"),
    Tool.WASTE: ("Potential inefficient spend", "/campaigns", "Mature daily campaign reports"),
    Tool.BUDGET: ("Budget utilization", "/budget-optimizer", "Dated campaign budget and spend reports"),
    Tool.INVENTORY: ("Stock and forecast", "/inventory", "Inventory Intelligence and dated SKU observations"),
    Tool.LISTING: ("Listing audit", "/listings", "Saved listing copy and verified product attributes"),
    Tool.SALES: ("Sales trends", "/", "Account-level business reports"),
    Tool.HISTORY: ("Recommendation history", "/recommendations", "Local recommendation and approval ledger"),
    Tool.COVERAGE: ("Data freshness and coverage", "/imports", "Committed import jobs"),
}


class EvidenceLimit(ValueError):
    pass


def columns(*spec):
    return [Column(key=item[0], label=item[1], kind=item[2] if len(item) == 3 else "text") for item in spec]


def section(tool, window, summary, confidence="reported", *, caveat="", cols=(), rows=(), chart=None, review=None):
    title, route, source = LABELS[tool]
    return Evidence(tool=tool, title=title, source=source, route=route, window=window, summary=summary,
                    confidence=confidence, caveat=caveat, columns=cols or [], rows=rows or [], chart=chart, review=review)


def absent(tool, window, summary):
    return section(tool, window, summary, "unavailable")


def label(start, end):
    return f"{start.isoformat()} to {end.isoformat()} IST"


def short(value):
    return " ".join(str(value or "").split())[:115]


def percent_change(now, prior):
    return ratio(now - prior, prior, 100) if now is not None and prior is not None and prior > 0 else None


def campaign_filter(row, value):
    return not value or value.casefold() in {row.campaign_name.casefold(), row.campaign_id.casefold()}


def in_stock_priority(risk):
    return {"out_of_stock": 0, "critical": 1, "recovering": 2, "reorder": 3, "excess": 4}.get(risk, 5)


class ReadTools:
    def __init__(self, engine, settings, today):
        self.engine = engine
        self.settings = settings
        self.today = today
        self.delay = settings.attribution_days
        self.mature_day = today - timedelta(days=self.delay + 1)
        self.manual = settings.mode is Mode.MANUAL
        self.repository = ManualRepository(engine) if self.manual else DemoCampaignRepository(engine)
        self._facts = {}
        self._profits = {}

    def run(self, kind, period, query):
        handlers = {
            Tool.ACCOUNT: self.account, Tool.SALES: self.sales, Tool.CAMPAIGN: self.campaigns,
            Tool.WASTE: self.waste, Tool.PROFIT: self.profit, Tool.KEYWORD: self.keywords,
            Tool.BUDGET: self.budget, Tool.INVENTORY: self.stock, Tool.LISTING: self.listing,
            Tool.HISTORY: self.history, Tool.COVERAGE: self.coverage,
        }
        try:
            return handlers[kind](period, query)
        except EvidenceLimit:
            return absent(kind, period.label, "This selection exceeds the local evidence limit. Choose a shorter period.")

    def facts(self, start, end):
        if end < start:
            return []
        key = start, end
        if key not in self._facts:
            if self.manual:
                t = db.daily_ad_metrics.c
                with Session(self.engine) as session:
                    account = find_account(session, self.settings.mode)
                    self.guard(session, sa.select(t.id).where(t.account_id == account, t.day.between(start, end)))
            self._facts[key] = self.repository.daily_rows(start, end, self.delay)
        return self._facts[key]

    @staticmethod
    def guard(session, query):
        count = session.scalar(sa.select(sa.func.count()).select_from(query.limit(MAX_SOURCE_ROWS + 1).subquery()))
        if count > MAX_SOURCE_ROWS:
            raise EvidenceLimit

    def profit_report(self, start, end):
        key = start, end
        if key not in self._profits:
            self._profits[key] = build_report(ProfitRepository(self.engine, self.settings), self.settings, Window(start=start, end=end))
        return self._profits[key]

    def account(self, period, query):
        rows = [r for r in self.facts(period.start, period.end) if campaign_filter(r, query.campaign)]
        if not rows:
            return absent(Tool.ACCOUNT, period.label, "No daily campaign data covers this period.")
        all_days = (period.end - period.start).days + 1
        reported_days = len({r.day for r in rows})
        metrics = summarize(rows)
        output = [{"period": period.label, "spend": metrics.spend, "sales": metrics.ad_sales, "orders": metrics.orders,
                   "acos": metrics.acos_pct, "roas": metrics.roas}]
        comparable = False
        if period.compare:
            prior = [r for r in self.facts(period.prior_start, period.prior_end) if campaign_filter(r, query.campaign)]
            if prior:
                old = summarize(prior)
                output.append({"period": label(period.prior_start, period.prior_end), "spend": old.spend, "sales": old.ad_sales,
                               "orders": old.orders, "acos": old.acos_pct, "roas": old.roas})
                comparable = len({r.day for r in prior}) == all_days == reported_days
        summary = f"Reported advertising spend was {display(metrics.spend, '₹')} on {reported_days} of {all_days} selected days."
        if comparable and metrics.spend is not None and old.spend is not None:
            change = percent_change(metrics.spend, old.spend)
            if change is not None:
                summary += f" Spend changed {display(change, suffix='%')} from the comparison period."
        return section(Tool.ACCOUNT, period.label, summary,
                       "reported" if reported_days == all_days and metrics.spend is not None and metrics.ad_sales is not None else "limited",
                       caveat=f"Observed campaign rows. Attributed outcomes use {self.delay}-day click attribution, and recent conversions may change.",
                       cols=columns(("period", "Period"), ("spend", "Ad spend", "money"), ("sales", "Attributed sales", "money"),
                                    ("orders", "Attributed orders", "number"), ("acos", "ACoS", "percent"), ("roas", "ROAS", "number")),
                       rows=output, chart="spend")

    def sales(self, period, query):
        if query.sku:
            return self.sku_sales(period, query.sku)
        def read(start, end):
            rows = self.facts(start, end)
            if self.manual:
                return self.repository.business(start, end, rows)
            return demo_business(rows)

        current = read(period.start, period.end)
        if current is None:
            return absent(Tool.SALES, period.label, "Account-level business sales are unavailable. Import a Business report with the selected coverage.")
        prior = read(period.prior_start, period.prior_end) if period.compare else None
        expected = (period.end - period.start).days + 1
        total = current.total_sales if self.manual or len(current.series) == expected else None
        orders = current.orders if self.manual or len(current.series) == expected else None
        previous_expected = (period.prior_end - period.prior_start).days + 1
        prior_total = prior.total_sales if prior and (self.manual or len(prior.series) == previous_expected) else None
        delta = percent_change(total, prior_total) if expected == previous_expected else None
        summary = (f"Business sales were {display(total, '₹')}" + (f" across {orders} reported orders." if orders is not None else ". Order coverage is unavailable.")
                   if total is not None else "A complete sales total is unavailable for this period. The chart shows the covered daily rows.")
        notes = [period.note, "Sales, order changes and ad changes can coincide. Reported metrics do not establish the cause of a change."]
        if period.compare:
            summary += f" Comparison sales were {display(prior_total, '₹')} for {label(period.prior_start, period.prior_end)}."
            if delta is not None:
                summary += f" Sales changed {display(delta, suffix='%')}."
                if orders is not None and prior and prior.orders is not None:
                    summary += f" Reported orders changed from {prior.orders} to {orders}."
                    old_value, value = ratio(prior_total, prior.orders), ratio(total, orders)
                    if old_value is not None and value is not None:
                        summary += f" Sales per order moved from {display(old_value, '₹')} to {display(value, '₹')}."
            elif expected != previous_expected:
                notes.append("The periods contain different numbers of days. Compare the reported totals in that context.")
        by_day = {row.day: row for row in current.series}
        history = []
        if by_day:
            for offset in range(expected):
                day = period.start + timedelta(days=offset)
                row = by_day.get(day)
                history.append({"day": day.isoformat(), "sales": row.total_sales if row else None,
                                "orders": row.orders if row else None})
        return section(Tool.SALES, period.label, summary,
                       "reported" if total is not None and (not period.compare or prior_total is not None) else "limited",
                       caveat=" ".join(notes), cols=columns(("day", "IST date"), ("sales", "Business sales", "money"),
                       ("orders", "Orders", "number")), rows=history, chart="sales" if by_day else None)

    def sku_sales(self, period, key):
        def get(start, end):
            return next((row for row in self.profit_report(start, end).products
                         if key.casefold() in {row.sku.casefold(), (row.asin or "").casefold()}), None)

        found = get(period.start, period.end)
        if found is None or found.observation.revenue is None:
            return absent(Tool.SALES, period.label, "Complete sales for that SKU or ASIN were not found in the selected period.")
        old = get(period.prior_start, period.prior_end) if period.compare else None
        rows = [{"period": period.label, "sales": found.observation.revenue, "orders": found.observation.orders}]
        if period.compare:
            rows.append({"period": label(period.prior_start, period.prior_end),
                         "sales": old.observation.revenue if old else None, "orders": old.observation.orders if old else None})
        chart = "sales"
        if self.manual and not period.compare:
            with Session(self.engine) as session:
                account = find_account(session, self.settings.mode)
                dated = imported_sales(session, account, period.start, period.end).get(found.sku_id, [])
            daily = defaultdict(list)
            for row in dated:
                if row.day == row.end_day:
                    daily[row.day].append(row)
            if daily:
                rows = [{"period": day.isoformat(), "sales": daily[day][0].sales if len(daily[day]) == 1 else None,
                         "orders": daily[day][0].orders if len(daily[day]) == 1 else None} for day in sorted(daily)]
        result = section(Tool.SALES, period.label, f"{short(found.sku)} reported {display(found.observation.revenue, '₹')} of sales.",
                         caveat="Report basis follows the SKU sales source. Observed revenue changes do not establish a cause.",
                         cols=columns(("period", "Period"), ("sales", "Reported sales", "money"), ("orders", "Orders", "number")),
                         rows=rows, chart=chart)
        return result.model_copy(update={"route": "/profit", "source": "SKU sales and traffic reports"})

    def grouped_mature(self, period, query):
        end = min(period.end, self.mature_day)
        if end < period.start:
            return end, {}, []
        facts = [r for r in self.facts(period.start, end) if campaign_filter(r, query.campaign)]
        groups = defaultdict(list)
        for fact in facts:
            groups[fact.campaign_id].append(fact)
        return end, groups, overview(facts, self.settings.mode, period.start, end, self.delay).campaigns

    def sku_mapping(self, session, account):
        p, g, c = db.advertised_products.c, db.ad_groups.c, db.campaigns.c
        joined = db.campaigns.join(db.ad_groups, sa.and_(g.campaign_id == c.id, g.account_id == c.account_id)).outerjoin(
            db.advertised_products, sa.and_(p.ad_group_id == g.id, p.account_id == g.account_id))
        mapping = defaultdict(set)
        query = sa.select(c.id if self.manual else c.campaign_key, p.sku_id).select_from(joined).where(c.account_id == account)
        for campaign, sku in session.execute(query):
            mapping[str(campaign)].add(sku)
        return {key: next(iter(values)) for key, values in mapping.items() if len(values) == 1 and None not in values}

    def campaigns(self, period, query):
        end, _, campaigns = self.grouped_mature(period, query)
        if not campaigns:
            return absent(Tool.CAMPAIGN, period.label, "No matching mature campaign rows. Check the campaign name and attribution coverage.")
        with Session(self.engine) as session:
            mapping = self.sku_mapping(session, find_account(session, self.settings.mode))
        report = self.profit_report(period.start, end).products if mapping else []
        signals = {r.sku_id: r.metrics.signal for r in report
                   if r.metrics.signal.eligible and r.metrics.signal.maximum_ad_cost_per_order is not None}
        items = []
        for row in campaigns:
            m = row.metrics
            cpa = ratio(m.spend, m.orders)
            sku = mapping.get(row.id)
            target = signals[sku].maximum_ad_cost_per_order if sku in signals else None
            risk = "Review CPA above target" if cpa is not None and target is not None and cpa > target else (
                "Within recorded CPA target" if cpa is not None and target is not None else "Unavailable")
            items.append({"name": short(row.name), "spend": m.spend, "sales": m.ad_sales, "orders": m.orders,
                          "cpa": cpa, "target": target, "risk": risk})
        flagged = [row for row in items if row["risk"] == "Review CPA above target"]
        items.sort(key=lambda row: (row["risk"] == "Review CPA above target", row["spend"] or 0), reverse=True)
        summary = (f"{len(flagged)} of {len(items)} observed campaigns exceeded a matched SKU target CPA." if flagged
                   else f"Reviewed {len(items)} campaigns. {sum(item['risk'] == 'Unavailable' for item in items)} had unavailable target comparisons.")
        return section(Tool.CAMPAIGN, label(period.start, end), summary, "limited" if any(item["target"] is None for item in items) else "estimate",
                       caveat="Matched target CPA is an advisory product ceiling. Campaign attribution alone does not establish profitability or incremental sales.",
                       cols=columns(("name", "Campaign"), ("spend", "Spend", "money"), ("sales", "Attributed sales", "money"),
                                    ("orders", "Attributed orders", "number"), ("cpa", "Cost per order", "money"),
                                    ("target", "Target CPA", "money"), ("risk", "Signal")), rows=items[:MAX_RANKED], chart="spend",
                       review="Review flagged campaigns in Campaign Manager and use AutoPilot's evidence and approval workflow." if flagged else None)

    def waste(self, period, query):
        end, _, campaigns = self.grouped_mature(period, query)
        if not campaigns:
            return absent(Tool.WASTE, period.label, "No mature campaign reports were found in the selected scope.")
        eligible = [r for r in campaigns if r.metrics.orders is not None and r.metrics.spend is not None
                    and r.metrics.clicks is not None and r.metrics.clicks >= 20]
        flagged = [r for r in eligible if r.metrics.orders == 0 and r.metrics.spend > 0]
        if not eligible:
            return absent(Tool.WASTE, label(period.start, end), "No campaign has at least 20 mature clicks and known spend and attributed orders.")
        flagged.sort(key=lambda r: r.metrics.spend, reverse=True)
        spend = sum((r.metrics.spend for r in flagged), Decimal(0))
        return section(Tool.WASTE, label(period.start, end),
                       f"{len(flagged)} of {len(eligible)} evidence-eligible campaigns spent {display(spend, '₹')} with zero recorded attributed orders.",
                       "limited", caveat=f"Screening rule uses at least 20 clicks and mature {self.delay}-day click outcomes. This spend is flagged for review. Incremental value remains unknown.",
                       cols=columns(("name", "Campaign"), ("spend", "Flagged spend", "money"), ("clicks", "Clicks", "number"),
                                    ("orders", "Attributed orders", "number")),
                       rows=[{"name": short(r.name), "spend": r.metrics.spend, "clicks": r.metrics.clicks,
                              "orders": r.metrics.orders} for r in flagged[:MAX_RANKED]], chart="spend" if flagged else None,
                       review="Check target relevance and recent search terms before reviewing a change in AutoPilot." if flagged else None)

    def profit(self, period, query):
        rows = [r for r in self.profit_report(period.start, period.end).products
                if not query.sku or query.sku.casefold() in {r.sku.casefold(), (r.asin or "").casefold()}]
        ranked = [r for r in rows if r.metrics.contribution_after_ads is not None]
        if not ranked:
            return absent(Tool.PROFIT, period.label, "Contribution is unavailable for the selected SKUs. Check sales, advertising coverage, costs and tax basis.")
        ranked.sort(key=lambda r: r.metrics.contribution_after_ads, reverse=True)
        lead = ranked[0]
        summary = f"{short(lead.sku)} led {len(ranked)} comparable SKUs with {display(lead.metrics.contribution_after_ads, '₹')} contribution after advertising."
        if len(ranked) != len(rows):
            summary += f" {len(rows) - len(ranked)} SKUs lacked comparable contribution."
        return section(Tool.PROFIT, period.label, summary, "estimate",
                       caveat="The ranking uses available Profit Intelligence evidence and recorded cost rules. An attribution total is distinct from incremental revenue.",
                       cols=columns(("sku", "SKU"), ("net", "Net sales", "money"), ("contribution", "Contribution after ads", "money"),
                                    ("margin", "Contribution margin", "percent"), ("per_order", "Profit per order", "money")),
                       rows=[{"sku": short(r.sku), "net": r.metrics.net_sales, "contribution": r.metrics.contribution_after_ads,
                              "margin": r.metrics.return_adjusted_margin_pct, "per_order": r.metrics.profit_per_order}
                             for r in ranked[:MAX_RANKED]], chart="contribution",
                       review="Review pricing and cost inputs for SKUs with negative contribution." if any(
                           r.metrics.contribution_after_ads < 0 for r in ranked) else None)

    def keywords(self, period, query):
        end = min(period.end, self.mature_day)
        if end < period.start:
            return absent(Tool.KEYWORD, period.label, "The selected dates are inside the attribution maturity gap.")
        with Session(self.engine) as session:
            account = find_account(session, self.settings.mode)
            products = listings.products(session, account, query.sku or "") if query.sku else []
            sku = next((row["id"] for row in products if query.sku.casefold() in {row["sku"].casefold(), (row["asin"] or "").casefold()}), None) if query.sku else None
            if query.sku and sku is None:
                return absent(Tool.KEYWORD, period.label, "That SKU or ASIN was not found in this account.")
            t = db.search_term_metrics.c
            self.guard(session, sa.select(t.id).where(t.account_id == account, t.day >= period.start, t.end_day <= end))
            terms = ads(session, account, period.start, end, self.delay, sku)
            ad = db.advertised_products.c
            group_skus = defaultdict(set)
            for group, product in session.execute(sa.select(ad.ad_group_id, ad.sku_id).where(ad.account_id == account)):
                group_skus[group].add(product)
        if not terms:
            return absent(Tool.KEYWORD, label(period.start, end), "Import a search-term report covering these dates and the selected product, if specified.")
        window = Window(start=period.start, end=end)
        signals = {r.sku_id: r.metrics.signal.maximum_ad_cost_per_order for r in self.profit_report(period.start, end).products
                   if r.metrics.signal.eligible} if sku is not None or group_skus else {}
        items = []
        for term, observations in terms.items():
            metrics, mature, converted = ad_metrics(observations, end)
            mapped = set().union(*(group_skus[r.ad_group_id] or {None} for _, r in mature))
            target_sku = sku if sku is not None else next(iter(mapped)) if len(mapped) == 1 else None
            cpa = signals.get(target_sku)
            profitable = economics(metrics, mature, converted, cpa, window)[1] if converted.spend is not None else False
            items.append({"term": short(term), "orders": converted.orders, "cpc": converted.cpc, "cvr": converted.cvr_pct,
                          "clicks": converted.clicks, "signal": "Review bounded growth" if profitable else "No supported growth signal"})
        count = sum(item["signal"] == "Review bounded growth" for item in items)
        items.sort(key=lambda item: (item["signal"] == "Review bounded growth", item["orders"] or 0, item["clicks"] or 0), reverse=True)
        return section(Tool.KEYWORD, label(period.start, end), f"Reviewed {len(items)} reported search terms. {count} meet the matched product growth screen.",
                       "estimate" if count else "limited",
                       caveat="Growth screening requires a matched SKU profit ceiling, mature conversions and a positive lower-bound return. Use the SKU selector to assess product-specific terms.",
                       cols=columns(("term", "Customer search term"), ("orders", "Attributed orders", "number"),
                                    ("cpc", "CPC", "money"), ("cvr", "CVR", "percent"), ("clicks", "Clicks", "number"), ("signal", "Signal")),
                       rows=items[:MAX_RANKED], chart="orders", review="Review eligible terms in Keyword Intelligence and route any bid change through AutoPilot." if count else None)

    def budget(self, period, query):
        facts = self.facts(period.start, period.end)
        f = {(r.campaign_id, r.day): r for r in facts if campaign_filter(r, query.campaign)}
        b, c = db.campaign_budgets.c, db.campaigns.c
        joined = db.campaign_budgets.join(db.campaigns, sa.and_(b.campaign_id == c.id, b.account_id == c.account_id))
        with Session(self.engine) as session:
            account = find_account(session, self.settings.mode)
            stmt = sa.select(b.day, b.daily_budget, c.id if self.manual else c.campaign_key).select_from(joined).where(
                b.account_id == account, b.currency == "INR", b.day == b.end_day, b.day.between(period.start, period.end),
                b.daily_budget > 0).order_by(b.id.desc())
            self.guard(session, stmt)
            matched = defaultdict(dict)
            for day, amount, identifier in session.execute(stmt):
                fact = f.get((str(identifier), day))
                if fact and fact.spend_minor is not None:
                    matched[str(identifier)].setdefault(day, (amount, Decimal(fact.spend_minor) / 100, fact.campaign_name))
        if not matched:
            return absent(Tool.BUDGET, period.label, "No dated campaign budget matches a daily spend observation. Import a Budget report to assess utilization.")
        rows = []
        for observations in matched.values():
            pairs = list(observations.values())
            budget, spend = sum(t[0] for t in pairs), sum(t[1] for t in pairs)
            rows.append({"campaign": short(pairs[0][2]), "budget": budget, "spend": spend, "days": len(pairs),
                         "usage": ratio(spend, budget, 100)})
        rows.sort(key=lambda item: item["usage"], reverse=True)
        return section(Tool.BUDGET, period.label, f"Matched dated budget and spend for {len(rows)} campaigns.",
                       caveat="Utilization covers matched days only. Internal budgets are advisory and do not establish Amazon billing limits.",
                       cols=columns(("campaign", "Campaign"), ("budget", "Reported budgets", "money"), ("spend", "Matched spend", "money"),
                                    ("days", "Matched days", "number"), ("usage", "Utilization", "percent")), rows=rows[:MAX_RANKED], chart="usage")

    def stock(self, period, query):
        with Session(self.engine) as session:
            products = inventory(session, find_account(session, self.settings.mode), self.today, include_history=False)
        selected = [r for r in products if not query.sku or query.sku.casefold() in {r["sku"].casefold(), (r["asin"] or "").casefold()}]
        selected = [r for r in selected if r["stock"] and r["fresh"] and r["stock"]["available"] is not None]
        window = f"Latest fresh snapshots through {self.today.isoformat()} IST"
        if not selected:
            return absent(Tool.INVENTORY, window, "No recent usable SKU inventory snapshot is available in this scope.")
        selected.sort(key=lambda r: (in_stock_priority(r["inventory_risk"]), r["coverage_days"] if r["coverage_days"] is not None else 100000))
        at_risk = sum(r["inventory_risk"] in {"out_of_stock", "critical", "recovering"} for r in selected)
        return section(Tool.INVENTORY, window, f"{at_risk} of {len(selected)} observed SKUs were out of stock, critically low or recovering.",
                       "estimate",
                       caveat="Stock counts are reported. Days of cover are forecast estimates. A missing forecast is not an indication of sufficient stock.",
                       cols=columns(("sku", "SKU"), ("snapshot", "Snapshot date"), ("available", "Available", "number"),
                                    ("cover", "Days of cover", "number"), ("range", "Cover interval"), ("status", "Stock status")),
                       rows=[{"sku": short(r["sku"]), "snapshot": r["stock"]["day"].isoformat(),
                              "available": r["stock"]["available"], "cover": Decimal(str(r["coverage_days"])) if r["coverage_days"] is not None else None,
                              "range": " to ".join(str(item) if item is not None else "Unavailable" for item in r["coverage_interval"])
                              if r["coverage_interval"] else None, "status": r["inventory_risk"].replace("_", " ")}
                             for r in selected[:MAX_RANKED]], chart="cover",
                       review="Review replenishment before increasing advertising on constrained SKUs." if at_risk else None)

    def listing(self, period, query):
        output = []
        with Session(self.engine) as session:
            account = find_account(session, self.settings.mode)
            for product in listings.products(session, account, query.sku or "", limit=12):
                if query.sku and query.sku.casefold() not in {product["sku"].casefold(), (product["asin"] or "").casefold()}:
                    continue
                _, facts, limits, current, proposed, _ = listings.workspace(session, account, product["id"])
                row = proposed if "draft" in query.question.casefold() else current
                if row is None:
                    continue
                score = audit(listings.row_content(row, facts.locale), facts, limits)
                output.append({"sku": short(product["sku"]), "version": row["version"], "score": score["score"],
                              "findings": len(score["findings"]), "blocking": "Yes" if score["blocking"] else "No"})
        if not output:
            return absent(Tool.LISTING, "Latest saved listing versions", "No requested listing copy exists. Import a baseline or ask about a saved draft.")
        return section(Tool.LISTING, "Latest saved listing versions", f"Audited {len(output)} local listing versions.", "estimate",
                       caveat="These proprietary checks are editorial assessments. Amazon acceptance and publish status are separate.",
                       cols=columns(("sku", "SKU"), ("version", "Version", "number"), ("score", "Internal score", "number"),
                                    ("findings", "Findings", "number"), ("blocking", "Blocking findings")), rows=output, chart="score",
                       review="Open Listing Builder to inspect findings against verified product attributes.")

    def history(self, period, query):
        t, a = db.optimization_recommendations.c, db.approval_requests.c
        state = sa.select(a.state).where(a.account_id == t.account_id, a.recommendation_id == t.id).order_by(a.id.desc()).limit(1).scalar_subquery()
        start = datetime.combine(period.start, time.min, IST).astimezone(timezone.utc)
        end = datetime.combine(period.end + timedelta(days=1), time.min, IST).astimezone(timezone.utc)
        with Session(self.engine) as session:
            account = find_account(session, self.settings.mode)
            rows = session.execute(sa.select(t.id, t.kind, t.created_at, state.label("status")).where(
                t.account_id == account, t.created_at >= start, t.created_at < end,
                sa.or_(*(t.kind.startswith(kind + ":") for kind in ("budget", "negation", "autopilot"))))
                .order_by(t.created_at.desc(), t.id.desc()).limit(MAX_RANKED)).all()
        if not rows:
            return absent(Tool.HISTORY, period.label, "No saved AutoPilot, budget or negative-keyword recommendations were recorded in this period.")
        return section(Tool.HISTORY, period.label, f"Showing {len(rows)} recent saved recommendations.",
                       caveat="A local approval or simulation is distinct from confirmation by Amazon.",
                       cols=columns(("id", "Recommendation"), ("module", "Module"), ("time", "Recorded in IST"), ("status", "Local status")),
                       rows=[{"id": str(r.id), "module": r.kind.split(":", 1)[0], "time":
                              (r.created_at.replace(tzinfo=timezone.utc) if r.created_at.tzinfo is None else r.created_at)
                              .astimezone(IST).isoformat(timespec="minutes"), "status": r.status or "Pending"} for r in rows])

    def coverage(self, period, query):
        jobs = db.import_jobs.c
        with Session(self.engine) as session:
            account = find_account(session, self.settings.mode)
            statement = sa.select(jobs.kind, sa.func.max(jobs.coverage_end), sa.func.max(jobs.created_at), sa.func.count(jobs.id)).where(
                jobs.account_id == account, jobs.status == "committed").group_by(jobs.kind).order_by(
                sa.func.max(jobs.coverage_end).desc().nulls_last()).limit(40)
            rows = session.execute(statement).all()
        if not rows:
            return absent(Tool.COVERAGE, "Current account import inventory", "No committed report imports exist for this workspace.")
        result = [{"source": short(kind.replace("_", " ")), "coverage": end.isoformat() if end else None,
                   "imported": (created.replace(tzinfo=timezone.utc) if created.tzinfo is None else created).astimezone(IST).isoformat(timespec="minutes"),
                   "files": count} for kind, end, created, count in rows]
        return section(Tool.COVERAGE, "Current account import inventory", f"Found local coverage records for {len(result)} report types.",
                       caveat="Latest coverage dates describe the newest imported date and do not establish continuous coverage or Amazon synchronization.",
                       cols=columns(("source", "Report type"), ("coverage", "Latest reported date"), ("imported", "Latest import (IST)"),
                                    ("files", "Committed files", "number")), rows=result)
