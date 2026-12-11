"""Remote report receipts staged durably before a future adapter can submit."""
from hashlib import sha256
import json
import re

import sqlalchemy as sa
from sqlalchemy.orm import Session

from sellerpilot import schema as db
from sellerpilot.amazon_transport import IntegrationFailure, MARKETPLACE_ID, utc_now
from sellerpilot.config import Mode
from sellerpilot.import_repository import locked_account
from sellerpilot.integrations_contracts import Family, ReportReceipt, ReportRequest, Scope

TABLE = db.integration_jobs
C = TABLE.c
TRANSITIONS = {
    "reserved": {"submitted", "unknown", "failed"},
    "unknown": {"submitted", "processing", "ready", "failed", "cancelled"},
    "submitted": {"processing", "ready", "failed", "cancelled"},
    "processing": {"ready", "failed", "cancelled"},
    "ready": {"downloaded", "failed"},
    "downloaded": set(), "failed": set(), "cancelled": set(),
}


def _key(plan):
    return "r-" + sha256(plan.idempotency_key.encode()).hexdigest()[:38]


def _signature(scope, family, plan):
    value = [scope.account_id, scope.marketplace_id, scope.revision, scope.principal_id, family,
             plan.key, plan.start.isoformat(), plan.end.isoformat()]
    return sha256(json.dumps(value, separators=(",", ":")).encode()).hexdigest()


class ProviderReportJobs:
    """Only trusted orchestration uses this class. It makes no provider requests."""

    def __init__(self, engine, guard):
        self.engine, self.guard = engine, guard

    def _scope(self, session, scope, family):
        if scope.mode != Mode.PRODUCTION or scope.marketplace_id != MARKETPLACE_ID or family not in {Family.ADS, Family.SP}:
            raise IntegrationFailure("report_scope_unavailable")
        account = locked_account(session, scope.mode)
        table = db.external_api_connections.c
        row = session.execute(sa.select(table.revision, table.reference, table.state).where(
            table.account_id == account, table.provider == family.value)).one_or_none()
        if (account != scope.account_id or not row or row.revision != scope.revision
                or row.reference != scope.principal_id or row.state not in {"authorized", "synchronized"}):
            raise IntegrationFailure("report_scope_unavailable")
        return account

    def reserve(self, scope: Scope, family: Family, plan: ReportRequest, grant) -> bool:
        if not plan.key or not 1 <= len(plan.idempotency_key) <= 128 or plan.end < plan.start:
            raise IntegrationFailure("invalid_report_request")
        with Session(self.engine) as session, session.begin():
            account = self._scope(session, scope, family)
            self.guard(scope, family, "report_requests", grant)
            key, signature = _key(plan), _signature(scope, family, plan)
            existing = session.execute(sa.select(C.summary).where(C.account_id == account, C.request_key == key)).scalar_one_or_none()
            if existing is not None:
                if existing["signature"] != signature:
                    raise IntegrationFailure("report_request_mismatch")
                return False
            session.execute(TABLE.insert().values(account_id=account, source=family.value, kind="provider_report",
                request_key=key, state="reserved", cursor=0, finished_at=utc_now(),
                summary={"signature": signature, "report_type": plan.key[:80], "remote_reference": None,
                         "coverage_start": plan.start.isoformat(), "coverage_end": plan.end.isoformat()}))
            return True

    def record(self, scope: Scope, family: Family, plan: ReportRequest, grant, receipt: ReportReceipt) -> str:
        if receipt.provider_confirmed:
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,180}", receipt.reference):
                raise IntegrationFailure("invalid_report_receipt")
        elif receipt.state not in {"unknown", "failed"} or receipt.reference:
            raise IntegrationFailure("unconfirmed_report_receipt")
        with Session(self.engine) as session, session.begin():
            account = self._scope(session, scope, family)
            self.guard(scope, family, "report_downloads" if receipt.state == "downloaded" else "report_requests", grant)
            row = session.execute(sa.select(TABLE).where(C.account_id == account, C.request_key == _key(plan))).mappings().one_or_none()
            if not row or row["summary"]["signature"] != _signature(scope, family, plan):
                raise IntegrationFailure("report_request_mismatch")
            summary = dict(row["summary"])
            prior_reference = summary["remote_reference"]
            if prior_reference and not receipt.provider_confirmed:
                raise IntegrationFailure("unconfirmed_report_receipt")
            if prior_reference and receipt.reference and prior_reference != receipt.reference:
                raise IntegrationFailure("report_receipt_mismatch")
            if row["state"] == receipt.state:
                if prior_reference != (receipt.reference or None):
                    raise IntegrationFailure("report_receipt_mismatch")
                return row["state"]
            if receipt.state not in TRANSITIONS[row["state"]]:
                raise IntegrationFailure("report_state_conflict")
            if receipt.reference:
                summary["remote_reference"] = receipt.reference
            session.execute(TABLE.update().where(C.account_id == account, C.id == row["id"])
                            .values(state=receipt.state, summary=summary, finished_at=utc_now()))
            return receipt.state
