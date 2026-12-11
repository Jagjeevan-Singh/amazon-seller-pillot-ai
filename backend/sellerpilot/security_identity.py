"""Password policy, replay-resistant RFC 6238 TOTP and server-side sessions."""
from dataclasses import dataclass
from contextvars import ContextVar
from functools import lru_cache
from hashlib import sha256
import hmac
import re
from secrets import token_urlsafe

from argon2 import PasswordHasher, Type
from argon2.exceptions import VerificationError
import sqlalchemy as sa
from sqlalchemy.orm import Session

from sellerpilot import schema as db
from sellerpilot.import_repository import find_account

HASHER = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2, type=Type.ID)
USERS = db.security_users
SESSIONS = db.security_sessions
IDLE = 30 * 60
ABSOLUTE = 8 * 60 * 60
ROTATION_TTL = 10 * 60
LOCKOUT = 15 * 60
MAX_FAILURES = 5
SAFE = {"GET", "HEAD", "OPTIONS"}
AUTH_ROOT = "/api/v1/auth/"
AUDIT_ACTOR = ContextVar("sellerpilot_audit_actor", default="local-operator")


def password_policy(password, settings, username=""):
    if len(password) < settings.security_password_min or len(password) > 128 or not password.strip():
        return f"Use {settings.security_password_min} to 128 characters."
    if any(len(part) >= 3 and part in password.casefold() for part in re.split(r"[_.-]", username.casefold())):
        return "Choose a password without your username."
    if not any(not char.isspace() and not char.isalnum() for char in password):
        return "Include a special character."
    if settings.security_require_mixed_case and not (any(char.islower() for char in password) and any(char.isupper() for char in password)):
        return "Include uppercase and lowercase letters."
    if settings.security_require_digit and not any(char.isdigit() for char in password):
        return "Include a digit."
    return None


@lru_cache(maxsize=1)
def _dummy_hash():
    return HASHER.hash(token_urlsafe(36))


def password_ok(encoded, value):
    try:
        return HASHER.verify(encoded or _dummy_hash(), value)
    except VerificationError:
        return False


def password_history(user, candidate):
    if not user:
        return []
    recent = [user["password_hash"], *user["password_history"]][:10]
    if any(password_ok(previous, candidate) for previous in recent):
        raise ValueError("Choose a password you have not used in the last ten changes.")
    return recent


def code_for(secret, step):
    mac = hmac.digest(secret, step.to_bytes(8, "big"), "sha1")
    offset = mac[-1] & 15
    binary = int.from_bytes(mac[offset:offset + 4], "big") & 0x7fffffff
    return str(binary % 1000000).zfill(6)


def verify_code(secret, code, stamp, used):
    current = stamp // 30
    matches = [step for step in range(max(0, current - 1), current + 2)
               if hmac.compare_digest(code_for(secret, step), code) and step > used]
    return max(matches, default=None)


def digest(token):
    return sha256(token.encode("ascii")).hexdigest()


def credential_scope(account, name):
    return f"{account}/credential/{name}"


def factor_scope(account, username):
    return f"{account}/totp/{username}"


def security_event(session, account, name, user=None, *, detail=None):
    from datetime import datetime, timezone

    if account is not None:
        session.execute(db.audit_history.insert().values(account_id=account, event="security_" + name,
            actor="operator:" + str(user) if user is not None else "local-security",
            created_at=datetime.now(timezone.utc), detail=detail or {}))


def delete_sessions(session, account, user):
    session.execute(SESSIONS.delete().where(SESSIONS.c.account_id == account, SESSIONS.c.user_id == user))


def issue(session, account, user, stamp, limited):
    token = token_urlsafe(32)
    session.execute(SESSIONS.delete().where(SESSIONS.c.account_id == account, sa.or_(
        SESSIONS.c.created <= stamp - ABSOLUTE, SESSIONS.c.seen <= stamp - IDLE)))
    session.execute(SESSIONS.insert().values(account_id=account, user_id=user, token_digest=digest(token),
                                            created=stamp, seen=stamp, rotation_only=limited))
    return token


@dataclass(frozen=True)
class Identity:
    account: int
    user: int
    username: str
    role: str
    rotation: bool
    session_id: int


def identify(engine, mode, raw, stamp, *, max_days, touch=False):
    if not raw or not re.fullmatch(r"[A-Za-z0-9_-]{43}", raw):
        return None
    u, s = USERS.c, SESSIONS.c
    with Session(engine) as session, session.begin():
        account = find_account(session, mode)
        if account is None:
            return None
        row = session.execute(sa.select(u.id, u.username, u.role, u.changed, s.rotation_only, s.seen,
            s.id.label("session_id")).select_from(SESSIONS.join(USERS, sa.and_(
                s.account_id == u.account_id, s.user_id == u.id))).where(
            s.account_id == account, u.active.is_(True), u.approved.is_(True), s.token_digest == digest(raw),
            s.created > stamp - ABSOLUTE, s.seen > stamp - IDLE,
            sa.or_(s.rotation_only.is_(False), s.created > stamp - ROTATION_TTL))).one_or_none()
        if not row:
            return None
        if touch and stamp - row.seen >= 60:
            session.execute(SESSIONS.update().where(s.account_id == account, s.id == row.session_id,
                                                      s.seen == row.seen).values(seen=stamp))
        rotation = row.rotation_only or stamp >= row.changed + max_days * 86400
        return Identity(account, row.id, row.username, row.role, rotation, row.session_id)


def allows(identity, method, path):
    if identity.rotation:
        return path in {AUTH_ROOT + "password", AUTH_ROOT + "logout"}
    if identity.role == "owner":
        return True
    if path.endswith("/original") or path.startswith("/api/v1/security/"):
        return False
    if identity.role == "viewer":
        return method in {"GET", "HEAD"} or path in {AUTH_ROOT + "password", AUTH_ROOT + "logout", AUTH_ROOT + "activity"}
    return True
