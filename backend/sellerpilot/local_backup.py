"""Non-interactive wrapper used only by the inspectable Windows lifecycle scripts.

The trusted security_admin console remains interactive. This helper receives a
passphrase over stdin from a caller that owns the local process and never puts
it in an argument, environment variable or log.
"""
import argparse
import sys
from pathlib import Path

from sqlalchemy.engine import make_url

from sellerpilot.config import ROOT, Settings
from sellerpilot.security_maintenance import sqlite_backup, sqlite_restore


def local_path(value: str) -> Path:
    path = Path(value).resolve()
    root = ROOT.resolve()
    if (path.anchor.lower() != root.anchor.lower() or
            not (path == root or str(path).lower().startswith(str(root).lower() + "\\"))):
        raise ValueError("Keep SellerPilot files on its workspace volume.")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    backup = commands.add_parser("backup")
    backup.add_argument("output")
    restore = commands.add_parser("restore")
    restore.add_argument("backup")
    restore.add_argument("output")
    args = parser.parse_args()
    cfg = Settings()
    source = make_url(cfg.database_url)
    if source.get_backend_name() != "sqlite":
        raise ValueError("The local encrypted wrapper supports SQLite. Use the PostgreSQL procedure in DEPLOYMENT.md.")
    secret = sys.stdin.readline().rstrip("\r\n")
    if not secret:
        raise ValueError("A backup passphrase is required over stdin.")
    if args.command == "backup":
        confirmation = sys.stdin.readline().rstrip("\r\n")
        if secret != confirmation:
            raise ValueError("The passphrases did not match.")
        sqlite_backup(local_path(source.database), local_path(args.output), secret)
    else:
        sqlite_restore(local_path(args.backup), local_path(args.output), secret)
    print("Verified output written to a new file.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2)
