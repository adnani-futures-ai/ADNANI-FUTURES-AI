import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3

from adnani.database import Database


def check_database(path: Path) -> None:
    connection = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)
    try:
        result = connection.execute("PRAGMA integrity_check").fetchone()
        if not result or result[0] != "ok":
            raise RuntimeError(f"SQLite integrity check failed: {result}")
        tables = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
        if "users" not in tables or "processed_telegram_updates" not in tables:
            raise RuntimeError("Backup is not an ADNANI application database.")
    finally:
        connection.close()


def copy_database(source: Path, destination: Path) -> None:
    src = sqlite3.connect(f"file:{source.resolve()}?mode=ro", uri=True)
    dst = sqlite3.connect(destination)
    try:
        src.backup(dst)
        dst.commit()
    finally:
        dst.close()
        src.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Restore an ADNANI SQLite database after stopping the app and workers."
    )
    parser.add_argument("backup", type=Path)
    parser.add_argument("--confirm", action="store_true",
                        help="Confirm services are stopped and restore is intended.")
    args = parser.parse_args()
    if not args.confirm:
        parser.error("Stop ADNANI services, then rerun with --confirm.")
    source = args.backup.resolve()
    destination = Database().path.resolve()
    if not source.is_file() or source == destination:
        print("FAIL: backup file is missing or is the live database.")
        return 1
    check_database(source)
    destination.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    temp = destination.with_name(destination.name + ".restore.tmp")
    if temp.exists():
        temp.unlink()
    copy_database(source, temp)
    check_database(temp)
    if destination.exists():
        safety_dir = destination.parent / "backups"
        safety_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(safety_dir, 0o700)
        safety_copy = safety_dir / f"pre-restore-{stamp}.sqlite3"
        copy_database(destination, safety_copy)
        check_database(safety_copy)
        os.chmod(safety_copy, 0o600)
        print(f"Safety backup of current database: {safety_copy}")
    os.replace(temp, destination)
    os.chmod(destination, 0o600)
    check_database(destination)
    print(f"PASS: restored and verified database: {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
