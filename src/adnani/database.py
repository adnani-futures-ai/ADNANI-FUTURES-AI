import hashlib
import json
import math
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from adnani.config import settings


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
            connection.execute("""
                CREATE TABLE IF NOT EXISTS signal_candidates (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    fingerprint TEXT NOT NULL UNIQUE,
                    source_scan_id INTEGER NOT NULL REFERENCES scan_runs(id),
                    symbol TEXT NOT NULL,
                    timeframe TEXT NOT NULL,
                    side TEXT NOT NULL CHECK (side IN ('LONG', 'SHORT')),
                    entry REAL NOT NULL CHECK (entry > 0),
                    stop_loss REAL NOT NULL CHECK (stop_loss > 0),
                    take_profit REAL NOT NULL CHECK (take_profit > 0),
                    risk_reward REAL NOT NULL CHECK (risk_reward > 0),
                    trigger TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'CANDIDATE_NOT_LIVE',
                    entry_touched_at TEXT,
                    last_evaluated_candle_at INTEGER,
                    last_checked_at TEXT,
                    created_at TEXT NOT NULL
                )
            """)
            candidate_columns = {
                row["name"] for row in connection.execute(
                    "PRAGMA table_info(signal_candidates)"
                )
            }
            if "entry_touched_at" not in candidate_columns:
                connection.execute(
                    "ALTER TABLE signal_candidates ADD COLUMN entry_touched_at TEXT"
                )
            if "last_evaluated_candle_at" not in candidate_columns:
                connection.execute(
                    "ALTER TABLE signal_candidates ADD COLUMN last_evaluated_candle_at INTEGER"
                )
            if "last_checked_at" not in candidate_columns:
                connection.execute(
                    "ALTER TABLE signal_candidates ADD COLUMN last_checked_at TEXT"
                )
            connection.execute("""
                CREATE TABLE IF NOT EXISTS signal_candidate_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    candidate_id INTEGER NOT NULL REFERENCES signal_candidates(id),
                    event_type TEXT NOT NULL,
                    details_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE TRIGGER IF NOT EXISTS protect_signal_candidate_decision
                BEFORE UPDATE OF fingerprint, source_scan_id, symbol, timeframe, side,
                    entry, stop_loss, take_profit, risk_reward, trigger, created_at
                ON signal_candidates
                BEGIN
                    SELECT RAISE(ABORT, 'signal decision fields are immutable');
                END
            """)
            connection.execute("""
                CREATE TRIGGER IF NOT EXISTS enforce_signal_candidate_status_flow
                BEFORE UPDATE OF status ON signal_candidates
                WHEN NOT (
                    OLD.status = NEW.status
                    OR (
                        OLD.status = 'CANDIDATE_NOT_LIVE'
                        AND NEW.status IN ('PAPER_ENTRY_TOUCHED', 'PAPER_AMBIGUOUS')
                    )
                    OR (
                        OLD.status = 'PAPER_ENTRY_TOUCHED'
                        AND NEW.status IN (
                            'PAPER_TP_HIT', 'PAPER_SL_HIT', 'PAPER_AMBIGUOUS'
                        )
                    )
                )
                BEGIN
                    SELECT RAISE(ABORT, 'invalid paper candidate status transition');
                END
            """)
            connection.execute("""
                CREATE TRIGGER IF NOT EXISTS prevent_signal_candidate_delete
                BEFORE DELETE ON signal_candidates
                BEGIN
                    SELECT RAISE(ABORT, 'signal candidates cannot be deleted');
                END
            """)
            connection.execute("""
                CREATE TRIGGER IF NOT EXISTS prevent_signal_event_update
                BEFORE UPDATE ON signal_candidate_events
                BEGIN
                    SELECT RAISE(ABORT, 'signal events are append-only');
                END
            """)
            connection.execute("""
                CREATE TRIGGER IF NOT EXISTS prevent_signal_event_delete
                BEFORE DELETE ON signal_candidate_events
                BEGIN
                    SELECT RAISE(ABORT, 'signal events are append-only');
                END
            """)
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_signal_candidates_created "
                "ON signal_candidates(created_at DESC)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_signal_candidates_monitor_rotation "
                "ON signal_candidates(status, last_checked_at, created_at)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_signal_events_candidate "
                "ON signal_candidate_events(candidate_id, id)"
            )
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
            scan_id = int(cursor.lastrowid)
            for item in watchlist:
                if not isinstance(item, dict):
                    continue
                candidate = item.get("research_candidate")
                if not isinstance(candidate, dict):
                    continue
                self._insert_signal_candidate(
                    connection, scan_id, item.get("symbol"), candidate, now
                )
            return scan_id

    @staticmethod
    def _insert_signal_candidate(connection, scan_id, watch_symbol, candidate, now):
        symbol = candidate.get("symbol") or watch_symbol
        side = candidate.get("side")
        timeframe = candidate.get("timeframe", "15m")
        trigger = candidate.get("trigger", "UNKNOWN")
        if (
            not isinstance(symbol, str) or not symbol
            or side not in ("LONG", "SHORT")
            or not isinstance(timeframe, str) or not isinstance(trigger, str)
            or candidate.get("status") != "CANDIDATE_NOT_LIVE"
        ):
            return
        try:
            entry = float(candidate["entry"])
            stop = float(candidate["stop_loss"])
            target = float(candidate["take_profit"])
            reward_risk = float(candidate["risk_reward"])
        except (KeyError, TypeError, ValueError):
            return
        if not all(math.isfinite(value) and value > 0 for value in
                   (entry, stop, target, reward_risk)):
            return
        if (side == "LONG" and not stop < entry < target) or (
            side == "SHORT" and not target < entry < stop
        ):
            return
        decision = {
            "symbol": symbol, "timeframe": timeframe, "side": side,
            "entry": entry, "stop_loss": stop, "take_profit": target,
            "risk_reward": reward_risk, "trigger": trigger,
        }
        fingerprint = hashlib.sha256(
            json.dumps(decision, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO signal_candidates(
                fingerprint, source_scan_id, symbol, timeframe, side, entry,
                stop_loss, take_profit, risk_reward, trigger, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'CANDIDATE_NOT_LIVE', ?)
            """,
            (
                fingerprint, scan_id, symbol, timeframe, side, entry, stop,
                target, reward_risk, trigger, now,
            ),
        )
        if cursor.rowcount == 1:
            candidate_id = int(cursor.lastrowid)
            connection.execute(
                """
                INSERT INTO signal_candidate_events(
                    candidate_id, event_type, details_json, created_at
                ) VALUES (?, 'ISSUED', ?, ?)
                """,
                (
                    candidate_id,
                    json.dumps({"source_scan_id": scan_id}, separators=(",", ":")),
                    now,
                ),
            )

    def record_candidate_entry_touch(
        self, symbol: str, mark_price: float, observed_at: str | None = None
    ) -> int:
        """Mark eligible candidates as paper-entered when the entry trigger is touched."""
        try:
            price = float(mark_price)
        except (TypeError, ValueError) as exc:
            raise ValueError("Mark price must be a finite positive number") from exc
        if not math.isfinite(price) or price <= 0:
            raise ValueError("Mark price must be a finite positive number")
        timestamp = observed_at or _utc_now().isoformat()
        if not isinstance(timestamp, str) or not timestamp:
            raise ValueError("Observation timestamp is required")
        changed = 0
        with self.session() as connection:
            rows = connection.execute(
                """
                SELECT id, side, entry, take_profit FROM signal_candidates
                WHERE symbol = ? AND status = 'CANDIDATE_NOT_LIVE'
                """,
                (symbol,),
            ).fetchall()
            for row in rows:
                touched = (
                    price >= row["entry"] if row["side"] == "LONG"
                    else price <= row["entry"]
                )
                if not touched:
                    continue
                target_already_crossed = (
                    price >= row["take_profit"] if row["side"] == "LONG"
                    else price <= row["take_profit"]
                )
                next_status = (
                    "PAPER_AMBIGUOUS" if target_already_crossed
                    else "PAPER_ENTRY_TOUCHED"
                )
                event_type = (
                    "PAPER_AMBIGUOUS" if target_already_crossed
                    else "PAPER_ENTRY_TOUCHED"
                )
                cursor = connection.execute(
                    """
                    UPDATE signal_candidates
                    SET status = ?, entry_touched_at = ?
                    WHERE id = ? AND status = 'CANDIDATE_NOT_LIVE'
                    """,
                    (next_status, timestamp, row["id"]),
                )
                if cursor.rowcount:
                    details = {
                        "mark_price": price,
                        "observed_at": timestamp,
                    }
                    if target_already_crossed:
                        details["reason"] = "entry_and_target_crossed_in_same_observation"
                    connection.execute(
                        """
                        INSERT INTO signal_candidate_events(
                            candidate_id, event_type, details_json, created_at
                        ) VALUES (?, ?, ?, ?)
                        """,
                        (
                            row["id"], event_type,
                            json.dumps(details, separators=(",", ":")),
                            timestamp,
                        ),
                    )
                    changed += 1
        return changed

    def evaluate_paper_candidate_candle(
        self, candidate_id: int, candle: dict
    ) -> str:
        """Evaluate one completed OHLC candle; simultaneous stop/target is ambiguous."""
        if not isinstance(candle, dict):
            raise ValueError("Candle must be an object")
        try:
            timestamp = int(candle["timestamp"])
            high = float(candle["high"])
            low = float(candle["low"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Candle timestamp/high/low are required") from exc
        if timestamp <= 0 or not math.isfinite(high) or not math.isfinite(low):
            raise ValueError("Invalid candle values")
        if low <= 0 or high < low:
            raise ValueError("Invalid candle high/low range")
        now = _utc_now().isoformat()
        with self.session() as connection:
            row = connection.execute(
                "SELECT * FROM signal_candidates WHERE id = ?", (candidate_id,)
            ).fetchone()
            if row is None:
                raise ValueError("Unknown signal candidate")
            if row["status"] != "PAPER_ENTRY_TOUCHED":
                return row["status"]
            if row["entry_touched_at"] is None:
                return row["status"]
            # A candle must begin after the entry observation, otherwise its
            # OHLC sequence could include price action from before paper entry.
            try:
                entry_time = datetime.fromisoformat(row["entry_touched_at"])
                candle_time = datetime.fromtimestamp(timestamp / 1000, timezone.utc)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError("Invalid candidate/candle timestamp") from exc
            if candle_time <= entry_time:
                return row["status"]
            if (
                row["last_evaluated_candle_at"] is not None
                and timestamp <= row["last_evaluated_candle_at"]
            ):
                return row["status"]
            if row["side"] == "LONG":
                stop_hit = low <= row["stop_loss"]
                target_hit = high >= row["take_profit"]
            else:
                stop_hit = high >= row["stop_loss"]
                target_hit = low <= row["take_profit"]
            if stop_hit and target_hit:
                next_status, event_type = "PAPER_AMBIGUOUS", "PAPER_AMBIGUOUS"
            elif stop_hit:
                next_status, event_type = "PAPER_SL_HIT", "PAPER_SL_HIT"
            elif target_hit:
                next_status, event_type = "PAPER_TP_HIT", "PAPER_TP_HIT"
            else:
                connection.execute(
                    """
                    UPDATE signal_candidates SET last_evaluated_candle_at = ?
                    WHERE id = ?
                    """,
                    (timestamp, candidate_id),
                )
                return row["status"]
            connection.execute(
                """
                UPDATE signal_candidates
                SET status = ?, last_evaluated_candle_at = ?
                WHERE id = ? AND status = 'PAPER_ENTRY_TOUCHED'
                """,
                (next_status, timestamp, candidate_id),
            )
            connection.execute(
                """
                INSERT INTO signal_candidate_events(
                    candidate_id, event_type, details_json, created_at
                ) VALUES (?, ?, ?, ?)
                """,
                (
                    candidate_id, event_type,
                    json.dumps(
                        {"candle_timestamp": timestamp, "high": high, "low": low},
                        separators=(",", ":"),
                    ),
                    now,
                ),
            )
            return next_status

    def get_recent_signal_candidates(self, limit: int = 10) -> list[dict]:
        if not 1 <= limit <= 100:
            raise ValueError("Signal candidate history limit must be between 1 and 100")
        with self.session() as connection:
            rows = connection.execute(
                """
                SELECT c.*, (
                    SELECT COUNT(*) FROM signal_candidate_events e
                    WHERE e.candidate_id = c.id
                ) AS event_count
                FROM signal_candidates c
                ORDER BY c.id DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_open_signal_candidates(self, limit: int = 100) -> list[dict]:
        if not 1 <= limit <= 500:
            raise ValueError("Open signal candidate limit must be between 1 and 500")
        with self.session() as connection:
            rows = connection.execute(
                """
                SELECT * FROM signal_candidates
                WHERE status IN ('CANDIDATE_NOT_LIVE', 'PAPER_ENTRY_TOUCHED')
                ORDER BY COALESCE(last_checked_at, created_at) ASC, id ASC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def mark_signal_candidates_checked(
        self, candidate_ids: list[int], checked_at: str | None = None
    ) -> int:
        """Advance monitor rotation without modifying immutable signal decisions."""
        if not isinstance(candidate_ids, list):
            raise ValueError("Candidate IDs must be a list")
        ids = sorted({int(item) for item in candidate_ids})
        if not ids:
            return 0
        if any(item <= 0 for item in ids):
            raise ValueError("Candidate IDs must be positive")
        timestamp = checked_at or _utc_now().isoformat()
        if not isinstance(timestamp, str) or not timestamp:
            raise ValueError("Check timestamp is required")
        placeholders = ",".join("?" for _ in ids)
        with self.session() as connection:
            cursor = connection.execute(
                f"""
                UPDATE signal_candidates
                SET last_checked_at = ?
                WHERE id IN ({placeholders})
                  AND status IN ('CANDIDATE_NOT_LIVE', 'PAPER_ENTRY_TOUCHED')
                """,
                [timestamp, *ids],
            )
        return cursor.rowcount

    def get_signal_candidate_events(self, candidate_id: int) -> list[dict]:
        with self.session() as connection:
            rows = connection.execute(
                """
                SELECT id, candidate_id, event_type, details_json, created_at
                FROM signal_candidate_events
                WHERE candidate_id = ? ORDER BY id
                """,
                (candidate_id,),
            ).fetchall()
        events = [dict(row) for row in rows]
        for event in events:
            event["details"] = json.loads(event.pop("details_json"))
        return events

    def get_paper_performance(self) -> dict:
        """Summarize resolved paper outcomes in risk units, excluding ambiguity."""
        with self.session() as connection:
            rows = connection.execute(
                """
                SELECT c.*, e.created_at AS resolved_at
                FROM signal_candidates c
                JOIN signal_candidate_events e
                  ON e.id = (
                    SELECT MAX(e2.id) FROM signal_candidate_events e2
                    WHERE e2.candidate_id = c.id
                      AND e2.event_type IN (
                        'PAPER_TP_HIT', 'PAPER_SL_HIT', 'PAPER_AMBIGUOUS'
                      )
                  )
                WHERE c.status IN (
                    'PAPER_TP_HIT', 'PAPER_SL_HIT', 'PAPER_AMBIGUOUS'
                )
                ORDER BY e.created_at ASC, c.id ASC
                """
            ).fetchall()
            open_counts = connection.execute(
                """
                SELECT status, COUNT(*) AS count
                FROM signal_candidates
                WHERE status IN ('CANDIDATE_NOT_LIVE', 'PAPER_ENTRY_TOUCHED')
                GROUP BY status
                """
            ).fetchall()

        resolved = []
        ambiguous = 0
        by_symbol = {}
        equity_r = 0.0
        peak_r = 0.0
        max_drawdown_r = 0.0
        for raw in rows:
            row = dict(raw)
            status = row["status"]
            if status == "PAPER_AMBIGUOUS":
                ambiguous += 1
                continue
            if status == "PAPER_TP_HIT":
                risk = (
                    row["entry"] - row["stop_loss"]
                    if row["side"] == "LONG"
                    else row["stop_loss"] - row["entry"]
                )
                reward = (
                    row["take_profit"] - row["entry"]
                    if row["side"] == "LONG"
                    else row["entry"] - row["take_profit"]
                )
                if risk <= 0 or reward <= 0:
                    continue
                result_r = reward / risk
            else:
                result_r = -1.0
            resolved.append(result_r)
            equity_r += result_r
            peak_r = max(peak_r, equity_r)
            max_drawdown_r = max(max_drawdown_r, peak_r - equity_r)
            symbol = row["symbol"]
            bucket = by_symbol.setdefault(
                symbol, {"wins": 0, "losses": 0, "net_r": 0.0, "trades": 0}
            )
            bucket["trades"] += 1
            bucket["net_r"] += result_r
            if result_r > 0:
                bucket["wins"] += 1
            else:
                bucket["losses"] += 1

        wins = sum(1 for value in resolved if value > 0)
        losses = sum(1 for value in resolved if value < 0)
        gross_profit = sum(value for value in resolved if value > 0)
        gross_loss = abs(sum(value for value in resolved if value < 0))
        open_by_status = {row["status"]: row["count"] for row in open_counts}
        return {
            "resolved": len(resolved),
            "wins": wins,
            "losses": losses,
            "ambiguous": ambiguous,
            "pending_entry": open_by_status.get("CANDIDATE_NOT_LIVE", 0),
            "paper_open": open_by_status.get("PAPER_ENTRY_TOUCHED", 0),
            "win_rate_pct": (wins / len(resolved) * 100) if resolved else None,
            "profit_factor": (gross_profit / gross_loss) if gross_loss else None,
            "net_r": sum(resolved),
            "average_r": (sum(resolved) / len(resolved)) if resolved else None,
            "max_drawdown_r": max_drawdown_r,
            "by_symbol": by_symbol,
            "accounting": "R-multiple before fees, funding and slippage; not USDT PnL",
        }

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
