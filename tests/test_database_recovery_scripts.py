import os
from pathlib import Path
import subprocess
import sys

from adnani.database import Database


ROOT = Path(__file__).resolve().parents[1]


def _run(script: str, *args: str, database: Path):
    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{database.resolve()}"
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / script), *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_sqlite_backup_and_restore_round_trip(tmp_path):
    database_path = tmp_path / "adnani.sqlite3"
    backup_path = tmp_path / "backup.sqlite3"
    database = Database(database_path)
    database.initialize()
    database.register_seen_user(101, "before_restore", "Before")

    backup = _run(
        "backup_database.py",
        "--output",
        str(backup_path),
        database=database_path,
    )
    assert backup.returncode == 0, backup.stdout + backup.stderr
    assert backup_path.is_file()

    database.register_seen_user(202, "after_backup", "After")
    assert database.get_user(202) is not None

    restore = _run(
        "restore_database.py",
        str(backup_path),
        "--confirm",
        database=database_path,
    )
    assert restore.returncode == 0, restore.stdout + restore.stderr

    restored = Database(database_path)
    assert restored.get_user(101)["username"] == "before_restore"
    assert restored.get_user(202) is None
    safety_copies = list((tmp_path / "backups").glob("pre-restore-*.sqlite3"))
    assert len(safety_copies) == 1
