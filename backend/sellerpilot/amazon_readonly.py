"""Production read-only adapters with explicit Amazon wire contracts."""
from datetime import datetime, timedelta, timezone
from typing import Callable

from pydantic import TypeAdapter

from sellerpilot.amazon_transport import (
    ADS_PROFILES, ADS_SP_CAMPAIGNS, IntegrationFailure, JsonTransport, MARKETPLACE_ID,
    SP_PARTICIPATION, SpMarketplaceProbe, RefreshLifecycle, VaultCredentialReader,
)
from sellerpilot.config import Mode, Settings
from sellerpilot.integrations_contracts import (
    AdProduct, AdsResource, Family, Page, PageQuery, Scope, SellingResource, Token, VerifiedAccess,
)
from sellerpilot.secret_vault import Vault


def _now():
    return datetime.now(timezone.utc)


class AmazonAdsReadOnlyProvider:
    """Verifies the India profile and Sponsored Products campaign list only."""

    def __init__(self, settings: Settings, transport: JsonTransport, tokens: RefreshLifecycle):
        self.settings, self.transport, self.tokens = settings, transport, tokens

    def _headers(self, token: Token, profile: str | None = None):
        headers = {
            "Authorization": "Bearer " + token.value,
            "Amazon-Advertising-API-ClientId": self.settings.ads_client_id,
            "User-Agent": "SellerPilotAI/0.1 (Language=Python)",
            "Accept": "application/json",
        }
        if profile:
            headers["Amazon-Advertising-API-Scope"] = profile
        return headers

    def discover(self, scope: Scope) -> VerifiedAccess:
        if scope.mode is not Mode.PRODUCTION or scope.marketplace_id != MARKETPLACE_ID or not scope.principal_id:
            raise IntegrationFailure("authorization_required")
        if not self.settings.ads_client_id:
            raise IntegrationFailure("client_id_unconfigured")
        token = self.tokens.access_token(Family.ADS, scope, self.settings.ads_client_id)
        try:
            payload = self.transport.request("GET", ADS_PROFILES, headers=self._headers(token))
        except IntegrationFailure as failure:
            if failure.kind == "access_denied":
                self.tokens.discard(Family.ADS, scope)
            raise
        profiles = TypeAdapter(list[dict]).validate_python(payload)
        match = next((profile for profile in profiles
                      if str(profile.get("profileId", "")) == scope.principal_id
                      and str(profile.get("countryCode", "")).upper() == "IN"), None)
        if match is None:
            raise IntegrationFailure("profile_mismatch")
        grants = {AdsResource.PROFILES.value}
        try:
            campaign_payload = self.transport.request(
                "POST", ADS_SP_CAMPAIGNS,
                headers=self._headers(token, scope.principal_id), json_body={"maxResults": 1},
            )
            if isinstance(campaign_payload, dict) and isinstance(campaign_payload.get("campaigns"), list):
                grants.add(AdsResource.CAMPAIGNS.value)
        except IntegrationFailure as failure:
            if failure.kind in {"access_denied", "provider_rejected"}:
                pass
            else:
                raise
        verified = _now()
        return VerifiedAccess(Family.ADS, scope, verified, verified + timedelta(hours=1), frozenset(grants))

    def profiles(self, scope: Scope) -> list[dict]:
        """Retrieve advertiser profiles granted to the LwA account."""
        if scope.mode is not Mode.PRODUCTION or scope.marketplace_id != MARKETPLACE_ID:
            raise IntegrationFailure("authorization_required")
        if not self.settings.ads_client_id:
            raise IntegrationFailure("client_id_unconfigured")
        token = self.tokens.access_token(Family.ADS, scope, self.settings.ads_client_id)
        payload = self.transport.request("GET", ADS_PROFILES, headers=self._headers(token))
        return TypeAdapter(list[dict]).validate_python(payload)

    def read(self, access: VerifiedAccess, resource: AdsResource, product: AdProduct | None,
             page: PageQuery) -> Page[dict]:
        if access.family is not Family.ADS or resource.value not in access.granted:
            raise IntegrationFailure("permission_limited")
        token = self.tokens.access_token(Family.ADS, access.scope, self.settings.ads_client_id)
        headers = self._headers(token, access.scope.principal_id)
        if resource is AdsResource.PROFILES:
            payload = self.transport.request("GET", ADS_PROFILES, headers=headers)
            return Page(tuple(TypeAdapter(list[dict]).validate_python(payload)))
        if resource is AdsResource.CAMPAIGNS and product in {None, AdProduct.SP}:
            body = {"maxResults": 100}
            if page.cursor:
                body["nextToken"] = page.cursor
            payload = self.transport.request("POST", ADS_SP_CAMPAIGNS, headers=headers, json_body=body)
            if not isinstance(payload, dict) or not isinstance(payload.get("campaigns"), list):
                raise IntegrationFailure("invalid_campaign_response")
            return Page(tuple(TypeAdapter(list[dict]).validate_python(payload["campaigns"])), payload.get("nextToken"))
        raise IntegrationFailure("unverified_contract")

    def request_report(self, *args, **kwargs):
        raise IntegrationFailure("unverified_contract")

    def report_status(self, *args, **kwargs):
        raise IntegrationFailure("unverified_contract")

    def download_report(self, *args, **kwargs):
        raise IntegrationFailure("unverified_contract")

    def change(self, *args, **kwargs):
        raise IntegrationFailure("production_writes_locked")


class AmazonSpReadOnlyProvider:
    """SP-API production discovery is limited to the verified participation probe."""

    def __init__(self, settings: Settings, transport: JsonTransport, tokens: RefreshLifecycle):
        self.settings, self.transport, self.tokens = settings, transport, tokens

    def discover(self, scope: Scope) -> VerifiedAccess:
        if not self.settings.sp_client_id:
            raise IntegrationFailure("client_id_unconfigured")
        probe = SpMarketplaceProbe(self.transport, self.tokens)
        if not probe.check(scope, self.settings.sp_client_id):
            raise IntegrationFailure("marketplace_not_participating")
        verified = _now()
        return VerifiedAccess(Family.SP, scope, verified, verified + timedelta(hours=1),
                              frozenset({"marketplace_participation"}))

    def read(self, access: VerifiedAccess, resource: SellingResource, page: PageQuery) -> Page[dict]:
        raise IntegrationFailure("unverified_contract")

    def request_report(self, *args, **kwargs):
        raise IntegrationFailure("unverified_contract")

    def report_status(self, *args, **kwargs):
        raise IntegrationFailure("unverified_contract")

    def download_report(self, *args, **kwargs):
        raise IntegrationFailure("unverified_contract")

    def change(self, *args, **kwargs):
        raise IntegrationFailure("production_writes_locked")


def production_adapters(engine, settings: Settings):
    vault = Vault(settings.security_vault_key_file)
    transport = JsonTransport()
    credentials = VaultCredentialReader(engine, vault)
    tokens = RefreshLifecycle(transport, credentials, lambda family, scope: settings.enable_production_adapters)
    return AmazonAdsReadOnlyProvider(settings, transport, tokens), AmazonSpReadOnlyProvider(settings, transport, tokens)
