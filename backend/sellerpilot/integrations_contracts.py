"""Domain-facing contracts. Operation identifiers here are local, not wire names."""
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Generic, Protocol, TypeVar

from sqlalchemy.orm import Session

from sellerpilot.amc_provider import AmcProvider as AmazonMarketingCloudProvider
from sellerpilot.config import Mode
from sellerpilot.daypart_provider import MarketingStreamReader
from sellerpilot.providers import AdvertisingReadProvider

__all__ = [
    "AmazonAdsProvider", "SellingPartnerProvider", "AmazonMarketingCloudProvider", "MarketingStreamProvider",
    "ManualReportProvider", "DemoOperationsProvider", "IntegrationProviders",
]


class Family(StrEnum):
    ADS = "ads"
    SP = "sp"
    AMC = "amc"
    STREAM = "stream"


class AdsResource(StrEnum):
    PROFILES = "profiles"
    CAMPAIGNS = "campaigns"
    AD_GROUPS = "ad_groups"
    PRODUCT_ADS = "product_ads"
    KEYWORDS = "keywords"
    TARGETS = "targets"
    NEGATIVES = "negative_targeting"
    BIDS = "bids"
    BUDGETS = "budgets"
    PLACEMENTS = "placements"


class AdProduct(StrEnum):
    SP = "sponsored_products"
    SB = "sponsored_brands"
    SD = "sponsored_display"


class SellingResource(StrEnum):
    CATALOG = "catalog"
    LISTINGS = "listings"
    PRODUCT_TYPES = "product_type_definitions"
    PRICING = "pricing"
    FEES = "fees"
    ORDERS = "orders"
    FINANCES = "financial_transactions"
    INVENTORY = "inventory"
    BRAND_ANALYTICS = "brand_analytics"
    A_PLUS = "a_plus"


@dataclass(frozen=True)
class Scope:
    account_id: int
    mode: Mode
    marketplace_id: str
    revision: int
    principal_id: str


@dataclass(frozen=True)
class VerifiedAccess:
    family: Family
    scope: Scope
    verified_at: datetime
    expires_at: datetime
    granted: frozenset[str]


@dataclass(frozen=True)
class PageQuery:
    cursor: str | None = None
    changed_since: datetime | None = None
    changed_through: datetime | None = None


T = TypeVar("T")


@dataclass(frozen=True)
class Page(Generic[T]):
    items: tuple[T, ...]
    cursor: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class ReportRequest:
    key: str
    start: date
    end: date
    idempotency_key: str


@dataclass(frozen=True)
class ReportReceipt:
    reference: str
    state: str
    provider_confirmed: bool


@dataclass(frozen=True)
class ApprovedChange:
    resource_id: str
    expected_revision: str
    values: dict[str, object]
    approval_id: str
    idempotency_key: str


class ReportingProvider(Protocol):
    def request_report(self, access: VerifiedAccess, report: ReportRequest) -> ReportReceipt: ...
    def report_status(self, access: VerifiedAccess, reference: str) -> ReportReceipt: ...
    def download_report(self, access: VerifiedAccess, reference: str) -> bytes: ...


class AmazonAdsProvider(ReportingProvider, Protocol):
    def discover(self, scope: Scope) -> VerifiedAccess: ...
    def read(self, access: VerifiedAccess, resource: AdsResource, product: AdProduct | None,
             page: PageQuery) -> Page[dict]: ...
    def change(self, access: VerifiedAccess, resource: AdsResource, product: AdProduct,
               proposal: ApprovedChange) -> ReportReceipt: ...


class SellingPartnerProvider(ReportingProvider, Protocol):
    def discover(self, scope: Scope) -> VerifiedAccess: ...
    def read(self, access: VerifiedAccess, resource: SellingResource, page: PageQuery) -> Page[dict]: ...
    def change(self, access: VerifiedAccess, resource: SellingResource, proposal: ApprovedChange) -> ReportReceipt: ...


class MarketingStreamProvider(MarketingStreamReader, Protocol):
    def discover(self, scope: Scope) -> VerifiedAccess: ...
    def subscriptions(self, access: VerifiedAccess, page: PageQuery) -> Page[dict]: ...
    def accept_delivery(self, access: VerifiedAccess, reference: str, checksum: str) -> bool: ...


@dataclass(frozen=True)
class Snapshot:
    source: str
    cursor: int
    committed: int
    added: int
    rolled_back: int
    rejected: int
    source_rows: int
    coverage_start: date | None
    coverage_end: date | None
    fingerprint: str


class LocalReconciliation(Protocol):
    def reconcile(self, session: Session, account: int, previous: int) -> Snapshot: ...


class ManualReportProvider(AdvertisingReadProvider, LocalReconciliation, Protocol):
    def commit(self, filename, content, options, parsed): ...
    def rollback(self, job: int): ...


class DemoOperationsProvider(AdvertisingReadProvider, LocalReconciliation, Protocol):
    def preview_operation(self, scope: Scope, change: ApprovedChange) -> ReportReceipt: ...


@dataclass(frozen=True)
class Token:
    value: str = field(repr=False)
    expires_at: datetime


class OAuthLifecycle(Protocol):
    def access_token(self, family: Family, scope: Scope, client_id: str) -> Token: ...
    def discard(self, family: Family, scope: Scope) -> None: ...


@dataclass(frozen=True)
class IntegrationProviders:
    demo: DemoOperationsProvider
    manual: ManualReportProvider
    ads: AmazonAdsProvider | None = None
    sp: SellingPartnerProvider | None = None
    amc: AmazonMarketingCloudProvider | None = None
    stream: MarketingStreamProvider | None = None

    def local(self, mode: Mode) -> LocalReconciliation | None:
        return {Mode.DEMO: self.demo, Mode.MANUAL: self.manual}.get(mode)

    def advertising(self, mode: Mode) -> AdvertisingReadProvider | None:
        return {Mode.DEMO: self.demo, Mode.MANUAL: self.manual}.get(mode)

    def discoverable(self, family: Family):
        # AMC retains its independently scoped instance verification contract.
        return {Family.ADS: self.ads, Family.SP: self.sp, Family.STREAM: self.stream}.get(family)
