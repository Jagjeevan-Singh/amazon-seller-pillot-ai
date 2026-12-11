"""Verified HTTPS contracts. This module is never activated by workspace settings alone."""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
import json
from random import random
import ssl
from threading import Lock
from time import monotonic, sleep
from typing import Callable, Iterator, TypeVar

import httpx
from pydantic import BaseModel, Field, StrictBool, StrictInt, ValidationError
import sqlalchemy as sa
from sqlalchemy.orm import Session

from sellerpilot.config import Mode
from sellerpilot.import_repository import find_account
from sellerpilot.integrations_contracts import Family, Page, Scope, Token
from sellerpilot.secret_vault import Vault
from sellerpilot.security_identity import credential_scope
from sellerpilot.schema import security_vault

MARKETPLACE_ID = "A21TJRUUN4KGV"
SP_EU = "https://sellingpartnerapi-eu.amazon.com"
ADS_EU = "https://advertising-api-eu.amazon.com"
SP_LWA = "https://api.amazon.com/auth/o2/token"
ADS_LWA = "https://api.amazon.co.uk/auth/o2/token"
SP_PARTICIPATION = SP_EU + "/sellers/v1/marketplaceParticipations"
ADS_PROFILES = ADS_EU + "/v2/profiles"
ADS_SP_CAMPAIGNS = ADS_EU + "/sp/campaigns/list"
USER_AGENT = "SellerPilotAI/0.1 (Language=Python)"
MAX_BYTES = 2 * 1024 * 1024


class IntegrationFailure(RuntimeError):
    def __init__(self, kind: str, retry_after: float | None = None):
        super().__init__(kind)
        self.kind, self.retry_after = kind, retry_after


def utc_now():
    return datetime.now(timezone.utc)


def retry_delay(raw, now):
    if not raw:
        return None
    if raw.isascii() and raw.isdigit() and len(raw) <= 9:
        return float(raw)
    try:
        stamp = parsedate_to_datetime(raw)
        return max(0.0, (stamp - now).total_seconds()) if stamp.tzinfo else None
    except (TypeError, ValueError, OverflowError):
        return None


class JsonTransport:
    """Bounded, region-allowlisted transport with an injectable HTTP wire for contract tests."""

    def __init__(self, *, transport=None, wait=sleep, clock=utc_now, jitter=random, tick=monotonic):
        tls = ssl.create_default_context()
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        self.client = httpx.Client(verify=tls, trust_env=False, follow_redirects=False,
                                   timeout=httpx.Timeout(12, connect=4), transport=transport)
        self.wait, self.clock, self.jitter, self.tick = wait, clock, jitter, tick
        self._rate_lock = Lock()
        self._credits, self._last = 15.0, tick()

    def close(self):
        self.client.close()

    def _reserve_sellers_call(self):
        # Default Sellers v1 usage plan. Provider Retry-After is handled separately.
        with self._rate_lock:
            stamp = self.tick()
            self._credits = min(15.0, self._credits + max(0.0, stamp - self._last) * 0.016)
            self._last = stamp
            if self._credits < 1:
                raise IntegrationFailure("rate_limited", (1.0 - self._credits) / 0.016)
            self._credits -= 1

    def request(self, method, url, *, headers=None, form=None, json_body=None):
        allowed = {("POST", SP_LWA), ("POST", ADS_LWA), ("GET", SP_PARTICIPATION),
                   ("GET", ADS_PROFILES), ("POST", ADS_SP_CAMPAIGNS)}
        if (method, url) not in allowed:
            raise IntegrationFailure("unverified_contract")
        total = 3 if method == "GET" else 1
        for attempt in range(total):
            if url == SP_PARTICIPATION:
                self._reserve_sellers_call()
            try:
                request_headers = dict(headers or {})
                if json_body is not None:
                    request_headers.setdefault("Content-Type", "application/json")
                if json_body is not None:
                    request_args = {"headers": request_headers, "content": json.dumps(json_body).encode()}
                else:
                    request_args = {"headers": request_headers, "data": form}
                with self.client.stream(method, url, **request_args) as reply:
                    status, delay = reply.status_code, retry_delay(reply.headers.get("Retry-After"), self.clock())
                    if status == 200:
                        output = bytearray()
                        for chunk in reply.iter_bytes(chunk_size=8192):
                            output.extend(chunk)
                            if len(output) > MAX_BYTES:
                                raise IntegrationFailure("response_too_large")
                        try:
                            return json.loads(output)
                        except (ValueError, UnicodeError):
                            raise IntegrationFailure("invalid_response") from None
            except httpx.TransportError:
                status, delay = 0, None
            if status in {401, 403}:
                raise IntegrationFailure("access_denied")
            if status not in {0, 429, 500, 502, 503, 504}:
                raise IntegrationFailure("provider_rejected")
            if attempt + 1 >= total or (delay is not None and delay > 15):
                reason = "rate_limited" if status == 429 else "retryable_read_failed" if method == "GET" else "outcome_unknown"
                raise IntegrationFailure(reason, delay)
            self.wait(max(delay or 0, 2 ** attempt + self.jitter()))
        raise AssertionError("No transport outcome")


@dataclass(frozen=True)
class CredentialPair:
    client_secret: str = field(repr=False)
    refresh_token: str = field(repr=False)
    version: str = field(repr=False)


class VaultCredentialReader:
    def __init__(self, engine, vault: Vault):
        self.engine, self.vault = engine, vault

    def __call__(self, family: Family, scope: Scope) -> CredentialPair:
        if scope.mode != Mode.PRODUCTION or family not in {Family.ADS, Family.SP}:
            raise IntegrationFailure("credential_scope_unavailable")
        names = [family.value + suffix for suffix in ("_client_secret", "_refresh_token")]
        c = security_vault.c
        with Session(self.engine) as session:
            if scope.marketplace_id != MARKETPLACE_ID or find_account(session, Mode.PRODUCTION) != scope.account_id:
                raise IntegrationFailure("credential_scope_unavailable")
            rows = dict(session.execute(sa.select(c.name, c.envelope).where(c.account_id == scope.account_id,
                                                                           c.name.in_(names))).all())
        if len(rows) != 2:
            raise IntegrationFailure("credential_unavailable")
        values = [self.vault.open(rows[name], credential_scope(scope.account_id, name)).decode() for name in names]
        version = sha256(b"".join(sha256(rows[name]).digest() for name in names)).hexdigest()
        return CredentialPair(*values, version)


class TokenReply(BaseModel):
    access_token: str = Field(min_length=1, max_length=2048)
    token_type: str
    expires_in: StrictInt = Field(gt=0, le=86400)


class RefreshLifecycle:
    def __init__(self, wire: JsonTransport, credentials: Callable, allowed: Callable, *, clock=utc_now):
        self.wire, self.credentials, self.allowed, self.clock = wire, credentials, allowed, clock
        self._lock = Lock()
        self._tokens: dict[tuple, tuple[str, Token]] = {}

    def access_token(self, family, scope, client_id):
        if family not in {Family.ADS, Family.SP} or scope.mode != Mode.PRODUCTION or not self.allowed(family, scope):
            raise IntegrationFailure("authorization_required")
        cache_key = (family, scope, client_id)
        with self._lock:
            credentials = self.credentials(family, scope)
            now = self.clock()
            self._tokens = {key: value for key, value in self._tokens.items() if value[1].expires_at > now}
            existing = self._tokens.get(cache_key)
            if existing and existing[0] == credentials.version and existing[1].expires_at > now + timedelta(seconds=60):
                return existing[1]
            url = SP_LWA if family == Family.SP else ADS_LWA
            payload = self.wire.request("POST", url, form={"grant_type": "refresh_token", "client_id": client_id,
                         "client_secret": credentials.client_secret, "refresh_token": credentials.refresh_token})
            try:
                reply = TokenReply.model_validate(payload)
            except ValidationError:
                raise IntegrationFailure("invalid_token_response") from None
            if reply.token_type.lower() != "bearer" or any(char.isspace() for char in reply.access_token):
                raise IntegrationFailure("invalid_token_response")
            token = Token(reply.access_token, now + timedelta(seconds=min(reply.expires_in, 3600)))
            self._tokens[cache_key] = (credentials.version, token)
            return token

    def discard(self, family, scope):
        with self._lock:
            for key in tuple(self._tokens):
                if key[:2] == (family, scope):
                    del self._tokens[key]


class Marketplace(BaseModel):
    id: str
    countryCode: str


class Participation(BaseModel):
    isParticipating: StrictBool


class MarketplaceItem(BaseModel):
    marketplace: Marketplace
    participation: Participation


class ParticipationReply(BaseModel):
    payload: list[MarketplaceItem] = Field(max_length=200)


class SpMarketplaceProbe:
    """Checks marketplace participation only. It cannot establish account ownership or roles."""

    def __init__(self, wire, tokens, *, clock=utc_now):
        self.wire, self.tokens, self.clock = wire, tokens, clock

    def check(self, scope: Scope, client_id: str) -> bool:
        if scope.marketplace_id != MARKETPLACE_ID or scope.mode != Mode.PRODUCTION:
            raise IntegrationFailure("marketplace_unavailable")
        token = self.tokens.access_token(Family.SP, scope, client_id)
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT, "x-amz-access-token": token.value,
                   "x-amz-date": self.clock().strftime("%Y%m%dT%H%M%SZ")}
        try:
            payload = self.wire.request("GET", SP_PARTICIPATION, headers=headers)
            result = ParticipationReply.model_validate(payload)
        except ValidationError:
            raise IntegrationFailure("invalid_participation_response") from None
        except IntegrationFailure as failure:
            if failure.kind == "access_denied":
                self.tokens.discard(Family.SP, scope)
            raise
        return any(item.marketplace.id == MARKETPLACE_ID and item.marketplace.countryCode == "IN"
                   and item.participation.isParticipating for item in result.payload)


T = TypeVar("T")


def pages(fetch: Callable[[str | None], Page[T]], *, max_pages: int = 50) -> Iterator[Page[T]]:
    cursor, seen = None, set()
    for _ in range(max_pages):
        page = fetch(cursor)
        if page.cursor and (page.cursor in seen or len(page.cursor) > 4096):
            raise IntegrationFailure("invalid_pagination_cursor")
        yield page
        if not page.cursor:
            return
        seen.add(page.cursor)
        cursor = page.cursor
    raise IntegrationFailure("pagination_limit")
