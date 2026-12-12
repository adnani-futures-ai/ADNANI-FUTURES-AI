import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3

from adnani.database import Database


def integrity_check(path: Path) -> None:
    connection = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)
    try:
        result = connection.execute("PRAGMA integrity_check").fetchone()
        if not result or result[0] != "ok":
            raise RuntimeError(f"SQLite integrity check failed: {result}")
        tables = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
        if "users" not in tables or "processed_telegram_updates" not in tables:
            raise RuntimeError("The selected file is not an ADNANI application database.")
    finally:
        connection.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a consistent SQLite online backup.")
    parser.add_argument("--output", type=Path, help="Destination .sqlite3 file.")
    args = parser.parse_args()
    source = Database().path.resolve()
    if not source.is_file():
        print(f"FAIL: database file does not exist: {source}")
        return 1
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destination = (args.output or source.parent / "backups" / f"adnani-{stamp}.sqlite3").resolve()
    if destination == source:
        print("FAIL: backup destination must differ from the live database.")
        return 1
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(destination.parent, 0o700)
    if destination.exists():
        print("FAIL: refusing to overwrite an existing backup.")
        return 1
    src = sqlite3.connect(source)
    dst = sqlite3.connect(destination)
    try:
        src.backup(dst)
        dst.commit()
    finally:
        dst.close()
        src.close()
    os.chmod(destination, 0o600)
    integrity_check(destination)
    print(f"PASS: consistent SQLite backup created: {destination}")
    print("PASS: PRAGMA integrity_check = ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
