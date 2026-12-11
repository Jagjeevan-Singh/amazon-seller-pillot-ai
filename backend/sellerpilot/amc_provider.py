"""Boundary for future Amazon Marketing Cloud adapters.

An adapter must use the verified contract for the connected instance. The local
Demo SQL engine and segment recipes are never inputs to an official adapter.
"""
from abc import abstractmethod
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from sellerpilot.domain.amc import VerifiedAmcAccess


@dataclass(frozen=True)
class AggregateResult:
    columns: tuple[str, ...]
    rows: tuple[tuple[str | int | float | None, ...], ...]
    suppressed: bool
    truncated: bool


class AmcProvider(Protocol):
    @abstractmethod
    def verify_access(self, account_id: int, instance: str) -> VerifiedAmcAccess:
        """Verify membership, operation grants and instance capability from Amazon."""

    @abstractmethod
    def submit_query(self, grant: VerifiedAmcAccess, approved_template: str, start: date, end: date,
                     idempotency_key: str) -> str:
        """Submit an instance-validated template using official parameters."""

    @abstractmethod
    def query_status(self, grant: VerifiedAmcAccess, receipt: str) -> str:
        """Read the actual remote state for an owned query receipt."""

    @abstractmethod
    def aggregate_result(self, grant: VerifiedAmcAccess, receipt: str) -> AggregateResult:
        """Return Amazon-authorized aggregate rows and preserve suppression exactly."""

    @abstractmethod
    def preview_audience(self, grant: VerifiedAmcAccess, approved_definition: str) -> AggregateResult:
        """Read only the privacy-filtered audience estimate available to the instance."""

    @abstractmethod
    def activate_audience(self, grant: VerifiedAmcAccess, approved_definition: str,
                          authorized_destination: str, idempotency_key: str) -> str:
        """Submit for an explicitly approved and separately verified destination."""

    @abstractmethod
    def activation_status(self, grant: VerifiedAmcAccess, receipt: str) -> str:
        """Report the official activation state for the specific receipt."""
