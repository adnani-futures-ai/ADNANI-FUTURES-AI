import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from adnani.config import settings


FILTER_SETTING_DEFAULTS = {
    "trend_4h": True,
    "trend_1h": True,
    "trend_15m": True,
    "bos": False,
    "liquidity_sweep": False,
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _database_path() -> Path:
    url = settings.database_url
    if not url.startswith("sqlite:///"):
        raise RuntimeError("This build supports SQLite DATABASE_URL values only")
    raw = url.removeprefix("sqlite:///")
    path = Path(raw)
    return path if path.is_absolute() else Path.cwd() / path


class Database:
    """SQLite persistence for Telegram users, subscriptions and audit events."""

    def __init__(self, path: Path | None = None):
        self.path = path or _database_path()

    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection

    @contextmanager
    def session(self):
        connection = self.connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self) -> None:
        with self.session() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA synchronous = NORMAL")
            connection.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    telegram_id INTEGER PRIMARY KEY,
                    username TEXT NOT NULL DEFAULT '',
                    first_name TEXT NOT NULL DEFAULT '',
                    active INTEGER NOT NULL DEFAULT 0 CHECK (active IN (0, 1)),
                    subscribed INTEGER NOT NULL DEFAULT 0 CHECK (subscribed IN (0, 1)),
                    subscription_expires_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(users)")
            }
            if "subscription_expires_at" not in columns:
                connection.execute(
                    "ALTER TABLE users ADD COLUMN subscription_expires_at TEXT"
                )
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
            connection.execute("""
                CREATE TABLE IF NOT EXISTS scan_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    status TEXT NOT NULL,
                    scanned INTEGER NOT NULL DEFAULT 0,
                    watch_count INTEGER NOT NULL DEFAULT 0,
                    unavailable_count INTEGER NOT NULL DEFAULT 0,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS runtime_settings (
                    setting_key TEXT PRIMARY KEY,
                    setting_value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS scanner_notification_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    payload_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS backtest_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL,
                    status TEXT NOT NULL,
                    trades INTEGER NOT NULL DEFAULT 0,
                    net_return_pct REAL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS processed_telegram_updates (
                    update_id INTEGER PRIMARY KEY,
                    status TEXT NOT NULL CHECK (status IN ('processing', 'processed')),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_users_active_subscribed "
                "ON users(active, subscribed)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_audit_created_at ON audit_events(created_at)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_scan_runs_created_at ON scan_runs(created_at)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_backtest_runs_created_at "
                "ON backtest_runs(created_at)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_telegram_updates_updated "
                "ON processed_telegram_updates(updated_at)"
            )

    def register_seen_user(
        self, telegram_id: int, username: str = "", first_name: str = ""
    ) -> None:
        now = _utc_now().isoformat()
        with self.session() as connection:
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
        with self.session() as connection:
            row = connection.execute(
                "SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)
            ).fetchone()
        return dict(row) if row else None

    def list_users(self, limit: int = 50) -> list[dict]:
        with self.session() as connection:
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
        subscription_days: int | None = None,
    ) -> None:
        now_dt = _utc_now()
        now = now_dt.isoformat()
        expiry = None
        if subscribed is True:
            subscription_days = 30 if subscription_days is None else subscription_days
            if not 1 <= subscription_days <= 3650:
                raise ValueError("Subscription duration must be between 1 and 3650 days")
            expiry = (now_dt + timedelta(days=subscription_days)).isoformat()

        with self.session() as connection:
            connection.execute(
                """
                INSERT INTO users(telegram_id, created_at, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(telegram_id) DO NOTHING
                """,
                (target_id, now, now),
            )
            current = connection.execute(
                "SELECT active FROM users WHERE telegram_id = ?", (target_id,)
            ).fetchone()
            effective_active = bool(active) if active is not None else bool(current["active"])
            if subscribed is True and not effective_active:
                raise ValueError("Cannot subscribe an inactive Telegram user")

            if active is not None:
                connection.execute(
                    "UPDATE users SET active = ?, updated_at = ? WHERE telegram_id = ?",
                    (int(active), now, target_id),
                )
                if not active:
                    connection.execute(
                        """
                        UPDATE users SET subscribed = 0, subscription_expires_at = NULL
                        WHERE telegram_id = ?
                        """,
                        (target_id,),
                    )
            if subscribed is not None:
                connection.execute(
                    """
                    UPDATE users
                    SET subscribed = ?, subscription_expires_at = ?, updated_at = ?
                    WHERE telegram_id = ?
                    """,
                    (int(subscribed), expiry, now, target_id),
                )
            details = (
                f"active={active};subscribed={subscribed};"
                f"subscription_days={subscription_days}"
            )
            connection.execute(
                """
                INSERT INTO audit_events(
                    actor_telegram_id, action, target_telegram_id, details, created_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (actor_id, "user_access_updated", target_id, details, now),
            )

    def is_active_subscriber(self, telegram_id: int) -> bool:
        now = _utc_now().isoformat()
        with self.session() as connection:
            row = connection.execute(
                """
                SELECT 1 FROM users
                WHERE telegram_id = ?
                  AND active = 1
                  AND subscribed = 1
                  AND (
                    subscription_expires_at IS NULL
                    OR subscription_expires_at > ?
                  )
                """,
                (telegram_id, now),
            ).fetchone()
        return row is not None

    def claim_telegram_update(self, update_id: int) -> bool:
        now_dt = _utc_now()
        now = now_dt.isoformat()
        cutoff = (now_dt - timedelta(days=30)).isoformat()
        stale_cutoff = (now_dt - timedelta(minutes=10)).isoformat()
        with self.session() as connection:
            connection.execute(
                "DELETE FROM processed_telegram_updates WHERE updated_at < ?", (cutoff,)
            )
            connection.execute(
                """
                DELETE FROM processed_telegram_updates
                WHERE status = 'processing' AND updated_at < ?
                """,
                (stale_cutoff,),
            )
            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO processed_telegram_updates(
                    update_id, status, created_at, updated_at
                ) VALUES (?, 'processing', ?, ?)
                """,
                (update_id, now, now),
            )
        return cursor.rowcount == 1

    def mark_telegram_update_processed(self, update_id: int) -> None:
        now = _utc_now().isoformat()
        with self.session() as connection:
            connection.execute(
                """
                UPDATE processed_telegram_updates
                SET status = 'processed', updated_at = ?
                WHERE update_id = ?
                """,
                (now, update_id),
            )

    def release_telegram_update(self, update_id: int) -> None:
        with self.session() as connection:
            connection.execute(
                "DELETE FROM processed_telegram_updates WHERE update_id = ?", (update_id,)
            )

    def save_scan_run(self, result: dict) -> int:
        if not isinstance(result, dict):
            raise ValueError("Scan result must be an object")
        watchlist = result.get("watchlist", [])
        unavailable = result.get("unavailable", [])
        if not isinstance(watchlist, list) or not isinstance(unavailable, list):
            raise ValueError("Malformed scan result collections")
        watch_count = sum(
            1 for item in watchlist
            if isinstance(item, dict) and str(item.get("status", "")).startswith("WATCH_")
        )
        payload = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
        now = _utc_now().isoformat()
        with self.session() as connection:
            cursor = connection.execute(
                """
                INSERT INTO scan_runs(
                    status, scanned, watch_count, unavailable_count, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    str(result.get("status", "UNKNOWN"))[:64],
                    int(result.get("scanned", 0)),
                    watch_count,
                    len(unavailable),
                    payload,
                    now,
                ),
            )
            return int(cursor.lastrowid)

    def get_latest_scan(self) -> dict | None:
        with self.session() as connection:
            row = connection.execute(
                "SELECT * FROM scan_runs ORDER BY id DESC LIMIT 1"
            ).fetchone()
        if not row:
            return None
        result = dict(row)
        result["payload"] = json.loads(result.pop("payload_json"))
        return result

    def get_recent_scans(self, limit: int = 5) -> list[dict]:
        if not 1 <= limit <= 100:
            raise ValueError("Scan history limit must be between 1 and 100")
        with self.session() as connection:
            rows = connection.execute(
                """
                SELECT id, status, scanned, watch_count, unavailable_count, created_at
                FROM scan_runs ORDER BY id DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]


    def save_backtest_run(self, result: dict) -> int:
        if not isinstance(result, dict) or not isinstance(result.get("symbol"), str):
            raise ValueError("Backtest result must include a symbol")
        try:
            trades = int(result.get("trades", 0))
            net_return = result.get("net_return_pct")
            net_return = float(net_return) if net_return is not None else None
        except (TypeError, ValueError) as exc:
            raise ValueError("Malformed backtest summary") from exc
        payload = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
        now = _utc_now().isoformat()
        with self.session() as connection:
            cursor = connection.execute(
                """
                INSERT INTO backtest_runs(
                    symbol, status, trades, net_return_pct, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    result["symbol"][:32],
                    str(result.get("status", "UNKNOWN"))[:64],
                    trades,
                    net_return,
                    payload,
                    now,
                ),
            )
            return int(cursor.lastrowid)

    def get_recent_backtests(self, limit: int = 10) -> list[dict]:
        if not 1 <= limit <= 100:
            raise ValueError("Backtest history limit must be between 1 and 100")
        with self.session() as connection:
            rows = connection.execute(
                """
                SELECT id, symbol, status, trades, net_return_pct, created_at
                FROM backtest_runs ORDER BY id DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]


    def get_scanner_notification_state(self) -> dict[str, str]:
        with self.session() as connection:
            row = connection.execute(
                "SELECT payload_json FROM scanner_notification_state WHERE id = 1"
            ).fetchone()
        return json.loads(row["payload_json"]) if row else {}

    def set_scanner_notification_state(self, watch_map: dict[str, str]) -> None:
        if not isinstance(watch_map, dict) or any(
            not isinstance(symbol, str)
            or not isinstance(status, str)
            or not status.startswith("WATCH_")
            for symbol, status in watch_map.items()
        ):
            raise ValueError("Invalid scanner notification state")
        payload = json.dumps(watch_map, ensure_ascii=False, separators=(",", ":"))
        with self.session() as connection:
            connection.execute(
                """
                INSERT INTO scanner_notification_state(id, payload_json, updated_at)
                VALUES (1, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (payload, _utc_now().isoformat()),
            )


    def get_runtime_setting(self, key: str, default: int) -> int:
        bounds = {
            "scan_interval_seconds": (60, 3600),
            "scan_max_symbols": (1, 50),
        }
        if key not in bounds:
            raise ValueError("Unsupported runtime setting")
        with self.session() as connection:
            row = connection.execute(
                "SELECT setting_value FROM runtime_settings WHERE setting_key = ?",
                (key,),
            ).fetchone()
        value = int(row["setting_value"]) if row else int(default)
        lower, upper = bounds[key]
        if not lower <= value <= upper:
            raise ValueError("Stored runtime setting is outside allowed bounds")
        return value

    def set_runtime_setting(self, key: str, value: int) -> None:
        bounds = {
            "scan_interval_seconds": (60, 3600),
            "scan_max_symbols": (1, 50),
        }
        if key not in bounds:
            raise ValueError("Unsupported runtime setting")
        try:
            parsed = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("Runtime setting must be an integer") from exc
        lower, upper = bounds[key]
        if not lower <= parsed <= upper:
            raise ValueError(f"{key} must be between {lower} and {upper}")
        with self.session() as connection:
            connection.execute(
                """
                INSERT INTO runtime_settings(setting_key, setting_value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(setting_key) DO UPDATE SET
                    setting_value = excluded.setting_value,
                    updated_at = excluded.updated_at
                """,
                (key, str(parsed), _utc_now().isoformat()),
            )


    def get_filter_settings(self) -> dict[str, bool]:
        with self.session() as connection:
            rows = connection.execute(
                "SELECT setting_key, setting_value FROM runtime_settings"
            ).fetchall()
        stored = {row["setting_key"]: row["setting_value"] for row in rows}
        result = {}
        for key, default in FILTER_SETTING_DEFAULTS.items():
            raw = stored.get(key)
            if raw is None:
                result[key] = default
            elif raw in ("0", "1"):
                result[key] = raw == "1"
            else:
                raise ValueError(f"Stored filter setting {key} is invalid")
        if not any(result[key] for key in ("trend_4h", "trend_1h", "trend_15m")):
            raise ValueError("At least one timeframe trend filter must remain enabled")
        return result

    def set_filter_setting(self, key: str, enabled: bool) -> None:
        if key not in FILTER_SETTING_DEFAULTS:
            raise ValueError("Unsupported filter setting")
        if not isinstance(enabled, bool):
            raise ValueError("Filter state must be boolean")
        current = self.get_filter_settings()
        candidate = {**current, key: enabled}
        if not any(candidate[name] for name in ("trend_4h", "trend_1h", "trend_15m")):
            raise ValueError("At least one timeframe trend filter must remain enabled")
        with self.session() as connection:
            connection.execute(
                """
                INSERT INTO runtime_settings(setting_key, setting_value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(setting_key) DO UPDATE SET
                    setting_value = excluded.setting_value,
                    updated_at = excluded.updated_at
                """,
                (key, "1" if enabled else "0", _utc_now().isoformat()),
            )
