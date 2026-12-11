"""Same-origin authentication and fail-closed authorization for the local API."""
from collections import deque
from datetime import datetime, timedelta, timezone
import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from secrets import token_urlsafe, token_hex
from threading import Lock
from time import time
from urllib.parse import urlsplit

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
import sqlalchemy as sa
from sqlalchemy.orm import Session

from sellerpilot import schema as db
from sellerpilot.import_repository import find_account, locked_account
from sellerpilot.secret_vault import Vault
from sellerpilot.security_identity import (
    ABSOLUTE, AUTH_ROOT, HASHER, LOCKOUT, MAX_FAILURES, ROTATION_TTL, SAFE, SESSIONS, USERS, allows,
    delete_sessions, digest, factor_scope, identify, issue, password_history, password_ok, password_policy, security_event, verify_code,
)


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=128)
    # Accepted for backwards-compatible clients but intentionally ignored.
    otp: str | None = None

    @field_validator("username")
    @classmethod
    def valid_identifier(cls, value: str) -> str:
        if not re.fullmatch(r"[a-zA-Z0-9_.-]+", value) and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
            raise ValueError("Enter a valid username or email.")
        return value


class Rotation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=1, max_length=128)
    otp: str | None = None


class Enrollment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    password: str = Field(min_length=1, max_length=128)


class Registration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    full_name: str = Field(min_length=1, max_length=160)
    username: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=128)
    accept_terms: bool = False
    policy_version: str = Field(default="2026-12-11", max_length=24)


class RecoveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    identifier: str = Field(min_length=1, max_length=320)


class ResetPassword(BaseModel):
    model_config = ConfigDict(extra="forbid")
    identifier: str = Field(min_length=1, max_length=320)
    token: str | None = Field(default=None, min_length=20, max_length=256)
    recovery_code: str | None = Field(default=None, min_length=8, max_length=64)
    new_password: str = Field(min_length=1, max_length=128)


class AdminUserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approved: bool | None = None
    active: bool | None = None
    role: str | None = Field(default=None, pattern=r"^(operator|viewer)$")
    full_name: str | None = Field(default=None, max_length=160)


def clean_email(value: str) -> str:
    value = value.strip().casefold()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
        raise ValueError("Enter a valid email address.")
    return value


def utcnow():
    return datetime.now(timezone.utc)


def error(status, detail, **headers):
    return JSONResponse({"detail": detail}, status, headers=headers)


class Security:
    def __init__(self, engine, cfg, *, vault=None, clock=time):
        self.engine, self.cfg, self.clock = engine, cfg, clock
        self.vault = vault or Vault(cfg.security_vault_key_file)
        self.secure = cfg.security_web_origin.startswith("https://")
        self.cookie = "__Host-sellerpilot" if self.secure else "sellerpilot_session"
        origin = urlsplit(cfg.security_web_origin)
        self.origins = {cfg.security_web_origin}
        self.hosts = {"localhost", "127.0.0.1", "::1", origin.hostname}
        if not self.secure:
            port = f":{origin.port}" if origin.port else ""
            self.origins.update("http://" + host + port for host in ("localhost", "127.0.0.1", "[::1]"))
        self.attempts, self.lock = deque(), Lock()

    def now(self):
        return int(self.clock())

    def principal(self, request, *, touch=False):
        return identify(self.engine, self.cfg.mode, request.cookies.get(self.cookie), self.now(),
                        max_days=self.cfg.security_password_max_days, touch=touch)

    def guard(self, request):
        if request.url.hostname not in self.hosts:
            return error(403, "This host is unavailable.")
        path = request.url.path
        if not path.startswith("/api/v1/"):
            return None
        if request.headers.get("sec-fetch-site") == "cross-site":
            return error(403, "Cross-site requests are unavailable.")
        if request.method not in SAFE and request.headers.get("origin") not in self.origins:
            return error(403, "Use the signed-in SellerPilot workspace.")
        if path in {AUTH_ROOT + "status", AUTH_ROOT + "login", AUTH_ROOT + "enroll",
                    AUTH_ROOT + "register", AUTH_ROOT + "recovery/request", AUTH_ROOT + "recovery/reset"}:
            return None
        actor = self.principal(request, touch=path == AUTH_ROOT + "activity"
                               and request.headers.get("x-sellerpilot-auth") == "1")
        if not actor:
            return error(401, "Sign in to SellerPilot.")
        if not allows(actor, request.method, path):
            return error(403, "Password rotation required." if actor.rotation else "Your role cannot perform this operation.")
        request.state.identity = actor
        return None

    def throttled(self):
        stamp = self.now()
        with self.lock:
            while self.attempts and self.attempts[0] <= stamp - 60:
                self.attempts.popleft()
            if len(self.attempts) >= 12:
                return True
            self.attempts.append(stamp)
        return False

    def set_cookie(self, response, token, rotation=False):
        response.set_cookie(self.cookie, token, max_age=ROTATION_TTL if rotation else ABSOLUTE,
                            path="/", httponly=True, secure=self.secure, samesite="strict")
        return response

    def controls(self, request: Request):
        from sellerpilot.schema import audit_history, security_vault

        actor = request.state.identity
        c, v = audit_history.c, security_vault.c
        with Session(self.engine) as session:
            events = session.execute(sa.select(c.event, c.actor, c.created_at).where(
                c.account_id == actor.account, c.event.startswith("security_")).order_by(c.id.desc()).limit(25)).mappings()
            credentials = session.execute(sa.select(v.name, v.rotated).where(v.account_id == actor.account)).mappings()
            return {"password_minimum": self.cfg.security_password_min, "maximum_password_age_days": self.cfg.security_password_max_days,
                    "authentication": "Argon2id password and server-side sessions (MFA disabled by owner configuration)", "secure_cookie": self.secure,
                    "vault_protection": "Windows DPAPI" if os.name == "nt" else "AES-256-GCM with a separate key",
                    "retention_days": self.cfg.security_report_retention_days, "events": list(events),
                    "credentials": list(credentials)}


def create_security_router(security):
    router = APIRouter(prefix="/api/v1/auth", tags=["Local authentication"])
    engine, cfg = security.engine, security.cfg
    u = USERS.c

    def reject_attempt(session, account, user, stamp):
        if user and user["active"] and user["locked_until"] <= stamp:
            failures = (0 if user["locked_until"] else user["failures"]) + 1
            session.execute(USERS.update().where(u.account_id == account, u.id == user["id"]).values(
                failures=failures, locked_until=stamp + LOCKOUT if failures >= MAX_FAILURES else 0))
            security_event(session, account, "login_locked" if failures >= MAX_FAILURES else "factor_failed", user["id"])
        return error(401, "Sign-in details could not be verified. Check your credentials or wait before retrying.")

    def authenticate(session, account, user, password, stamp):
        matches = password_ok(user["password_hash"] if user else None, password)
        if not (user and matches and user["active"] and user.get("approved", True) and user["locked_until"] <= stamp):
            return None
        return True

    @router.get("/status")
    def status(request: Request):
        actor = security.principal(request)
        with Session(engine) as session:
            account = find_account(session, cfg.mode)
            enrolled = session.scalar(sa.select(u.id).where(u.account_id == account, u.active.is_(True)).limit(1)) is not None
        return {"enrolled": enrolled, "authenticated": actor is not None, "mode": cfg.mode,
                "username": actor.username if actor else None, "role": actor.role if actor else None,
                "password_rotation_required": actor.rotation if actor else False, "minimum_password": cfg.security_password_min,
                "registration_enabled": True, "approval_required": enrolled,
                "recovery": {"smtp_configured": bool(cfg.report_email_host and cfg.report_email_from), "local_recovery": True}}

    @router.post("/login")
    def login(data: Login, request: Request):
        if request.headers.get("x-sellerpilot-auth") != "1":
            return error(403, "Use the local sign-in form.")
        if security.throttled():
            return error(429, "Wait before making another authentication attempt.", **{"Retry-After": "60"})
        stamp = security.now()
        with Session(engine) as session, session.begin():
            account = locked_account(session, cfg.mode)
            identifier = data.username.strip().casefold()
            user = session.execute(sa.select(USERS).where(u.account_id == account,
                                     sa.or_(u.username == identifier, u.email == identifier))).mappings().one_or_none()
            authenticated = authenticate(session, account, user, data.password, stamp)
            if not authenticated:
                return reject_attempt(session, account, user, stamp)
            limited = stamp >= user["changed"] + cfg.security_password_max_days * 86400
            session.execute(USERS.update().where(u.account_id == account, u.id == user["id"]).values(
                failures=0, locked_until=0, last_login=utcnow()))
            security_event(session, account, "login", user["id"])
            token = issue(session, account, user["id"], stamp, limited)
        return security.set_cookie(JSONResponse({"password_rotation_required": limited}), token, limited)

    @router.post("/enroll")
    def enroll(data: Enrollment, request: Request):
        if request.headers.get("x-sellerpilot-auth") != "1":
            return error(403, "Use the local sign-in form.")
        violation = password_policy(data.password, cfg, data.username.lower())
        if violation:
            return error(422, violation)
        stamp = security.now()
        with Session(engine) as session, session.begin():
            account = locked_account(session, cfg.mode)
            active = session.scalar(sa.select(u.id).where(u.account_id == account, u.active.is_(True)).limit(1))
            if active is not None:
                return error(409, "An owner account already exists. Sign in instead.")
            user_id = session.execute(USERS.insert().values(
                account_id=account, username=data.username.lower(), role="owner",
                password_hash=HASHER.hash(data.password), password_history=[],
                totp_envelope=security.vault.seal(b"", factor_scope(account, data.username.lower())),
                changed=stamp, totp_step=0, failures=0, locked_until=0, active=True,
            ).returning(u.id)).scalar_one()
            security_event(session, account, "operator_enrolled", user_id)
            token = issue(session, account, user_id, stamp, False)
        return security.set_cookie(JSONResponse({"status": "enrolled", "username": data.username.lower()}), token)

    @router.post("/register")
    def register(data: Registration, request: Request):
        if request.headers.get("x-sellerpilot-auth") != "1":
            return error(403, "Use the local sign-up form.")
        if not data.accept_terms:
            return error(422, "Accept the Terms of Service and Privacy Policy to continue.")
        try:
            email = clean_email(data.email)
        except ValueError as exc:
            return error(422, str(exc))
        username = data.username.lower()
        violation = password_policy(data.password, cfg, username)
        if violation:
            return error(422, violation)
        stamp = security.now()
        now = utcnow()
        with Session(engine) as session, session.begin():
            account = locked_account(session, cfg.mode)
            duplicate = session.scalar(sa.select(u.id).where(u.account_id == account,
                sa.or_(u.username == username, u.email == email)).limit(1))
            if duplicate is not None:
                return error(409, "That username or email is already registered.")
            has_owner = session.scalar(sa.select(u.id).where(u.account_id == account,
                u.role == "owner", u.active.is_(True), u.approved.is_(True)).limit(1)) is not None
            role, approved, active = ("viewer", False, True) if has_owner else ("owner", True, True)
            user_id = session.execute(USERS.insert().values(
                account_id=account, username=username, email=email, full_name=data.full_name.strip(), role=role,
                password_hash=HASHER.hash(data.password), password_history=[], totp_envelope=security.vault.seal(b"", factor_scope(account, username)),
                changed=stamp, totp_step=0, failures=0, locked_until=0, active=active, approved=approved, created_at=now,
            ).returning(u.id)).scalar_one()
            security_event(session, account, "registration_created", user_id, detail={"approved": approved, "policy_version": data.policy_version})
            if not approved:
                return {"status": "pending_approval", "message": "Account created. An owner must approve access before sign-in."}
            token = issue(session, account, user_id, stamp, False)
        return security.set_cookie(JSONResponse({"status": "enrolled", "username": username}), token)

    @router.post("/recovery/request")
    def recovery_request(data: RecoveryRequest, request: Request):
        if request.headers.get("x-sellerpilot-auth") != "1":
            return error(403, "Use the local recovery form.")
        generic = {"status": "accepted", "message": "If the account is eligible, recovery instructions are available through the configured recovery channel."}
        identifier = data.identifier.strip().casefold()
        now = utcnow()
        with Session(engine) as session, session.begin():
            account = locked_account(session, cfg.mode)
            user = session.execute(sa.select(USERS).where(u.account_id == account,
                sa.or_(u.username == identifier, u.email == identifier), u.active.is_(True))).mappings().one_or_none()
            if not user:
                return generic
            recent = session.scalar(sa.select(sa.func.count()).select_from(db.security_password_resets).where(
                db.security_password_resets.c.account_id == account, db.security_password_resets.c.user_id == user["id"],
                db.security_password_resets.c.created_at >= now - timedelta(minutes=5)))
            if recent:
                return generic
            raw = token_urlsafe(32)
            session.execute(db.security_password_resets.insert().values(account_id=account, user_id=user["id"],
                token_digest=digest(raw), created_at=now, expires_at=now + timedelta(minutes=15), method="smtp" if cfg.report_email_host else "local"))
            security_event(session, account, "recovery_requested", user["id"])
            if cfg.report_email_host and cfg.report_email_from and user.get("email"):
                try:
                    msg = EmailMessage()
                    msg["Subject"] = "SellerPilot AI password reset"
                    msg["From"] = cfg.report_email_from
                    msg["To"] = user["email"]
                    msg.set_content(f"Reset your password within 15 minutes: {cfg.security_web_origin}/reset-password?identifier={user['username']}&token={raw}")
                    if cfg.report_email_port == 465:
                        with smtplib.SMTP_SSL(cfg.report_email_host, cfg.report_email_port, context=ssl.create_default_context(), timeout=10) as smtp:
                            if cfg.report_email_user:
                                smtp.login(cfg.report_email_user, cfg.report_email_password.get_secret_value())
                            smtp.send_message(msg)
                    else:
                        with smtplib.SMTP(cfg.report_email_host, cfg.report_email_port, timeout=10) as smtp:
                            smtp.starttls(context=ssl.create_default_context())
                            if cfg.report_email_user:
                                smtp.login(cfg.report_email_user, cfg.report_email_password.get_secret_value())
                            smtp.send_message(msg)
                except Exception:
                    security_event(session, account, "recovery_delivery_failed", user["id"])
        return generic

    @router.post("/recovery/reset")
    def recovery_reset(data: ResetPassword, request: Request):
        if request.headers.get("x-sellerpilot-auth") != "1":
            return error(403, "Use the local recovery form.")
        violation = password_policy(data.new_password, cfg, data.identifier)
        if violation:
            return error(422, violation)
        identifier = data.identifier.strip().casefold()
        now = utcnow()
        with Session(engine) as session, session.begin():
            account = locked_account(session, cfg.mode)
            user = session.execute(sa.select(USERS).where(u.account_id == account,
                sa.or_(u.username == identifier, u.email == identifier))).mappings().one_or_none()
            if not user:
                return error(400, "The recovery request is invalid or expired.")
            valid = False
            reset_id = None
            if data.token:
                reset = session.execute(sa.select(db.security_password_resets).where(
                    db.security_password_resets.c.account_id == account, db.security_password_resets.c.user_id == user["id"],
                    db.security_password_resets.c.token_digest == digest(data.token), db.security_password_resets.c.used_at.is_(None),
                    db.security_password_resets.c.expires_at > now)).mappings().one_or_none()
                valid, reset_id = reset is not None, reset["id"] if reset else None
            elif data.recovery_code:
                code_digest = digest(data.recovery_code.replace("-", "").strip().upper())
                code = session.execute(sa.select(db.security_recovery_codes).where(
                    db.security_recovery_codes.c.account_id == account, db.security_recovery_codes.c.user_id == user["id"],
                    db.security_recovery_codes.c.code_digest == code_digest, db.security_recovery_codes.c.used_at.is_(None))).mappings().one_or_none()
                valid, reset_id = code is not None, code["id"] if code else None
            if not valid:
                return error(400, "The recovery request is invalid or expired.")
            history = password_history(user, data.new_password)
            session.execute(USERS.update().where(u.account_id == account, u.id == user["id"]).values(
                password_hash=HASHER.hash(data.new_password), password_history=history, changed=int(now.timestamp()), failures=0, locked_until=0, approved=True))
            delete_sessions(session, account, user["id"])
            if data.token:
                session.execute(db.security_password_resets.update().where(db.security_password_resets.c.account_id == account,
                    db.security_password_resets.c.id == reset_id).values(used_at=now))
            else:
                session.execute(db.security_recovery_codes.update().where(db.security_recovery_codes.c.account_id == account,
                    db.security_recovery_codes.c.id == reset_id).values(used_at=now))
            security_event(session, account, "password_recovered", user["id"])
        return {"status": "reset"}

    @router.post("/password")
    def rotate(data: Rotation, request: Request):
        if request.headers.get("x-sellerpilot-auth") != "1":
            return error(403, "Use the local password form.")
        if security.throttled():
            return error(429, "Wait before making another authentication attempt.", **{"Retry-After": "60"})
        actor, stamp = request.state.identity, security.now()
        violation = password_policy(data.new_password, cfg, actor.username)
        if violation:
            return error(422, violation)
        with Session(engine) as session, session.begin():
            account = locked_account(session, cfg.mode)
            live = session.scalar(sa.select(SESSIONS.c.id).where(SESSIONS.c.account_id == account,
                                  SESSIONS.c.id == actor.session_id, SESSIONS.c.user_id == actor.user))
            if live is None or account != actor.account:
                return error(401, "Sign in again.")
            user = session.execute(sa.select(USERS).where(u.account_id == account, u.id == actor.user)).mappings().one()
            authenticated = authenticate(session, account, user, data.password, stamp)
            if not authenticated:
                return reject_attempt(session, account, user, stamp)
            if stamp - user["changed"] < 86400:
                return error(422, "An elective password change is available one day after the previous change.")
            try:
                history = password_history(user, data.new_password)
            except ValueError as exc:
                return error(422, str(exc))
            session.execute(USERS.update().where(u.account_id == account, u.id == actor.user).values(
                password_hash=HASHER.hash(data.new_password), password_history=history,
                changed=stamp, failures=0, locked_until=0))
            delete_sessions(session, account, actor.user)
            security_event(session, account, "password_rotated", actor.user)
            token = issue(session, account, actor.user, stamp, False)
        return security.set_cookie(JSONResponse({"status": "rotated"}), token)

    @router.post("/logout")
    def logout(request: Request):
        if request.headers.get("x-sellerpilot-auth") != "1":
            return error(403, "Use the local sign-out control.")
        actor = request.state.identity
        with Session(engine) as session, session.begin():
            session.execute(SESSIONS.delete().where(SESSIONS.c.account_id == actor.account, SESSIONS.c.id == actor.session_id))
            security_event(session, actor.account, "logout", actor.user)
        response = JSONResponse({"status": "signed_out"})
        response.delete_cookie(security.cookie, path="/", secure=security.secure, httponly=True, samesite="strict")
        return response

    def owner_only(request):
        actor = request.state.identity
        if actor.role != "owner":
            return error(403, "Owner approval is required.")
        return None

    @router.get("/admin/users")
    def admin_users(request: Request):
        denied = owner_only(request)
        if denied:
            return denied
        actor = request.state.identity
        with Session(engine) as session:
            rows = session.execute(sa.select(u.id, u.username, u.email, u.full_name, u.role, u.active, u.approved,
                u.created_at, u.last_login).where(u.account_id == actor.account).order_by(u.id)).mappings().all()
        return {"users": [dict(row) for row in rows]}

    @router.patch("/admin/users/{user_id}")
    def admin_update_user(user_id: int, data: AdminUserUpdate, request: Request):
        denied = owner_only(request)
        if denied:
            return denied
        actor = request.state.identity
        with Session(engine) as session, session.begin():
            target = session.execute(sa.select(USERS).where(u.account_id == actor.account, u.id == user_id)).mappings().one_or_none()
            if not target:
                return error(404, "Account not found.")
            if target["role"] == "owner" and ((data.active is False) or (data.role and data.role != "owner")):
                owners = session.scalar(sa.select(sa.func.count()).select_from(USERS).where(u.account_id == actor.account,
                    u.role == "owner", u.active.is_(True), u.approved.is_(True)))
                if owners <= 1:
                    return error(422, "The last active Owner account cannot be removed or downgraded.")
            values = {key: value for key, value in {"active": data.active, "approved": data.approved,
                "role": data.role, "full_name": data.full_name.strip() if data.full_name else None}.items() if value is not None}
            if values:
                session.execute(USERS.update().where(u.account_id == actor.account, u.id == user_id).values(**values))
            if data.active is False or data.approved is False:
                delete_sessions(session, actor.account, user_id)
            security_event(session, actor.account, "account_updated", actor.user, detail={"user_id": user_id, "fields": list(values)})
        return {"status": "updated"}

    @router.delete("/admin/users/{user_id}")
    def admin_delete_user(user_id: int, request: Request):
        denied = owner_only(request)
        if denied:
            return denied
        actor = request.state.identity
        if user_id == actor.user:
            return error(422, "Sign out or use another Owner before deleting this account.")
        with Session(engine) as session, session.begin():
            target = session.execute(sa.select(USERS).where(u.account_id == actor.account, u.id == user_id)).mappings().one_or_none()
            if not target:
                return error(404, "Account not found.")
            if target["role"] == "owner":
                owners = session.scalar(sa.select(sa.func.count()).select_from(USERS).where(u.account_id == actor.account,
                    u.role == "owner", u.active.is_(True), u.approved.is_(True)))
                if owners <= 1:
                    return error(422, "The last active Owner account cannot be deleted.")
            delete_sessions(session, actor.account, user_id)
            session.execute(db.security_password_resets.delete().where(db.security_password_resets.c.account_id == actor.account,
                db.security_password_resets.c.user_id == user_id))
            session.execute(db.security_recovery_codes.delete().where(db.security_recovery_codes.c.account_id == actor.account,
                db.security_recovery_codes.c.user_id == user_id))
            session.execute(USERS.delete().where(u.account_id == actor.account, u.id == user_id))
            security_event(session, actor.account, "account_deleted", actor.user, detail={"user_id": user_id})
        return {"status": "deleted"}

    @router.post("/admin/users/{user_id}/recovery-code")
    def admin_recovery_code(user_id: int, request: Request):
        denied = owner_only(request)
        if denied:
            return denied
        actor = request.state.identity
        raw = token_hex(5).upper()
        display = raw[:5] + "-" + raw[5:]
        now = utcnow()
        with Session(engine) as session, session.begin():
            target = session.scalar(sa.select(u.id).where(u.account_id == actor.account, u.id == user_id, u.active.is_(True)))
            if target is None:
                return error(404, "Active account not found.")
            session.execute(db.security_recovery_codes.update().where(db.security_recovery_codes.c.account_id == actor.account,
                db.security_recovery_codes.c.user_id == user_id, db.security_recovery_codes.c.used_at.is_(None)).values(used_at=now))
            session.execute(db.security_recovery_codes.insert().values(account_id=actor.account, user_id=user_id,
                code_digest=digest(raw), created_at=now))
            security_event(session, actor.account, "recovery_code_rotated", actor.user, detail={"user_id": user_id})
        return {"status": "generated", "recovery_code": display, "warning": "Shown once. Store it in a secure local password manager."}

    @router.post("/activity")
    def activity(request: Request):
        if request.headers.get("x-sellerpilot-auth") != "1":
            return error(403, "Use the local workspace.")
        return {"status": "active"}

    return router
