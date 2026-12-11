from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
import httpx
import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

from sellerpilot import schema as db
from sellerpilot.amazon_transport import (
    ADS_EU, ADS_LWA, ADS_PROFILES, ADS_SP_CAMPAIGNS, MARKETPLACE_ID, SP_LWA, SP_PARTICIPATION, CredentialPair, IntegrationFailure,
    JsonTransport, RefreshLifecycle, SpMarketplaceProbe, pages,
)
from sellerpilot.amazon_readonly import AmazonAdsReadOnlyProvider
from sellerpilot.config import Mode, Settings
from sellerpilot.db import open_engine
from sellerpilot.import_repository import locked_account
from sellerpilot.integrations_api import create_integration_router, require_production_operation
from sellerpilot.integrations_contracts import (
    AdProduct, AdsResource, ApprovedChange, Family, Page, PageQuery, ReportReceipt, ReportRequest, Scope, VerifiedAccess,
)
from sellerpilot.integration_report_jobs import ProviderReportJobs
from sellerpilot.integrations_local import local_integration_providers

BASE = "/api/v1/integrations"
MARKER = {"X-SellerPilot-Integration": "1"}
NOW = datetime(2026, 12, 6, 12, tzinfo=timezone.utc)


@pytest.fixture
def services(tmp_path):
    engine = open_engine(f"sqlite:///{(tmp_path / 'integrations.db').as_posix()}")
    db.metadata.create_all(engine)
    providers = local_integration_providers(engine)

    def client(mode, discover=None, role="owner"):
        app = FastAPI()

        @app.middleware("http")
        async def identity(request: Request, call_next):
            request.state.identity = SimpleNamespace(role=role)
            return await call_next(request)

        settings = Settings(database_url=str(engine.url), mode=mode)
        app.include_router(create_integration_router(engine, settings, providers, discover=discover))
        return TestClient(app)

    yield engine, providers, client
    engine.dispose()


def test_scoped_configuration_has_no_network_and_does_not_grant_access(services):
    _, _, connect = services
    demo = connect(Mode.DEMO, discover=lambda *_: pytest.fail("Unexpected discovery"))
    manual = connect(Mode.MANUAL)
    assert demo.get(BASE).json()["live_dispatch"] == "locked"
    path = BASE + "/sp/configuration"
    payload = {"revision": 0, "marketplace": "IN", "region": "EU", "reference": "merchant-reference"}
    assert demo.put(path, json=payload).status_code == 403
    assert demo.put(path, headers={**MARKER, "Sec-Fetch-Site": "cross-site"}, json=payload).status_code == 403
    assert connect(Mode.DEMO, role="operator").put(path, headers=MARKER, json=payload).status_code == 403
    assert demo.put(path, headers=MARKER, json={**payload, "marketplace": "US"}).status_code == 422
    assert demo.put(path, headers=MARKER, json={**payload, "client_secret": "fixture"}).status_code == 422
    assert demo.put(path, headers=MARKER, json=payload).json() == {"state": "configured", "revision": 1}
    assert demo.put(path, headers=MARKER, json=payload).status_code == 409
    report = demo.post(BASE + "/sp/validate", headers=MARKER).json()
    assert report["state"] == "configured" and report["performed_provider_request"] is False
    sp = lambda response: next(row for row in response.json()["connections"] if row["provider"] == "sp")
    shown = sp(demo.get(BASE))
    assert shown["last_verified_at"] is None and shown["reference"] == "merchant-reference"
    assert sp(connect(Mode.DEMO, role="viewer").get(BASE))["reference"] is None
    assert sp(manual.get(BASE))["state"] == "disconnected"
    assert demo.delete(path + "/1", headers=MARKER).json()["state"] == "disconnected"


def test_validation_uses_only_explicit_scoped_production_discovery(services):
    _, _, connect = services
    class Resolver:
        called = 0
        mode = "partial"

        def discover(self, scope):
            self.called += 1
            moment = datetime.now(timezone.utc)
            if self.mode == "failed":
                raise IntegrationFailure("rate_limited")
            if self.mode == "denied":
                raise IntegrationFailure("access_denied")
            granted = {"inventory"} if self.mode == "partial" else {"marketplace_participation"}
            return VerifiedAccess(Family.SP, scope, moment, moment + timedelta(minutes=10), frozenset(granted))

    adapter = Resolver()
    production = connect(Mode.PRODUCTION, lambda family, scope: adapter)
    path = BASE + "/sp/configuration"
    config = {"revision": 0, "reference": "official-reference", "request_read_only": False}
    assert production.put(path, headers=MARKER, json=config).status_code == 200
    assert production.post(BASE + "/sp/validate", headers=MARKER).json()["performed_provider_request"] is False
    assert adapter.called == 0
    assert production.put(path, headers=MARKER, json={**config, "revision": 1, "request_read_only": True}).status_code == 200
    for mode, state in [("partial", "permission-limited"), ("verified", "authorized"),
                        ("failed", "failed"), ("denied", "permission-limited")]:
        adapter.mode = mode
        response = production.post(BASE + "/sp/validate", headers=MARKER)
        assert response.status_code == 200, response.text
        assert response.json()["state"] == state
    assert adapter.called == 4 and production.get(BASE).json()["live_dispatch"] == "locked"
    assert production.post(BASE + "/local/jobs", headers=MARKER,
                           json={"kind": "sync", "request_id": str(uuid4())}).status_code == 409


def test_manual_reconciliation_handles_rollbacks_and_demo_isolation(services):
    engine, providers, connect = services
    started = datetime.now(timezone.utc)
    with Session(engine) as session, session.begin():
        account = locked_account(session, Mode.MANUAL)
        values = {"account_id": account, "kind": "business", "filename": "fixture.csv", "sha256": "b" * 64,
                  "status": "committed", "original": b"test fixture", "options": {}, "row_count": 12,
                  "created_at": started, "source_key": "seed-a"}
        first = session.scalar(db.import_jobs.insert().values(**values).returning(db.import_jobs.c.id))
    manual = connect(Mode.MANUAL)
    call = lambda client, kind="sync", token=None: client.post(BASE + "/local/jobs", headers=MARKER,
            json={"kind": kind, "request_id": token or str(uuid4())})
    token = str(uuid4())
    report = call(manual, token=token).json()
    assert report["state"] == "reconciled" and report["summary"]["added"] == 1 and report["amazon_receipt"] is None
    assert call(manual, token=token).json() == report
    assert call(manual, kind="reports", token=token).status_code == 409
    with Session(engine) as session, session.begin():
        session.execute(db.import_jobs.update().where(db.import_jobs.c.id == first).values(status="rolled_back", rolled_back_at=started))
    again = call(manual).json()
    assert again["summary"]["rolled_back"] == 1 and again["summary"]["committed"] == 0
    assert again["summary"]["fingerprint"] != report["summary"]["fingerprint"]
    demo = connect(Mode.DEMO)
    assert demo.get(BASE).json()["jobs"] == []
    assert call(demo, token=token).json()["state"] == "simulated"
    assert call(demo, "reports").json()["summary"]["source_rows"] == 0
    change = ApprovedChange("fixture", "1", {"bid_minor": 8}, "approval-fixture", "deduplicate")
    scope = Scope(1, Mode.DEMO, MARKETPLACE_ID, 1, "demo-seller")
    result = providers.demo.preview_operation(scope, change)
    assert result.state == "simulated" and not result.provider_confirmed
    assert providers.demo.preview_operation(scope, change) == result


def test_production_gate_requires_scope_grant_approval_and_safety():
    scope = Scope(2, Mode.PRODUCTION, MARKETPLACE_ID, 1, "seller-reference")
    grant = VerifiedAccess(Family.ADS, scope, NOW, NOW + timedelta(minutes=10), frozenset({"bids"}))
    conditions = dict(explicitly_authorized=True, provider_enabled=True, safety_passed=True, emergency_stop=False, stamp=NOW)
    assert require_production_operation(scope, Family.ADS, "bids", grant, **conditions) is None
    for key, bad in [("explicitly_authorized", False), ("provider_enabled", False), ("safety_passed", False),
                     ("emergency_stop", True), ("stamp", NOW + timedelta(hours=2))]:
        with pytest.raises(IntegrationFailure, match="production_locked"):
            require_production_operation(scope, Family.ADS, "bids", grant, **(conditions | {key: bad}))
    for other in [None, VerifiedAccess(Family.SP, scope, NOW, grant.expires_at, grant.granted),
                  VerifiedAccess(Family.ADS, Scope(3, Mode.PRODUCTION, MARKETPLACE_ID, 1, "other"), NOW, grant.expires_at, grant.granted)]:
        with pytest.raises(IntegrationFailure, match="production_locked"):
            require_production_operation(scope, Family.ADS, "bids", other, **conditions)


def test_provider_report_reservation_reconciliation_and_replay(services):
    engine, _, connect = services
    def guard(scope, family, operation, grant):
        require_production_operation(scope, family, operation, grant, explicitly_authorized=True,
            provider_enabled=True, safety_passed=True, emergency_stop=False, stamp=NOW)
    tracker = ProviderReportJobs(engine, guard)
    with Session(engine) as session, session.begin():
        account = locked_account(session, Mode.PRODUCTION)
        session.execute(db.external_api_connections.insert().values(account_id=account, provider="sp",
            state="authorized", revision=1, reference="fixture-seller"))
    scope = Scope(account, Mode.PRODUCTION, MARKETPLACE_ID, 1, "fixture-seller")
    grant = VerifiedAccess(Family.SP, scope, NOW, NOW + timedelta(minutes=15), frozenset({"report_requests", "report_downloads"}))
    plan = ReportRequest("fixture-aggregate", NOW.date(), NOW.date(), "idempotent-fixture")
    assert tracker.reserve(scope, Family.SP, plan, grant)
    assert not tracker.reserve(scope, Family.SP, plan, grant)
    with pytest.raises(IntegrationFailure, match="unconfirmed_report_receipt"):
        tracker.record(scope, Family.SP, plan, grant, ReportReceipt("invented", "ready", False))
    assert tracker.record(scope, Family.SP, plan, grant, ReportReceipt("", "unknown", False)) == "unknown"
    assert not tracker.reserve(scope, Family.SP, plan, grant)
    accepted = ReportReceipt("official-fixture-id", "ready", True)
    assert tracker.record(scope, Family.SP, plan, grant, accepted) == "ready"
    assert tracker.record(scope, Family.SP, plan, grant, accepted) == "ready"
    with pytest.raises(IntegrationFailure, match="report_receipt_mismatch"):
        tracker.record(scope, Family.SP, plan, grant, ReportReceipt("other-id", "downloaded", True))
    assert tracker.record(scope, Family.SP, plan, grant, ReportReceipt("official-fixture-id", "downloaded", True)) == "downloaded"
    assert connect(Mode.PRODUCTION).get(BASE).json()["jobs"][0]["amazon_receipt"] == "verified"


def test_official_participation_fixture_refresh_retry_and_token_rotation():
    history = []
    wait = []
    credential = [CredentialPair("mock-client-secret", "mock-refresh-token", "rev-one")]

    def answer(request):
        history.append((request.method, str(request.url)))
        if str(request.url) == SP_LWA:
            fields = dict(item.split("=", 1) for item in request.content.decode().split("&"))
            assert fields["grant_type"] == "refresh_token" and "scope" not in fields
            return httpx.Response(200, json={"access_token": "fixture-access", "token_type": "bearer", "expires_in": 3600})
        assert str(request.url) == SP_PARTICIPATION
        assert request.headers["x-amz-access-token"] == "fixture-access"
        assert request.headers.get("x-amz-date") and request.headers["User-Agent"].startswith("SellerPilotAI/")
        if sum(url == SP_PARTICIPATION for _, url in history) == 1:
            return httpx.Response(429, headers={"Retry-After": "2"})
        return httpx.Response(200, json={"payload": [
            {"marketplace": {"id": MARKETPLACE_ID, "countryCode": "IN"}, "participation": {"isParticipating": True}},
            {"marketplace": {"id": "fixture-other", "countryCode": "US"}, "participation": {"isParticipating": True}},
        ]})

    wire = JsonTransport(transport=httpx.MockTransport(answer), wait=wait.append, clock=lambda: NOW, jitter=lambda: 0)
    cache = RefreshLifecycle(wire, lambda family, scope: credential[0], lambda *args: True, clock=lambda: NOW)
    scope = Scope(1, Mode.PRODUCTION, MARKETPLACE_ID, 1, "seller-fixture")
    try:
        assert SpMarketplaceProbe(wire, cache, clock=lambda: NOW).check(scope, "fixture-client")
        assert wait == [2]
        assert cache.access_token(Family.SP, scope, "fixture-client").value == "fixture-access"
        assert sum(url == SP_LWA for _, url in history) == 1
        credential[0] = CredentialPair("mock-client-secret", "mock-replacement-token", "rev-two")
        cache.access_token(Family.SP, scope, "fixture-client")
        assert sum(url == SP_LWA for _, url in history) == 2
        cache.discard(Family.SP, scope)
        cache.access_token(Family.SP, scope, "fixture-client")
        assert sum(url == SP_LWA for _, url in history) == 3
        with pytest.raises(IntegrationFailure, match="marketplace_unavailable"):
            SpMarketplaceProbe(wire, cache).check(Scope(1, Mode.SANDBOX, MARKETPLACE_ID, 1, "fixture"), "fixture-client")
    finally:
        wire.close()


def test_ads_india_profile_and_campaign_discovery_is_read_only():
    history = []
    def answer(request):
        history.append((request.method, str(request.url), request.headers))
        if str(request.url) == ADS_LWA:
            return httpx.Response(200, json={"access_token": "ads-access", "token_type": "bearer", "expires_in": 3600})
        if str(request.url) == ADS_PROFILES:
            return httpx.Response(200, json=[
                {"profileId": "profile-in", "countryCode": "IN", "accountInfo": {"type": "seller"}},
                {"profileId": "profile-us", "countryCode": "US"},
            ])
        assert str(request.url) == ADS_SP_CAMPAIGNS
        assert request.headers["Amazon-Advertising-API-Scope"] == "profile-in"
        assert request.headers["Amazon-Advertising-API-ClientId"] == "ads-client"
        return httpx.Response(200, json={"campaigns": [{"campaignId": "c-1", "name": "Bold Brew"}], "nextToken": "next"})

    settings = Settings(mode=Mode.PRODUCTION, ads_client_id="ads-client")
    wire = JsonTransport(transport=httpx.MockTransport(answer), clock=lambda: NOW)
    cache = RefreshLifecycle(wire, lambda family, scope: CredentialPair("client-secret", "refresh", "v1"),
                             lambda *args: True, clock=lambda: NOW)
    scope = Scope(1, Mode.PRODUCTION, MARKETPLACE_ID, 2, "profile-in")
    try:
        provider = AmazonAdsReadOnlyProvider(settings, wire, cache)
        grant = provider.discover(scope)
        assert grant.family is Family.ADS
        assert grant.granted == frozenset({"profiles", "campaigns"})
        page = provider.read(grant, AdsResource.CAMPAIGNS, AdProduct.SP, PageQuery())
        assert page.items[0]["campaignId"] == "c-1" and page.cursor == "next"
        assert all("client-secret" not in str(item) and "refresh" not in str(item) for item in history)
        with pytest.raises(IntegrationFailure, match="production_writes_locked"):
            provider.change(None)
    finally:
        wire.close()


def test_no_unverified_urls_redirects_or_retries_after_ambiguous_post():
    requests = []
    def answer(request):
        requests.append(str(request.url))
        if request.method == "POST":
            return httpx.Response(503)
        return httpx.Response(307, headers={"Location": "https://example.invalid/untrusted"})
    wire = JsonTransport(transport=httpx.MockTransport(answer))
    try:
        with pytest.raises(IntegrationFailure, match="unverified_contract"):
            wire.request("GET", "https://example.invalid")
        with pytest.raises(IntegrationFailure, match="provider_rejected"):
            wire.request("GET", SP_PARTICIPATION)
        with pytest.raises(IntegrationFailure, match="outcome_unknown"):
            wire.request("POST", SP_LWA)
        assert requests == [SP_PARTICIPATION, SP_LWA]
    finally:
        wire.close()


def test_cursor_iteration_bounds_and_detects_repeated_cursor():
    catalog = {None: Page((1,), "cursor-1"), "cursor-1": Page((2,), None)}
    assert [item for page in pages(catalog.get) for item in page.items] == [1, 2]
    with pytest.raises(IntegrationFailure, match="pagination_limit"):
        list(pages(catalog.get, max_pages=1))
    with pytest.raises(IntegrationFailure, match="invalid_pagination_cursor"):
        list(pages(lambda _: Page((), "repeat")))
