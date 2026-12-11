"""Explicit, offline data maintenance with no automatic destructive operations."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
import secrets
import sqlite3

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
import sqlalchemy as sa
from sqlalchemy.orm import Session

from sellerpilot import schema as db
from sellerpilot.import_repository import find_account, locked_account
from sellerpilot.security_identity import security_event

FORMAT = b"SellerPilotBackup/v1\0"


def _backup_key(passphrase, salt):
    if len(passphrase) < 16:
        raise ValueError("Use at least 16 characters for the backup passphrase.")
    return Scrypt(salt=salt, length=32, n=2**17, r=8, p=1).derive(passphrase.encode())


def _require_new(path: Path):
    if path.exists():
        raise ValueError("Choose a new output file.")


def sqlite_backup(database: Path, output: Path, passphrase):
    _require_new(output)
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as source, closing(sqlite3.connect(":memory:")) as copy:
        source.backup(copy)
        if copy.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("The SQLite backup did not pass its integrity check.")
        ciphertext = AESGCM(_backup_key(passphrase, salt)).encrypt(nonce, copy.serialize(), FORMAT)
    with output.open("xb") as stream:
        stream.write(FORMAT + salt + nonce + ciphertext)


def sqlite_restore(backup: Path, output: Path, passphrase):
    _require_new(output)
    raw = backup.read_bytes()
    if not raw.startswith(FORMAT) or len(raw) < len(FORMAT) + 45:
        raise ValueError("The backup header is invalid.")
    data = raw[len(FORMAT):]
    content = AESGCM(_backup_key(passphrase, data[:16])).decrypt(data[16:28], data[28:], FORMAT)
    with closing(sqlite3.connect(":memory:")) as copy:
        copy.deserialize(content)
        if copy.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("The SQLite restore did not pass its integrity check.")
    with output.open("xb") as stream:
        stream.write(content)


def retention(engine, settings, *, apply=False, job_id=None):
    if apply and job_id is None:
        raise ValueError("Select one expired import identifier to purge.")
    cutoff = datetime.now(timezone.utc) - timedelta(days=settings.security_report_retention_days)
    jobs, rows = db.import_jobs, db.import_rows
    c = jobs.c
    with Session(engine) as session, session.begin():
        account = (locked_account if apply else find_account)(session, settings.mode)
        query = sa.select(c.id, c.status, c.sha256).where(
            c.account_id == account, c.status.in_(("rolled_back", "rejected")),
            sa.func.coalesce(c.rolled_back_at, c.created_at) < cutoff, sa.func.length(c.original) > 0)
        if job_id is not None:
            query = query.where(c.id == job_id)
        candidates = session.execute(query.order_by(c.id).limit(100)).mappings().all()
        if apply and not candidates:
            raise ValueError("The import is active, too recent, already purged or outside this workspace.")
        if apply:
            session.execute(rows.delete().where(rows.c.account_id == account, rows.c.job_id == job_id))
            session.execute(db.import_errors.delete().where(db.import_errors.c.account_id == account, db.import_errors.c.job_id == job_id))
            session.execute(jobs.update().where(c.account_id == account, c.id == job_id).values(
                original=b"", filename="Purged source", options={"retention_purged": True}))
            security_event(session, account, "import_payload_purged", detail={"job_id": job_id})
        return [dict(row) for row in candidates]
