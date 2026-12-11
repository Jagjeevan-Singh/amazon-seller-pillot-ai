from datetime import datetime, timedelta, timezone
from io import BytesIO
import os
import sqlite3

from fastapi.testclient import TestClient
from openpyxl import Workbook
import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

from sellerpilot import main, schema as db
from sellerpilot.config import Mode, Settings
from sellerpilot.db import open_engine
from sellerpilot.import_repository import locked_account
from sellerpilot.report_parser import ImportOptions, InvalidFile, read_report
from sellerpilot.secret_vault import Vault, VaultUnavailable
from sellerpilot.security_admin import credential, enrollment
from sellerpilot.security_api import Security
from sellerpilot.security_identity import code_for, password_policy
from sellerpilot.security_maintenance import retention, sqlite_backup, sqlite_restore

ORIGIN = {"Origin": "http://127.0.0.1:3000", "X-SellerPilot-Auth": "1"}
ROOT = "/api/v1/auth"
PASSWORD = "Synthetic!Example12"
SECRET = b"demo-security-test!!"


@pytest.fixture
def secure(tmp_path, monkeypatch):
    settings = Settings(database_url=f"sqlite:///{(tmp_path / 'local.db').as_posix()}",
                        mode=Mode.DEMO, enable_report_jobs=False, requests_per_minute=1000, security_password_max_days=10)
    engine = open_engine(settings.database_url)
    db.metadata.create_all(engine)
    key = tmp_path / "vault-key"
    if os.name != "nt":
        key.write_bytes(os.urandom(32))
        key.chmod(0o600)
    vault = Vault(key)
    clock = [1785398100]
    monkeypatch.setattr(main, "Security", lambda engine, cfg: Security(engine, cfg, vault=vault, clock=lambda: clock[0]))

    def add(name, role, mode=Mode.DEMO, expired=False):
        enrollment(engine, settings.model_copy(update={"mode": mode}), vault, name, role, PASSWORD, SECRET, -1,
                   stamp=clock[0] - 11 * 86400 if expired else clock[0])

    def client(mode=Mode.DEMO, tls=False):
        cfg = settings.model_copy(update={"mode": mode, "security_web_origin":
                                          "https://127.0.0.1:3000" if tls else settings.security_web_origin})
        return TestClient(main.create_app(cfg), base_url="https://127.0.0.1" if tls else "http://127.0.0.1")

    yield engine, settings, vault, clock, add, client
    engine.dispose()


def login(client, clock, name="owner", password=PASSWORD, headers=ORIGIN):
    return client.post(ROOT + "/login", headers=headers, json={"username": name, "password": password})


def test_routes_are_private_and_session_has_cookie_and_mode_isolation(secure):
    engine, _, _, clock, add, client = secure
    add("owner", "owner")
    demo = client()
    assert demo.get("/api/v1/dashboard").status_code == 401

    assert demo.get("/api/v1/amc").status_code == 401
    assert demo.get("/docs").status_code == 404
    assert demo.get("/api/v1/dashboard", headers={"Host": "untrusted.invalid"}).status_code == 403
    assert login(demo, clock, headers={}).status_code == 403
    assert login(demo, clock, headers=ORIGIN | {"Origin": "http://other.invalid"}).status_code == 403
    first = login(demo, clock)
    assert first.status_code == 200, first.text
    cookie = first.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/" in cookie
    assert "secure" not in cookie
    raw = demo.cookies.get("sellerpilot_session")
    assert demo.get("/api/v1/dashboard").status_code == 200
    assert demo.get("/api/v1/dashboard", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert demo.post(ROOT + "/logout").status_code == 403
    with Session(engine) as session:
        encoded, envelope = session.execute(sa.select(db.security_users.c.password_hash, db.security_users.c.totp_envelope)).one()
        assert encoded.startswith("$argon2id$") and SECRET not in envelope
        assert session.scalar(sa.select(db.security_sessions.c.token_digest)) != raw
    manual = client(Mode.MANUAL)
    assert manual.get("/api/v1/dashboard", headers={"Cookie": f"sellerpilot_session={raw}"}).status_code == 401
    assert demo.post(ROOT + "/logout", headers=ORIGIN).status_code == 200
    assert demo.get("/api/v1/dashboard", headers={"Cookie": f"sellerpilot_session={raw}"}).status_code == 401
    assert login(demo, clock).status_code == 200
    clock[0] += 30
    assert login(demo, clock).status_code == 200
    clock[0] += 31 * 60
    assert demo.get("/api/v1/dashboard").status_code == 401


def test_first_owner_can_enroll_from_the_local_login_form(secure):
    _, _, _, _, _, client = secure
    browser = client()
    created = browser.post(ROOT + "/enroll", headers=ORIGIN,
                           json={"username": "web-owner", "password": "Vault!Secure12"})
    assert created.status_code == 200, created.text
    assert created.json()["status"] == "enrolled"
    assert browser.get("/api/v1/dashboard").status_code == 200
    assert browser.post(ROOT + "/enroll", headers=ORIGIN,
                        json={"username": "second", "password": "Another!Secure12"}).status_code == 409


def test_registration_approval_and_local_recovery_code(secure):
    engine, _, _, clock, add, client = secure
    add("owner", "owner")
    owner = client()
    assert login(owner, clock).status_code == 200
    applicant = client()
    created = applicant.post(ROOT + "/register", headers=ORIGIN, json={
        "full_name": "Bold Brew Operator", "username": "operator1", "email": "operator1@example.test",
        "password": "Operator!Secure12", "confirm_password": "Operator!Secure12"})
    assert created.status_code == 422  # backend rejects unknown confirmation fields
    created = applicant.post(ROOT + "/register", headers=ORIGIN, json={
        "full_name": "Bold Brew Operator", "username": "operator1", "email": "operator1@example.test",
        "password": "Operator!Secure12", "accept_terms": True})
    assert created.status_code == 200 and created.json()["status"] == "pending_approval"
    assert login(applicant, clock, "operator1", "Operator!Secure12").status_code == 401
    users = owner.get(ROOT + "/admin/users")
    target = next(item for item in users.json()["users"] if item["username"] == "operator1")
    assert owner.patch(ROOT + f"/admin/users/{target['id']}", headers=ORIGIN, json={"approved": True}).status_code == 200
    assert login(applicant, clock, "operator1", "Operator!Secure12").status_code == 200
    code = owner.post(ROOT + f"/admin/users/{target['id']}/recovery-code", headers=ORIGIN)
    assert code.status_code == 200 and "-" in code.json()["recovery_code"]
    assert applicant.post(ROOT + "/recovery/reset", headers=ORIGIN, json={
        "identifier": "operator1", "recovery_code": code.json()["recovery_code"], "new_password": "Reset!Secure12"}).status_code == 200
    assert applicant.get("/api/v1/dashboard").status_code == 401
    assert login(applicant, clock, "operator1", "Reset!Secure12").status_code == 200


def test_roles_rotation_and_tls_cookie(secure):
    _, _, _, clock, add, client = secure
    add("viewer", "viewer")
    add("owner", "owner", expired=True)
    viewer = client()
    assert login(viewer, clock, "viewer").status_code == 200
    assert viewer.get("/api/v1/overview").status_code == 200
    assert viewer.post("/api/v1/autopilot/control/stop", headers=ORIGIN).status_code == 403
    assert viewer.get("/api/v1/imports/5/original").status_code == 403
    assert viewer.get("/api/v1/security/status").status_code == 403
    owner = client(tls=True)
    origin = ORIGIN | {"Origin": "https://127.0.0.1:3000"}
    first = login(owner, clock, headers=origin)
    assert first.json()["password_rotation_required"]
    assert "__Host-sellerpilot=" in first.headers["set-cookie"] and "Secure" in first.headers["set-cookie"]
    assert owner.get("/api/v1/dashboard").status_code == 403
    clock[0] += 30
    otp = code_for(SECRET, clock[0] // 30)
    weak = owner.post(ROOT + "/password", headers=origin, json={"password": PASSWORD, "new_password": "weak", "otp": otp})
    assert weak.status_code == 422
    rotated = owner.post(ROOT + "/password", headers=origin,
                         json={"password": PASSWORD, "new_password": "Second!Synthetic12", "otp": otp})
    assert rotated.status_code == 200, rotated.text
    assert owner.get("/api/v1/dashboard").status_code == 200
    assert "Argon2id password" in owner.get("/api/v1/security/status").json()["authentication"]
    clock[0] += 30
    too_soon = owner.post(ROOT + "/password", headers=origin, json={"password": "Second!Synthetic12",
        "new_password": "Third!Synthetic12", "otp": code_for(SECRET, clock[0] // 30)})
    assert too_soon.status_code == 422 and "one day" in too_soon.json()["detail"]
    clock[0] += 86400
    assert login(owner, clock, password="Second!Synthetic12", headers=origin).status_code == 200
    clock[0] += 30
    reused = owner.post(ROOT + "/password", headers=origin, json={"password": "Second!Synthetic12",
        "new_password": PASSWORD, "otp": code_for(SECRET, clock[0] // 30)})
    assert reused.status_code == 422 and "last ten" in reused.json()["detail"]


def test_login_lockout_rate_limit_and_validation_redaction(secure):
    _, _, _, clock, add, client = secure
    add("owner", "owner")
    browser = client()
    marker = "must-not-echo"
    bad = browser.post(ROOT + "/login", headers=ORIGIN, json={"username": "!bad", "password": marker, "otp": "bad"})
    assert bad.status_code == 422 and marker not in bad.text
    for _ in range(5):
        assert login(browser, clock, password="invalid").status_code == 401
    assert login(browser, clock).status_code == 401
    for _ in range(6):
        assert login(browser, clock, "unknown").status_code == 401
    assert login(browser, clock).status_code == 429
    clock[0] += 16 * 60
    assert login(browser, clock).status_code == 200


def test_vault_scope_credential_rotation_and_password_policy(secure):
    engine, settings, vault, *_ = secure
    assert password_policy("UPPERlower012", settings)
    assert password_policy(PASSWORD, settings) is None
    envelope = vault.seal(b"synthetic-data", "scope-a")
    assert vault.open(envelope, "scope-a") == b"synthetic-data"
    with pytest.raises(VaultUnavailable):
        vault.open(envelope, "scope-b")
    credential(engine, settings, vault, "ads_refresh_token", "synthetic-only-value")
    credential(engine, settings, vault, "ads_refresh_token", "synthetic-replacement")
    with Session(engine) as session:
        stored = session.scalar(sa.select(db.security_vault.c.envelope))
        assert b"synthetic" not in stored
    credential(engine, settings, vault, "ads_refresh_token", None)
    with Session(engine) as session:
        assert session.scalar(sa.select(db.security_vault.c.id)) is None


def test_report_minimization_scans_unselected_sheets():
    options = ImportOptions(kind="business")
    with pytest.raises(InvalidFile, match="buyer"):
        read_report("contact.csv", b"Date,Buyer Email,Sales\n2026-01-01,hidden,10", options)
    workbook = Workbook()
    workbook.active.append(["Date", "Sales"])
    workbook.active.append(["2026-01-01", 100])
    hidden = workbook.create_sheet("Hidden")
    hidden.sheet_state = "hidden"
    hidden.append(["Recipient Name"])
    hidden.append(["Dummy data"])
    file = BytesIO()
    workbook.save(file)
    with pytest.raises(InvalidFile, match="buyer"):
        read_report("contact.xlsx", file.getvalue(), options)


def test_encrypted_backup_restore_and_retention_only_removes_expired_inactive_payloads(secure, tmp_path):
    engine, settings, *_ = secure
    path = tmp_path / "source.db"
    with sqlite3.connect(path) as source:
        source.execute("CREATE TABLE data(value TEXT)")
        source.execute("INSERT INTO data VALUES ('fixture-content')")
    backup, restored = tmp_path / "backup.enc", tmp_path / "restored.db"
    password = "Synthetic backup passphrase 2026"
    sqlite_backup(path, backup, password)
    assert b"fixture-content" not in backup.read_bytes()
    sqlite_restore(backup, restored, password)
    with sqlite3.connect(restored) as check:
        assert check.execute("SELECT value FROM data").fetchone() == ("fixture-content",)
    with pytest.raises(ValueError, match="new"):
        sqlite_restore(backup, restored, password)

    with Session(engine) as session, session.begin():
        account = locked_account(session, settings.mode)
        values = dict(account_id=account, kind="business", filename="fixture.csv", sha256="f" * 64,
                      original=b"sample payload", options={}, row_count=0,
                      created_at=datetime.now(timezone.utc) - timedelta(days=120))
        first = session.scalar(db.import_jobs.insert().values(**values, status="rejected", source_key="x").returning(db.import_jobs.c.id))
        second = session.scalar(db.import_jobs.insert().values(**values, status="committed", source_key="y").returning(db.import_jobs.c.id))
    assert [row["id"] for row in retention(engine, settings)] == [first]
    with pytest.raises(ValueError):
        retention(engine, settings, apply=True, job_id=second)
    retention(engine, settings, apply=True, job_id=first)
    with Session(engine) as session:
        assert session.scalar(sa.select(db.import_jobs.c.original).where(db.import_jobs.c.id == first)) == b""
        assert session.scalar(sa.select(db.import_jobs.c.original).where(db.import_jobs.c.id == second)) == b"sample payload"
