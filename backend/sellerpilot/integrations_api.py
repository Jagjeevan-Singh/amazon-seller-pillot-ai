"""Account-scoped integration configuration and local reconciliation."""
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import hmac
import secrets
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict, Field
import sqlalchemy as sa
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from sellerpilot import schema as db
from sellerpilot.amazon_transport import ADS_EU, MARKETPLACE_ID, SP_EU, IntegrationFailure
from sellerpilot.amazon_oauth import authorization_url, exchange_code, pkce_challenge
from sellerpilot.secret_vault import Vault, VaultUnavailable
from sellerpilot.security_admin import credential as store_credential
from sellerpilot.autopilot import audited
from sellerpilot.config import Mode
from sellerpilot.import_repository import find_account, locked_account
from sellerpilot.integrations_contracts import (
    AdProduct, AdsResource, Family, IntegrationProviders, Scope, SellingResource, VerifiedAccess,
)
from sellerpilot.providers import capabilities

CONNECTIONS = db.external_api_connections
JOBS = db.integration_jobs
ALL_STATES = ("disconnected", "configured", "authorized", "permission-limited", "synchronized", "failed")
OFFICIAL = {
    Family.ADS: ("Amazon Ads API", ADS_EU, "profiles", [item.value for item in AdsResource] +
                [item.value for item in AdProduct] + ["report_requests", "report_downloads"]),
    Family.SP: ("Selling Partner API", SP_EU, "marketplace_participation", ["marketplace_participation"] +
                [item.value for item in SellingResource] + ["report_requests", "report_downloads"]),
    Family.AMC: ("Amazon Marketing Cloud", None, "instance_access", ["instance_access", "aggregate_queries", "audiences"]),
    Family.STREAM: ("Amazon Marketing Stream", None, "subscriptions", ["subscriptions", "verified_hourly_deliveries"]),
}
BLOCKERS = {
    Family.ADS: "An approved Ads application and verified advertiser profile are required. The Ads wire adapter is unavailable.",
    Family.SP: "A verified selling partner authorization and installed discovery adapter are required.",
    Family.AMC: "An eligible AMC instance and its operation-specific grants are required.",
    Family.STREAM: "An eligible Ads profile, Stream subscription and authorized delivery destination are required.",
}


def now():
    return datetime.now(timezone.utc)


def aware(value):
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def require_production_operation(scope: Scope, family: Family, operation: str, grant: VerifiedAccess | None, *,
                                 explicitly_authorized: bool, provider_enabled: bool, safety_passed: bool,
                                 emergency_stop: bool, stamp: datetime):
    if (scope.mode != Mode.PRODUCTION or scope.marketplace_id != MARKETPLACE_ID or not explicitly_authorized
            or not provider_enabled or not safety_passed or emergency_stop or grant is None
            or grant.family != family or grant.scope != scope or operation not in grant.granted
            or not grant.verified_at <= stamp < grant.expires_at or stamp - grant.verified_at > timedelta(hours=1)):
        raise IntegrationFailure("production_locked")


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Connection(Input):
    revision: int = Field(ge=0)
    marketplace: Literal["IN"] = "IN"
    region: Literal["EU", "adapter"] | None = None
    reference: str = Field(default="", max_length=64, pattern=r"^[a-zA-Z0-9_-]*$")
    request_read_only: bool = False
    # Ads client metadata is stored in the connection record. Secrets are
    # accepted only over the authenticated local write route and are written
    # immediately to the encrypted vault, never to configuration JSON.
    client_id: str | None = Field(default=None, max_length=256, pattern=r"^[a-zA-Z0-9._:-]*$")
    client_secret: str | None = Field(default=None, max_length=8192)
    refresh_token: str | None = Field(default=None, max_length=8192)
    redirect_uri: str | None = Field(default=None, max_length=2048)


class Job(Input):
    request_id: UUID
    kind: Literal["sync", "reports"]


def connection_row(session, account, family):
    c = CONNECTIONS.c
    return session.execute(sa.select(CONNECTIONS).where(c.account_id == account, c.provider == family.value)).mappings().one_or_none()


def connection_scope(account, mode, record):
    return Scope(account, mode, MARKETPLACE_ID, record["revision"], record["reference"] or "")


def create_integration_router(engine, settings, providers: IntegrationProviders, *, discover=None):
    """The optional trusted discovery resolver is supplied at composition time, never by a request."""
    router = APIRouter(prefix="/api/v1/integrations", tags=["Amazon API Integration Centre"])

    def write(x_sellerpilot_integration: Annotated[str | None, Header()] = None,
              sec_fetch_site: Annotated[str | None, Header()] = None):
        if x_sellerpilot_integration != "1" or sec_fetch_site == "cross-site":
            raise HTTPException(403, "Use the local Integration Centre.")

    def owner(request: Request):
        if getattr(getattr(request.state, "identity", None), "role", None) != "owner":
            raise HTTPException(403, "Connection configuration requires an Owner.")

    def operator(request: Request):
        if getattr(getattr(request.state, "identity", None), "role", None) not in {"owner", "operator"}:
            raise HTTPException(403, "Local integration jobs require an Owner or Operator.")

    def resolve(account, family, record):
        if settings.mode != Mode.PRODUCTION or record is None or discover is None:
            return None
        config = record["configuration"] or {}
        scope = connection_scope(account, settings.mode, record)
        if not config.get("request_read_only") or not scope.principal_id:
            return None
        return discover(family, scope)

    def connection_view(family, record, member):
        name, endpoint, _, operations = OFFICIAL[family]
        config = (record["configuration"] or {}) if record else {}
        state, reason = "disconnected", BLOCKERS[family]
        if record and record["state"] != "disconnected":
            state = "configured"
            if discover is not None and settings.mode == Mode.PRODUCTION and record["last_verified_at"]:
                if now() - aware(record["last_verified_at"]) <= timedelta(hours=1):
                    state = record["state"] if record["state"] in ALL_STATES else "configured"
                    reason = config.get("verification_reason", reason)
                    if family == Family.SP and set(config.get("verified", ())) == {"marketplace_participation"}:
                        reason = "Amazon verified the seller marketplace only. Sales, inventory, orders and reports are not connected yet."
                    if state in {"authorized", "permission-limited", "synchronized"} and config.get("grant_expires"):
                        if datetime.fromisoformat(config["grant_expires"]) <= now():
                            state = "configured"
                            reason = "The provider verification expired. Recheck readiness."
                    if state == "authorized" and record["last_sync_at"] and aware(record["last_sync_at"]) >= aware(record["last_verified_at"]):
                        state = "synchronized"
        granted = set(config.get("verified", ())) if state in {"authorized", "permission-limited", "synchronized"} else set()
        return {
            "provider": family, "name": name, "state": state, "reason": reason,
            "marketplace": "IN", "region": "EU" if family in {Family.ADS, Family.SP} else "adapter", "endpoint": endpoint,
            "revision": record["revision"] if record else 0,
            "reference": record["reference"] if record and member else None,
            "request_read_only": config.get("request_read_only", False),
            "last_verified_at": aware(record["last_verified_at"]) if record and record["last_verified_at"] else None,
            "last_sync_at": aware(record["last_sync_at"]) if state == "synchronized" else None,
            "operations": [{"name": key, "status": "verified" if key in granted else "unavailable"} for key in operations],
        }

    @router.get("")
    def index(request: Request):
        role = getattr(getattr(request.state, "identity", None), "role", None)
        member = role == "owner"
        storage_ready = True
        with Session(engine) as session:
            try:
                account = find_account(session, settings.mode)
                records = {item["provider"]: item for item in session.execute(sa.select(CONNECTIONS).where(
                    CONNECTIONS.c.account_id == account)).mappings()}
                jobs = [job_view(row) for row in session.execute(sa.select(JOBS).where(JOBS.c.account_id == account)
                                                                .order_by(JOBS.c.id.desc()).limit(30)).mappings()]
            except DBAPIError as exc:
                session.rollback()
                # Preserve pre-migration capability discovery without treating it as ready storage.
                missing_schema = getattr(exc.orig, "sqlstate", None) in {"42P01", "42703"} or (
                    engine.dialect.name == "sqlite" and str(exc.orig).startswith(("no such table:", "no such column:")))
                if not missing_schema:
                    raise
                storage_ready, records, jobs = False, {}, []
            return {
                "mode": settings.mode, "can_configure": storage_ready and member,
                "can_run_local": storage_ready and role in {"owner", "operator"},
                "live_dispatch": "locked", "storage_ready": storage_ready,
                "marketplace": {"code": "IN", "label": "Amazon India", "id": MARKETPLACE_ID, "currency": "INR", "region": "EU"},
                "capabilities": capabilities(settings.mode),
                "connections": [connection_view(family, records.get(family.value), member) for family in Family],
                "jobs": jobs,
            }

    @router.get("/ads/oauth/start", dependencies=[Depends(owner)])
    def ads_oauth_start():
        with Session(engine) as session:
            account = find_account(session, settings.mode)
            record = connection_row(session, account, Family.ADS)
        config = (record["configuration"] or {}) if record else {}
        client_id = config.get("client_id") or settings.ads_client_id
        redirect_uri = config.get("redirect_uri")
        if settings.mode is not Mode.PRODUCTION or not client_id:
            raise HTTPException(409, "Save an Amazon Ads Client ID in Production first.")
        if not redirect_uri or not redirect_uri.startswith("https://"):
            raise HTTPException(422, "Save the exact HTTPS OAuth Redirect URI registered with Amazon.")
        verifier = secrets.token_urlsafe(48)
        url = authorization_url(client_id, redirect_uri, state=verifier, code_challenge=pkce_challenge(verifier))
        result = JSONResponse({"authorization_url": url, "redirect_uri": redirect_uri,
                               "scope": "advertising::campaign_management"})
        result.set_cookie("sellerpilot_ads_oauth_state", verifier, max_age=600, httponly=True,
                          secure=True, samesite="lax", path="/")
        return result

    @router.get("/ads/oauth/callback")
    def ads_oauth_callback(request: Request, code: str | None = None, state: str | None = None,
                           error: str | None = None):
        expected = request.cookies.get("sellerpilot_ads_oauth_state")
        if not expected or not state or not hmac.compare_digest(expected, state):
            raise HTTPException(400, "The Amazon Ads authorization state is invalid or expired.")
        if error:
            raise HTTPException(400, "Amazon Ads authorization was declined.")
        if not code or any(char.isspace() for char in code):
            raise HTTPException(400, "Amazon did not return a valid authorization code.")
        owner(request)
        with Session(engine) as session:
            account = find_account(session, settings.mode)
            record = connection_row(session, account, Family.ADS)
        config = (record["configuration"] or {}) if record else {}
        client_id, redirect_uri = config.get("client_id"), config.get("redirect_uri")
        if settings.mode is not Mode.PRODUCTION or not client_id or not redirect_uri:
            raise HTTPException(409, "Amazon Ads connection configuration is incomplete.")
        try:
            exchange_code("ads", client_id, redirect_uri, code, code_verifier=state)
        except (ValueError, VaultUnavailable, IntegrationFailure) as exc:
            raise HTTPException(502, "Amazon Ads token exchange failed. Review the authorized client and redirect URI.") from exc
        result = RedirectResponse("/integrations?ads_oauth=success", status_code=303)
        result.delete_cookie("sellerpilot_ads_oauth_state", path="/")
        return result

    @router.get("/ads/profiles", dependencies=[Depends(owner)])
    def ads_profiles():
        with Session(engine) as session:
            account = find_account(session, settings.mode)
            record = connection_row(session, account, Family.ADS)
        if settings.mode is not Mode.PRODUCTION or record is None:
            raise HTTPException(409, "Configure the Amazon Ads Production connection first.")
        adapter = providers.advertising(settings.mode)
        if adapter is None or not hasattr(adapter, "profiles"):
            raise HTTPException(503, "The Amazon Ads provider is unavailable.")
        config = record["configuration"] or {}
        scope = connection_scope(account, settings.mode, record)
        try:
            profiles = adapter.profiles(scope)
        except IntegrationFailure as exc:
            raise HTTPException(502, "Amazon Ads profile retrieval failed: " + exc.kind) from exc
        return {"profiles": [{key: profile.get(key) for key in
                               ("profileId", "countryCode", "currencyCode", "accountInfo", "accountType")}
                              for profile in profiles], "marketplace": "IN", "region": "EU",
                "configured_profile": config.get("profile_id")}

    def revise(family, revision, reference, payload):
        c = CONNECTIONS.c
        with Session(engine) as session, session.begin():
            account = locked_account(session, settings.mode)
            old = connection_row(session, account, family)
            if revision != (old["revision"] if old else 0):
                raise HTTPException(409, "This connection changed. Refresh before saving.")
            values = dict(revision=revision + 1, reference=reference, last_verified_at=None, last_sync_at=None,
                          state="configured" if payload is not None else "disconnected", configuration=payload)
            if old:
                session.execute(CONNECTIONS.update().where(c.account_id == account, c.id == old["id"]).values(**values))
            else:
                session.execute(CONNECTIONS.insert().values(account_id=account, provider=family.value, **values))
            audited(session, account, "integration_connection", {"provider": family, "state": values["state"], "revision": values["revision"]})
        return {"state": values["state"], "revision": values["revision"]}

    @router.put("/{family}/configuration", dependencies=[Depends(write), Depends(owner)])
    def configure(family: Family, body: Connection):
        expected_region = "EU" if family in {Family.ADS, Family.SP} else "adapter"
        if body.region not in {None, expected_region}:
            raise HTTPException(422, "Choose the verified provider region for this connection.")
        if body.request_read_only and settings.mode != Mode.PRODUCTION:
            raise HTTPException(409, "Read-only discovery consent belongs to the Production workspace.")
        if family is Family.ADS:
            if not body.client_id and not settings.ads_client_id:
                raise HTTPException(422, "Amazon Ads Client ID is required.")
            if body.redirect_uri and not body.redirect_uri.startswith("https://"):
                raise HTTPException(422, "OAuth Redirect URI must use HTTPS.")
            client_id = body.client_id or settings.ads_client_id
            # Keep the non-secret identifier available to the provider for the
            # current process and persist it only as connection metadata.
            settings.ads_client_id = client_id
            vault = Vault(settings.security_vault_key_file)
            try:
                if body.client_secret:
                    store_credential(engine, settings, vault, "ads_client_secret", body.client_secret)
                if body.refresh_token:
                    store_credential(engine, settings, vault, "ads_refresh_token", body.refresh_token)
            except VaultUnavailable as exc:
                raise HTTPException(503, str(exc)) from exc
            payload = {
                "marketplace": body.marketplace, "region": expected_region,
                "request_read_only": body.request_read_only, "client_id": client_id,
                "redirect_uri": body.redirect_uri, "scope": "advertising::campaign_management",
                "profile_id": body.reference or None,
            }
            return revise(family, body.revision, body.reference or None, payload)
        if any(value for value in (body.client_id, body.client_secret, body.refresh_token, body.redirect_uri)):
            raise HTTPException(422, "Ads credential fields are valid only for the Amazon Ads connection.")
        return revise(family, body.revision, body.reference or None,
                      {**body.model_dump(exclude={"revision", "reference", "client_id", "client_secret", "refresh_token", "redirect_uri"}), "region": expected_region})

    @router.delete("/{family}/configuration/{revision}", dependencies=[Depends(write), Depends(owner)])
    def disconnect(family: Family, revision: int):
        return revise(family, revision, None, None)

    @router.post("/{family}/validate", dependencies=[Depends(write), Depends(owner)])
    def validate(family: Family):
        with Session(engine) as session:
            account = find_account(session, settings.mode)
            record = connection_row(session, account, family)
        if not record or record["state"] == "disconnected":
            return {"state": "disconnected", "performed_provider_request": False, "reason": BLOCKERS[family]}
        adapter = resolve(account, family, record)
        if adapter is None:
            return {"state": "configured", "performed_provider_request": False, "reason": BLOCKERS[family]}
        scope = connection_scope(account, settings.mode, record)
        config = {**(record["configuration"] or {}), "verified": [], "grant_expires": None}
        stamp = now()
        try:
            grant = adapter.discover(scope)
            if (grant.family != family or grant.scope != scope
                    or not aware(grant.verified_at) <= stamp + timedelta(seconds=10) < aware(grant.expires_at)
                    or stamp - aware(grant.verified_at) > timedelta(hours=1)):
                raise IntegrationFailure("grant_mismatch")
            allowed = set(grant.granted) & set(OFFICIAL[family][3])
            config.update(verified=sorted(allowed), grant_expires=aware(grant.expires_at).isoformat())
            state = "authorized" if OFFICIAL[family][2] in allowed else "permission-limited"
            reason = "The provider verified scope and grants. Dispatch remains locked." if state == "authorized" else "The required read grant is missing."
        except IntegrationFailure as exc:
            state = "permission-limited" if exc.kind == "access_denied" else "failed"
            reason = "The provider denied access." if state == "permission-limited" else "Provider verification failed. Review the authorized connector."
        with Session(engine) as session, session.begin():
            current_account = locked_account(session, settings.mode)
            active = connection_row(session, current_account, family)
            if (current_account != account or active is None or active["revision"] != record["revision"]
                    or active["last_verified_at"] and aware(active["last_verified_at"]) > stamp):
                raise HTTPException(409, "Connection changed during validation.")
            config["verification_reason"] = reason
            c = CONNECTIONS.c
            session.execute(CONNECTIONS.update().where(c.account_id == account, c.id == active["id"]).values(
                state=state, configuration=config, last_verified_at=stamp, last_sync_at=None))
            audited(session, account, "integration_verified", {"provider": family, "state": state})
        return {"state": state, "performed_provider_request": True, "reason": reason}

    @router.post("/local/jobs", dependencies=[Depends(write), Depends(operator)])
    def local_job(body: Job):
        provider = providers.local(settings.mode)
        if provider is None:
            raise HTTPException(409, "Local reconciliation is available in Demo and Manual modes.")
        key, source = body.request_id.hex, settings.mode.value
        c = JOBS.c
        with Session(engine) as session, session.begin():
            account = locked_account(session, settings.mode)
            existing = session.execute(sa.select(JOBS).where(c.account_id == account, c.request_key == key)).mappings().one_or_none()
            if existing:
                if existing["kind"] != body.kind:
                    raise HTTPException(409, "This request identifier belongs to another operation.")
                return job_view(existing)
            previous = session.scalar(sa.select(c.cursor).where(c.account_id == account, c.kind == body.kind,
                                     c.source == source).order_by(c.id.desc()).limit(1)) or 0
            result = provider.reconcile(session, account, previous)
            if result.source != source:
                raise HTTPException(409, "The local provider did not match this workspace.")
            summary = jsonable_encoder(asdict(result))
            ctype = "simulated" if settings.mode == Mode.DEMO else "reconciled"
            values = dict(account_id=account, request_key=key, kind=body.kind, source=source, state=ctype,
                          cursor=result.cursor, summary=summary, finished_at=now())
            session.execute(JOBS.insert().values(**values))
            audited(session, account, "integration_local_job", {"kind": body.kind, "source": source, "state": ctype})
            return job_view(values)

    return router


def job_view(row):
    summary = {key: value for key, value in row["summary"].items() if key not in {"signature", "remote_reference"}}
    metadata = {key: row[key] for key in ("request_key", "kind", "source", "state", "cursor")}
    return {**metadata, "summary": summary, "finished_at": aware(row["finished_at"]),
            "amazon_receipt": "verified" if row["summary"].get("remote_reference") else None}
