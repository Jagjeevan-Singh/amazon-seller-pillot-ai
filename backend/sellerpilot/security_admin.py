"""Operator administration over the trusted workstation console."""
import argparse
import base64
from getpass import getpass
from pathlib import Path
import re
import secrets
import sys
from time import time

import sqlalchemy as sa
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from sellerpilot import schema as db
from sellerpilot.config import ROOT, Settings
from sellerpilot.db import open_engine
from sellerpilot.import_repository import locked_account
from sellerpilot.secret_vault import CREDENTIALS, Vault, VaultUnavailable
from sellerpilot.security_identity import (
    HASHER, USERS, credential_scope, delete_sessions, factor_scope, password_history, password_policy, security_event, verify_code,
)
from sellerpilot.security_maintenance import retention, sqlite_backup, sqlite_restore


def enrollment(engine, cfg, vault, username, role, password, secret, step, *, reset=False, stamp=None):
    if not re.fullmatch(r"[a-z0-9_.-]{1,64}", username) or role not in {"owner", "operator", "viewer"}:
        raise ValueError("Use a valid username and role.")
    violation = password_policy(password, cfg, username)
    if violation:
        raise ValueError(violation)
    with Session(engine) as session, session.begin():
        account = locked_account(session, cfg.mode)
        old = session.execute(sa.select(USERS).where(USERS.c.account_id == account,
                                     USERS.c.username == username)).mappings().one_or_none()
        if bool(old) != reset:
            raise ValueError("Enroll a new username or explicitly reset an existing operator.")
        history = password_history(old, password)
        from datetime import datetime, timezone
        values = dict(password_hash=HASHER.hash(password), password_history=history, role=old["role"] if old else role,
                      # Legacy columns remain populated for schema compatibility; password-only
                      # authentication no longer reads or requires a TOTP secret.
                      totp_envelope=vault.seal(b"", factor_scope(account, username)),
                      changed=int(time()) if stamp is None else stamp, totp_step=0, failures=0, locked_until=0, active=True,
                      approved=True, created_at=datetime.now(timezone.utc) if not old else old.get("created_at"))
        if old:
            session.execute(USERS.update().where(USERS.c.account_id == account, USERS.c.id == old["id"]).values(**values))
            delete_sessions(session, account, old["id"])
        else:
            session.execute(USERS.insert().values(account_id=account, username=username, **values))
        security_event(session, account, "operator_reset" if reset else "operator_enrolled")


def credential(engine, cfg, vault, name, value):
    if name not in CREDENTIALS:
        raise ValueError("Unknown credential type.")
    c = db.security_vault.c
    with Session(engine) as session, session.begin():
        account = locked_account(session, cfg.mode)
        where = (c.account_id == account, c.name == name)
        if value is None:
            session.execute(db.security_vault.delete().where(*where))
        else:
            if not 8 <= len(value) <= 8192:
                raise ValueError("Check the credential length.")
            fields = dict(envelope=vault.seal(value.encode(), credential_scope(account, name)), rotated=int(time()))
            if session.scalar(sa.select(c.id).where(*where)):
                session.execute(db.security_vault.update().where(*where).values(**fields))
            else:
                session.execute(db.security_vault.insert().values(account_id=account, name=name, **fields))
        security_event(session, account, "credential_revoked_local" if value is None else "credential_rotated_local",
                       detail={"credential_type": name})


def local_path(text):
    candidate = Path(text).resolve()
    if candidate.anchor.lower() != ROOT.anchor.lower():
        raise ValueError("Keep SellerPilot files on its workspace volume.")
    return candidate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("enroll", "reset", "disable", "revoke-sessions"):
        sub = commands.add_parser(command)
        sub.add_argument("username")
        if command == "enroll":
            sub.add_argument("--role", choices=("owner", "operator", "viewer"), default="owner")
    for command in ("credential-set", "credential-remove"):
        commands.add_parser(command).add_argument("name", choices=sorted(CREDENTIALS))
    backup = commands.add_parser("backup")
    backup.add_argument("output")
    restore = commands.add_parser("restore")
    restore.add_argument("backup")
    restore.add_argument("output")
    purge = commands.add_parser("retention")
    purge.add_argument("--job", type=int)
    purge.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    cfg = Settings()
    engine = open_engine(cfg.database_url)
    vault = Vault(cfg.security_vault_key_file)
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        parser.error("Run security administration in an interactive local console.")
    try:
        if args.command in {"enroll", "reset"}:
            password = getpass("New password: ")
            if password != getpass("Confirm password: "):
                raise ValueError("The passwords did not match.")
            violation = password_policy(password, cfg)
            if violation:
                raise ValueError(violation)
            enrollment(engine, cfg, vault, args.username.lower(), getattr(args, "role", "owner"),
                       password, b"", 0, reset=args.command == "reset")
            print(f"Operator ready for {cfg.mode.value} mode. Sign in with the username and password.")
        elif args.command in {"disable", "revoke-sessions"}:
            with Session(engine) as session, session.begin():
                account = locked_account(session, cfg.mode)
                u = USERS.c
                user = session.scalar(sa.select(u.id).where(u.account_id == account, u.username == args.username.lower()))
                if user is None:
                    raise ValueError("Operator is unavailable in this mode.")
                delete_sessions(session, account, user)
                if args.command == "disable":
                    session.execute(USERS.update().where(u.account_id == account, u.id == user).values(active=False))
                security_event(session, account, "operator_disabled" if args.command == "disable" else "sessions_revoked", user)
        elif args.command.startswith("credential-"):
            credential(engine, cfg, vault, args.name, getpass("New credential: ") if args.command == "credential-set" else None)
            print("Local vault updated. Follow the provider procedure to revoke old authorization.")
        elif args.command == "retention":
            if args.apply and input(f"Confirm review of legal holds and type PURGE {args.job}: ") != f"PURGE {args.job}":
                raise ValueError("Purge cancelled.")
            for row in retention(engine, cfg, apply=args.apply, job_id=args.job):
                print(row["id"], row["status"], row["sha256"])
        elif args.command in {"backup", "restore"}:
            source = make_url(cfg.database_url)
            output = local_path(args.output)
            if args.command == "backup" and source.get_backend_name() != "sqlite":
                raise ValueError("Use the documented PostgreSQL backup procedure.")
            passphrase = getpass("Independent backup passphrase: ")
            if args.command == "backup":
                if passphrase != getpass("Confirm backup passphrase: "):
                    raise ValueError("The passphrases did not match.")
                sqlite_backup(local_path(source.database), output, passphrase)
            else:
                sqlite_restore(local_path(args.backup), output, passphrase)
            print("Verified output written to a new file.")
    except (ValueError, OSError, VaultUnavailable) as exc:
        parser.exit(2, str(exc) + "\n")
    except Exception:
        parser.exit(2, "Operation failed. Check the local database, encryption key or backup passphrase.\n")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
