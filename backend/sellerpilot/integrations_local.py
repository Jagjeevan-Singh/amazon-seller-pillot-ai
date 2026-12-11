"""Local integration adapters. Serving facts remain in the existing repositories."""
from collections import Counter
from hashlib import sha256
import json

import sqlalchemy as sa

from sellerpilot import schema as db
from sellerpilot.config import Mode
from sellerpilot.import_repository import ImportRepository
from sellerpilot.integrations_contracts import IntegrationProviders, ReportReceipt, Snapshot
from sellerpilot.amazon_readonly import production_adapters
from sellerpilot.manual_read import ManualRepository
from sellerpilot.repository import DemoCampaignRepository


def reconcile_imports(session, account, previous, source):
    c = db.import_jobs.c
    rows = session.execute(sa.select(c.id, c.status, c.sha256, c.coverage_start, c.coverage_end, c.row_count)
                           .where(c.account_id == account).order_by(c.id)).yield_per(400)
    counts = Counter()
    cursor, added, source_rows = previous, 0, 0
    start, end = None, None
    fingerprint = sha256()
    for row in rows:
        cursor = max(cursor, row.id)
        counts[row.status] += 1
        fingerprint.update(json.dumps(tuple(row), default=str, separators=(",", ":")).encode())
        if row.status != "committed":
            continue
        added += int(row.id > previous)
        source_rows += row.row_count
        if row.coverage_start is not None:
            start = min(start, row.coverage_start) if start is not None else row.coverage_start
        if row.coverage_end is not None:
            end = max(end, row.coverage_end) if end is not None else row.coverage_end
    return Snapshot(source, cursor, counts["committed"], added, counts["rolled_back"], counts["rejected"],
                    source_rows, start, end, fingerprint.hexdigest())


class ManualAdapter(ImportRepository):
    def __init__(self, engine):
        super().__init__(engine, Mode.MANUAL)
        self.read = ManualRepository(engine)

    def daily_rows(self, start, end, attribution_days):
        return self.read.daily_rows(start, end, attribution_days)

    def latest_fact_day(self):
        return self.read.latest_fact_day()

    def add_business(self, result, rows, start, end):
        return self.read.add_business(result, rows, start, end)

    def reconcile(self, session, account, previous):
        return reconcile_imports(session, account, previous, "manual")


class DemoAdapter(DemoCampaignRepository):
    def reconcile(self, session, account, previous):
        return reconcile_imports(session, account, previous, "demo")

    def preview_operation(self, scope, change):
        if scope.mode != Mode.DEMO or not change.approval_id or not change.idempotency_key:
            raise ValueError("A scoped Demo approval is required.")
        content = json.dumps([scope.account_id, scope.marketplace_id, change.resource_id, change.expected_revision,
                              change.values, change.approval_id, change.idempotency_key], sort_keys=True, default=str)
        return ReportReceipt("demo-" + sha256(content.encode()).hexdigest()[:24], "simulated", False)


def local_integration_providers(engine):
    return IntegrationProviders(demo=DemoAdapter(engine), manual=ManualAdapter(engine))


def integration_providers(engine, settings):
    local = local_integration_providers(engine)
    if settings.mode.value != "production" or not settings.enable_production_adapters:
        return local
    ads, sp = production_adapters(engine, settings)
    return IntegrationProviders(demo=local.demo, manual=local.manual, ads=ads, sp=sp)
