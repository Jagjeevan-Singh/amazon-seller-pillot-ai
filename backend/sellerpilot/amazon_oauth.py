"""Local-only Amazon LWA helpers. Secrets are prompted on the workstation."""
import argparse
import base64
import hashlib
from getpass import getpass
from pathlib import Path
from urllib.parse import urlencode

import sqlalchemy as sa
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from sellerpilot.amazon_transport import ADS_LWA, SP_LWA, JsonTransport
from sellerpilot.config import Mode, Settings
from sellerpilot.db import open_engine
from sellerpilot.import_repository import locked_account
from sellerpilot.schema import security_vault
from sellerpilot.secret_vault import Vault, VaultUnavailable
from sellerpilot.security_admin import credential
from sellerpilot.security_identity import credential_scope

ADS_AUTH = "https://eu.account.amazon.com/ap/oa"


class OAuthReply(BaseModel):
    access_token: str = Field(min_length=1, max_length=2048)
    refresh_token: str = Field(min_length=1, max_length=2048)
    token_type: str
    expires_in: int = Field(gt=0, le=86400)


def authorization_url(client_id: str, redirect_uri: str, *, scope="advertising::campaign_management",
                      state: str | None = None, code_challenge: str | None = None):
    if not client_id or not redirect_uri.startswith("https://"):
        raise ValueError("Use the approved client identifier and an HTTPS allowed return URL.")
    values = {
        "client_id": client_id, "scope": scope, "response_type": "code", "redirect_uri": redirect_uri,
    }
    if state:
        values["state"] = state
    if code_challenge:
        values.update(code_challenge=code_challenge, code_challenge_method="S256")
    return ADS_AUTH + "?" + urlencode(values)


def pkce_challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def exchange_code(family: str, client_id: str, redirect_uri: str, code: str, *, code_verifier: str | None = None):
    if family not in {"ads", "sp"}:
        raise ValueError("Choose ads or sp.")
    if not code or any(char.isspace() for char in code):
        raise ValueError("The authorization code is required and must be copied exactly.")
    cfg = Settings(mode=Mode.PRODUCTION)
    engine = open_engine(cfg.database_url)
    vault = Vault(cfg.security_vault_key_file)
    credential_name = family + "_client_secret"
    refresh_name = family + "_refresh_token"
    with Session(engine) as session:
        account = locked_account(session, Mode.PRODUCTION)
        row = session.execute(sa.select(security_vault.c.envelope).where(
            security_vault.c.account_id == account, security_vault.c.name == credential_name)).scalar_one_or_none()
    if row is None:
        raise VaultUnavailable(f"Store {credential_name} with the local security administrator first.")
    secret = vault.open(row, credential_scope(account, credential_name)).decode()
    transport = JsonTransport()
    try:
        form = {
            "grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri,
            "client_id": client_id, "client_secret": secret,
        }
        if code_verifier:
            form["code_verifier"] = code_verifier
        payload = transport.request("POST", ADS_LWA if family == "ads" else SP_LWA, form=form)
        reply = OAuthReply.model_validate(payload)
        if reply.token_type.casefold() != "bearer":
            raise ValueError("Amazon returned an unsupported token type.")
        credential(engine, cfg, vault, refresh_name, reply.refresh_token)
        return {"family": family, "expires_in": reply.expires_in, "stored": True}
    except ValidationError as exc:
        raise ValueError("Amazon returned an invalid token response.") from exc
    finally:
        transport.close()
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    url = commands.add_parser("auth-url")
    url.add_argument("family", choices=("ads",))
    url.add_argument("client_id")
    url.add_argument("redirect_uri")
    exchange = commands.add_parser("exchange-code")
    exchange.add_argument("family", choices=("ads", "sp"))
    exchange.add_argument("client_id")
    exchange.add_argument("redirect_uri")
    args = parser.parse_args()
    if args.command == "auth-url":
        print(authorization_url(args.client_id, args.redirect_uri))
        return
    code = getpass("Amazon authorization code (local console only): ")
    print(exchange_code(args.family, args.client_id, args.redirect_uri, code))


if __name__ == "__main__":
    main()
