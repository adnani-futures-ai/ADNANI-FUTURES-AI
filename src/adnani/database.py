import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from adnani.config import settings


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _database_path() -> Path:
    url = settings.database_url
    if not url.startswith("sqlite:///"):
        raise RuntimeError("This build supports SQLite DATABASE_URL values only")
    raw = url.removeprefix("sqlite:///")
    path = Path(raw)
    return path if path.is_absolute() else Path.cwd() / path


class Database:
    """Small SQLite persistence layer for users and administrative audit events."""

    def __init__(self, path: Path | None = None):
        self.path = path or _database_path()

    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def initialize(self) -> None:
        with self.connect() as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    telegram_id INTEGER PRIMARY KEY,
                    username TEXT NOT NULL DEFAULT '',
                    first_name TEXT NOT NULL DEFAULT '',
                    active INTEGER NOT NULL DEFAULT 0 CHECK (active IN (0, 1)),
                    subscribed INTEGER NOT NULL DEFAULT 0 CHECK (subscribed IN (0, 1)),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS audit_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    actor_telegram_id INTEGER NOT NULL,
                    action TEXT NOT NULL,
                    target_telegram_id INTEGER,
                    details TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                )
            """)
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_users_active_subscribed ON users(active, subscribed)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_audit_created_at ON audit_events(created_at)"
            )

    def register_seen_user(self, telegram_id: int, username: str = "", first_name: str = "") -> None:
        now = _utc_now()
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO users(telegram_id, username, first_name, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(telegram_id) DO UPDATE SET
                    username=excluded.username,
                    first_name=excluded.first_name,
                    updated_at=excluded.updated_at
                """,
                (telegram_id, username[:64], first_name[:128], now, now),
            )

    def get_user(self, telegram_id: int):
        with self.connect() as connection:
            row = connection.execute(
                "SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)
            ).fetchone()
        return dict(row) if row else None

    def list_users(self, limit: int = 50) -> list[dict]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM users ORDER BY updated_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    def set_user_access(
        self,
        actor_id: int,
        target_id: int,
        *,
        active: bool | None = None,
        subscribed: bool | None = None,
    ) -> None:
        now = _utc_now()
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO users(telegram_id, created_at, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(telegram_id) DO NOTHING
                """,
                (target_id, now, now),
            )
            if active is not None:
                connection.execute(
                    "UPDATE users SET active = ?, updated_at = ? WHERE telegram_id = ?",
                    (int(active), now, target_id),
                )
                if not active:
                    connection.execute(
                        "UPDATE users SET subscribed = 0 WHERE telegram_id = ?", (target_id,)
                    )
            if subscribed is not None:
                connection.execute(
                    "UPDATE users SET subscribed = ?, updated_at = ? WHERE telegram_id = ?",
                    (int(subscribed), now, target_id),
                )
            connection.execute(
                """
                INSERT INTO audit_events(actor_telegram_id, action, target_telegram_id, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (
                    actor_id,
                    "user_access_updated",
                    target_id,
                    now,
                ),
            )

    def is_active_subscriber(self, telegram_id: int) -> bool:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM users WHERE telegram_id = ? AND active = 1 AND subscribed = 1",
                (telegram_id,),
            ).fetchone()
        return row is not None
