import sqlite3
from datetime import datetime, timedelta

import pytest

from adnani.database import Database, _utc_now


def test_user_access_and_subscription_are_persistent(tmp_path):
    db = Database(tmp_path / "test.sqlite3")
    db.initialize()
    db.register_seen_user(111, "trader", "Test")
    assert not db.is_active_subscriber(111)

    db.set_user_access(900, 111, active=True)
    assert not db.is_active_subscriber(111)
    db.set_user_access(900, 111, subscribed=True)
    assert db.is_active_subscriber(111)

    reopened = Database(tmp_path / "test.sqlite3")
    assert reopened.is_active_subscriber(111)
    reopened.set_user_access(900, 111, active=False)
    assert not reopened.is_active_subscriber(111)


def test_subscription_expiry_is_enforced(tmp_path):
    db = Database(tmp_path / "expiry.sqlite3")
    db.initialize()
    db.set_user_access(900, 222, active=True)
    db.set_user_access(900, 222, subscribed=True, subscription_days=1)
    assert db.is_active_subscriber(222)

    expired = (_utc_now() - timedelta(days=1)).isoformat()
    with db.session() as connection:
        connection.execute(
            "UPDATE users SET subscription_expires_at = ? WHERE telegram_id = ?",
            (expired, 222),
        )
    assert not db.is_active_subscriber(222)


def test_audit_log_records_admin_changes(tmp_path):
    db = Database(tmp_path / "audit.sqlite3")
    db.initialize()
    db.set_user_access(900, 222, active=True)
    with db.session() as connection:
        row = connection.execute("SELECT * FROM audit_events").fetchone()
    assert row["actor_telegram_id"] == 900
    assert row["target_telegram_id"] == 222
    assert row["action"] == "user_access_updated"


def test_existing_user_table_gets_subscription_expiry_migration(tmp_path):
    path = tmp_path / "legacy.sqlite3"
    connection = sqlite3.connect(path)
    connection.execute("""
        CREATE TABLE users (
            telegram_id INTEGER PRIMARY KEY,
            username TEXT NOT NULL DEFAULT '',
            first_name TEXT NOT NULL DEFAULT '',
            active INTEGER NOT NULL DEFAULT 0,
            subscribed INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    connection.commit()
    connection.close()

    db = Database(path)
    db.initialize()
    with db.session() as connection:
        columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(users)")
        }
    assert "subscription_expires_at" in columns


def test_cannot_subscribe_inactive_user(tmp_path):
    db = Database(tmp_path / "inactive.sqlite3")
    db.initialize()
    with pytest.raises(ValueError, match="inactive"):
        db.set_user_access(900, 333, subscribed=True, subscription_days=30)


def test_subscription_defaults_to_thirty_days(tmp_path):
    db = Database(tmp_path / "default-duration.sqlite3")
    db.initialize()
    db.set_user_access(900, 444, active=True)
    before = _utc_now()
    db.set_user_access(900, 444, subscribed=True)
    expiry = datetime.fromisoformat(db.get_user(444)["subscription_expires_at"])
    remaining = expiry - before
    assert timedelta(days=29, hours=23) < remaining <= timedelta(days=30, seconds=1)


def test_scan_runs_are_persisted_with_summary_and_payload(tmp_path):
    db = Database(tmp_path / "scans.sqlite3")
    db.initialize()
    first_id = db.save_scan_run({
        "status": "COMPLETED",
        "scanned": 3,
        "watchlist": [
            {"symbol": "XBTUSDTM", "status": "WATCH_LONG"},
            {"symbol": "ETHUSDTM", "status": "NO_CONFLUENCE"},
        ],
        "unavailable": [{"symbol": "SOLUSDTM"}],
    })
    second_id = db.save_scan_run({
        "status": "COMPLETED",
        "scanned": 1,
        "watchlist": [],
        "unavailable": [],
    })
    assert second_id > first_id
    latest = db.get_latest_scan()
    assert latest["id"] == second_id
    assert latest["payload"]["scanned"] == 1
    history = db.get_recent_scans(2)
    assert [item["id"] for item in history] == [second_id, first_id]
    assert history[1]["watch_count"] == 1
    assert history[1]["unavailable_count"] == 1


def test_scan_history_rejects_invalid_limit(tmp_path):
    db = Database(tmp_path / "scan-limit.sqlite3")
    db.initialize()
    with pytest.raises(ValueError):
        db.get_recent_scans(0)


def test_backtest_runs_are_persisted_and_listed(tmp_path):
    db = Database(tmp_path / "backtests.sqlite3")
    db.initialize()
    first = db.save_backtest_run({
        "symbol": "XBTUSDTM",
        "status": "INSUFFICIENT_SAMPLE",
        "trades": 12,
        "net_return_pct": 1.25,
    })
    second = db.save_backtest_run({
        "symbol": "ETHUSDTM",
        "status": "INSUFFICIENT_SAMPLE",
        "trades": 8,
        "net_return_pct": -0.5,
    })
    assert second > first
    history = db.get_recent_backtests(2)
    assert [item["symbol"] for item in history] == ["ETHUSDTM", "XBTUSDTM"]
    assert history[0]["net_return_pct"] == -0.5

def test_scanner_notification_state_persists_until_delivery(tmp_path):
    db = Database(tmp_path / "notification-state.sqlite3")
    db.initialize()
    assert db.get_scanner_notification_state() == {}
    watch = {"XBTUSDTM": "WATCH_LONG", "ETHUSDTM": "WATCH_SHORT"}
    db.set_scanner_notification_state(watch)
    assert db.get_scanner_notification_state() == watch
    db.set_scanner_notification_state({})
    assert db.get_scanner_notification_state() == {}


def test_scanner_notification_state_rejects_invalid_status(tmp_path):
    db = Database(tmp_path / "notification-invalid.sqlite3")
    db.initialize()
    with pytest.raises(ValueError):
        db.set_scanner_notification_state({"XBTUSDTM": "NO_CONFLUENCE"})

def test_runtime_scan_settings_use_defaults_and_persist_updates(tmp_path):
    db = Database(tmp_path / "runtime-settings.sqlite3")
    db.initialize()
    assert db.get_runtime_setting("scan_interval_seconds", 300) == 300
    assert db.get_runtime_setting("scan_max_symbols", 15) == 15
    db.set_runtime_setting("scan_interval_seconds", 600)
    db.set_runtime_setting("scan_max_symbols", 25)
    assert db.get_runtime_setting("scan_interval_seconds", 300) == 600
    assert db.get_runtime_setting("scan_max_symbols", 15) == 25


def test_runtime_scan_settings_enforce_safe_bounds(tmp_path):
    db = Database(tmp_path / "runtime-bounds.sqlite3")
    db.initialize()
    with pytest.raises(ValueError):
        db.set_runtime_setting("scan_interval_seconds", 10)
    with pytest.raises(ValueError):
        db.set_runtime_setting("scan_max_symbols", 100)
    with pytest.raises(ValueError):
        db.set_runtime_setting("risk_per_trade_percent", 10)


def _research_scan(entry=100.0, stop=95.0, target=109.0):
    return {
        "status": "COMPLETED",
        "scanned": 1,
        "watchlist": [{
            "symbol": "XBTUSDTM",
            "status": "WATCH_LONG",
            "research_candidate": {
                "status": "CANDIDATE_NOT_LIVE",
                "symbol": "XBTUSDTM",
                "timeframe": "15m",
                "side": "LONG",
                "entry": entry,
                "stop_loss": stop,
                "take_profit": target,
                "risk_reward": 1.8,
                "trigger": "BULLISH_BOS",
            },
        }],
        "unavailable": [],
    }


def test_scan_persists_candidate_once_and_appends_issued_event(tmp_path):
    db = Database(tmp_path / "signal-ledger.sqlite3")
    db.initialize()
    first_scan = db.save_scan_run(_research_scan())
    second_scan = db.save_scan_run(_research_scan())

    candidates = db.get_recent_signal_candidates()
    assert len(candidates) == 1
    assert candidates[0]["source_scan_id"] == first_scan
    assert candidates[0]["status"] == "CANDIDATE_NOT_LIVE"
    assert candidates[0]["event_count"] == 1
    events = db.get_signal_candidate_events(candidates[0]["id"])
    assert [event["event_type"] for event in events] == ["ISSUED"]
    assert events[0]["details"]["source_scan_id"] == first_scan
    assert second_scan > first_scan


def test_signal_decision_levels_and_event_history_are_immutable(tmp_path):
    db = Database(tmp_path / "signal-immutable.sqlite3")
    db.initialize()
    db.save_scan_run(_research_scan())
    candidate = db.get_recent_signal_candidates()[0]

    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        with db.session() as connection:
            connection.execute(
                "UPDATE signal_candidates SET entry = 101 WHERE id = ?",
                (candidate["id"],),
            )
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        with db.session() as connection:
            connection.execute(
                "UPDATE signal_candidate_events SET event_type = 'EDITED' WHERE candidate_id = ?",
                (candidate["id"],),
            )
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        with db.session() as connection:
            connection.execute(
                "DELETE FROM signal_candidate_events WHERE candidate_id = ?",
                (candidate["id"],),
            )
    with pytest.raises(sqlite3.IntegrityError, match="cannot be deleted"):
        with db.session() as connection:
            connection.execute(
                "DELETE FROM signal_candidates WHERE id = ?",
                (candidate["id"],),
            )


def test_invalid_or_non_live_candidates_are_not_recorded(tmp_path):
    db = Database(tmp_path / "signal-invalid.sqlite3")
    db.initialize()
    invalid = _research_scan(entry=95.0, stop=100.0, target=110.0)
    db.save_scan_run(invalid)
    assert db.get_recent_signal_candidates() == []


def test_paper_candidate_requires_entry_touch_and_records_take_profit(tmp_path):
    db = Database(tmp_path / "paper-lifecycle.sqlite3")
    db.initialize()
    db.save_scan_run(_research_scan())
    candidate = db.get_recent_signal_candidates()[0]

    assert db.record_candidate_entry_touch("XBTUSDTM", 99.0) == 0
    assert db.get_recent_signal_candidates()[0]["status"] == "CANDIDATE_NOT_LIVE"
    assert db.record_candidate_entry_touch("XBTUSDTM", 100.0) == 1
    assert db.get_recent_signal_candidates()[0]["status"] == "PAPER_ENTRY_TOUCHED"

    candle_time = int((_utc_now() + timedelta(minutes=30)).timestamp() * 1000)
    status = db.evaluate_paper_candidate_candle(
        candidate["id"],
        {"timestamp": candle_time, "high": 110.0, "low": 101.0},
    )
    assert status == "PAPER_TP_HIT"
    events = db.get_signal_candidate_events(candidate["id"])
    assert [event["event_type"] for event in events] == [
        "ISSUED", "PAPER_ENTRY_TOUCHED", "PAPER_TP_HIT"
    ]


def test_paper_candidate_marks_same_candle_stop_and_target_as_ambiguous(tmp_path):
    db = Database(tmp_path / "paper-ambiguous.sqlite3")
    db.initialize()
    db.save_scan_run(_research_scan())
    candidate = db.get_recent_signal_candidates()[0]
    db.record_candidate_entry_touch("XBTUSDTM", 100.0)

    candle_time = int((_utc_now() + timedelta(minutes=30)).timestamp() * 1000)
    status = db.evaluate_paper_candidate_candle(
        candidate["id"],
        {"timestamp": candle_time, "high": 110.0, "low": 94.0},
    )
    assert status == "PAPER_AMBIGUOUS"
    assert db.evaluate_paper_candidate_candle(
        candidate["id"],
        {"timestamp": candle_time + 900_000, "high": 111.0, "low": 93.0},
    ) == "PAPER_AMBIGUOUS"


def test_paper_candidate_ignores_candle_that_started_before_entry(tmp_path):
    db = Database(tmp_path / "paper-candle-order.sqlite3")
    db.initialize()
    db.save_scan_run(_research_scan())
    candidate = db.get_recent_signal_candidates()[0]
    db.record_candidate_entry_touch("XBTUSDTM", 100.0)

    candle_time = int((_utc_now() - timedelta(minutes=5)).timestamp() * 1000)
    status = db.evaluate_paper_candidate_candle(
        candidate["id"],
        {"timestamp": candle_time, "high": 111.0, "low": 94.0},
    )
    assert status == "PAPER_ENTRY_TOUCHED"


def test_short_paper_candidate_records_stop_loss(tmp_path):
    db = Database(tmp_path / "paper-short.sqlite3")
    db.initialize()
    scan = _research_scan(entry=100.0, stop=105.0, target=91.0)
    candidate_data = scan["watchlist"][0]["research_candidate"]
    candidate_data["side"] = "SHORT"
    db.save_scan_run(scan)
    candidate = db.get_recent_signal_candidates()[0]

    assert db.record_candidate_entry_touch("XBTUSDTM", 99.5) == 1
    candle_time = int((_utc_now() + timedelta(minutes=30)).timestamp() * 1000)
    status = db.evaluate_paper_candidate_candle(
        candidate["id"],
        {"timestamp": candle_time, "high": 106.0, "low": 98.0},
    )
    assert status == "PAPER_SL_HIT"


def test_entry_observation_beyond_target_is_ambiguous_not_a_fake_win(tmp_path):
    db = Database(tmp_path / "paper-entry-gap.sqlite3")
    db.initialize()
    db.save_scan_run(_research_scan())
    candidate = db.get_recent_signal_candidates()[0]

    assert db.record_candidate_entry_touch("XBTUSDTM", 110.0) == 1
    saved = db.get_recent_signal_candidates()[0]
    assert saved["status"] == "PAPER_AMBIGUOUS"
    events = db.get_signal_candidate_events(candidate["id"])
    assert events[-1]["event_type"] == "PAPER_AMBIGUOUS"
    assert events[-1]["details"]["reason"] == (
        "entry_and_target_crossed_in_same_observation"
    )


def test_paper_status_cannot_skip_entry_or_reverse_terminal_state(tmp_path):
    db = Database(tmp_path / "paper-status-flow.sqlite3")
    db.initialize()
    db.save_scan_run(_research_scan())
    candidate = db.get_recent_signal_candidates()[0]

    with pytest.raises(sqlite3.IntegrityError, match="invalid paper candidate status"):
        with db.session() as connection:
            connection.execute(
                "UPDATE signal_candidates SET status = 'PAPER_TP_HIT' WHERE id = ?",
                (candidate["id"],),
            )

    db.record_candidate_entry_touch("XBTUSDTM", 100.0)
    candle_time = int((_utc_now() + timedelta(minutes=30)).timestamp() * 1000)
    db.evaluate_paper_candidate_candle(
        candidate["id"],
        {"timestamp": candle_time, "high": 110.0, "low": 101.0},
    )
    with pytest.raises(sqlite3.IntegrityError, match="invalid paper candidate status"):
        with db.session() as connection:
            connection.execute(
                "UPDATE signal_candidates SET status = 'PAPER_ENTRY_TOUCHED' WHERE id = ?",
                (candidate["id"],),
            )


def test_open_candidate_monitor_rotation_prevents_old_pending_rows_from_starving_newer_rows(tmp_path):
    db = Database(tmp_path / "candidate-rotation.sqlite3")
    db.initialize()
    scan = _research_scan()
    base = scan["watchlist"][0]
    extra = []
    for index, symbol in enumerate(("ETHUSDTM", "SOLUSDTM"), start=1):
        item = {
            **base,
            "symbol": symbol,
            "research_candidate": {
                **base["research_candidate"],
                "symbol": symbol,
                "entry": 100.0 + index,
                "stop_loss": 95.0 + index,
                "take_profit": 109.0 + index,
            },
        }
        extra.append(item)
    scan["watchlist"].extend(extra)
    db.save_scan_run(scan)

    first_batch = db.get_open_signal_candidates(limit=2)
    assert [item["symbol"] for item in first_batch] == ["XBTUSDTM", "ETHUSDTM"]
    checked_at = (_utc_now() + timedelta(seconds=1)).isoformat()
    assert db.mark_signal_candidates_checked(
        [item["id"] for item in first_batch], checked_at=checked_at
    ) == 2

    next_batch = db.get_open_signal_candidates(limit=2)
    assert "SOLUSDTM" in [item["symbol"] for item in next_batch]
    assert len({item["id"] for item in next_batch}) == 2


def test_monitor_rotation_column_is_added_to_existing_candidate_table(tmp_path):
    path = tmp_path / "candidate-rotation-legacy.sqlite3"
    connection = sqlite3.connect(path)
    connection.execute("""
        CREATE TABLE signal_candidates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fingerprint TEXT NOT NULL UNIQUE,
            source_scan_id INTEGER NOT NULL,
            symbol TEXT NOT NULL,
            timeframe TEXT NOT NULL,
            side TEXT NOT NULL,
            entry REAL NOT NULL,
            stop_loss REAL NOT NULL,
            take_profit REAL NOT NULL,
            risk_reward REAL NOT NULL,
            trigger TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'CANDIDATE_NOT_LIVE',
            entry_touched_at TEXT,
            last_evaluated_candle_at INTEGER,
            created_at TEXT NOT NULL
        )
    """)
    connection.commit()
    connection.close()

    db = Database(path)
    db.initialize()
    with db.session() as connection:
        columns = {
            row["name"] for row in connection.execute(
                "PRAGMA table_info(signal_candidates)"
            )
        }
    assert "last_checked_at" in columns


def test_paper_performance_uses_only_resolved_outcomes_and_reports_r_units(tmp_path):
    db = Database(tmp_path / "paper-performance.sqlite3")
    db.initialize()
    scan = _research_scan()
    first = scan["watchlist"][0]
    for index, symbol in enumerate(("ETHUSDTM", "SOLUSDTM"), start=1):
        scan["watchlist"].append({
            **first,
            "symbol": symbol,
            "research_candidate": {
                **first["research_candidate"],
                "symbol": symbol,
                "entry": 100.0,
                "stop_loss": 95.0,
                "take_profit": 109.0,
            },
        })
    db.save_scan_run(scan)

    entered_at = (_utc_now() - timedelta(minutes=2)).isoformat()
    for symbol, mark_price in (
        ("XBTUSDTM", 100.0),
        ("ETHUSDTM", 101.0),
        ("SOLUSDTM", 102.0),
    ):
        assert db.record_candidate_entry_touch(
            symbol, mark_price, observed_at=entered_at
        ) == 1

    candle_time = int((_utc_now() + timedelta(minutes=1)).timestamp() * 1000)
    candidates = {item["symbol"]: item for item in db.get_recent_signal_candidates(10)}
    db.evaluate_paper_candidate_candle(
        candidates["XBTUSDTM"]["id"],
        {"timestamp": candle_time, "high": 110.0, "low": 101.0},
    )
    db.evaluate_paper_candidate_candle(
        candidates["ETHUSDTM"]["id"],
        {"timestamp": candle_time, "high": 104.0, "low": 94.0},
    )
    db.evaluate_paper_candidate_candle(
        candidates["SOLUSDTM"]["id"],
        {"timestamp": candle_time, "high": 110.0, "low": 94.0},
    )

    report = db.get_paper_performance()
    assert report["resolved"] == 2
    assert report["wins"] == 1
    assert report["losses"] == 1
    assert report["ambiguous"] == 1
    assert report["win_rate_pct"] == pytest.approx(50.0)
    assert report["profit_factor"] == pytest.approx(1.8)
    assert report["net_r"] == pytest.approx(0.8)
    assert report["average_r"] == pytest.approx(0.4)
    assert report["max_drawdown_r"] == pytest.approx(1.0)
    assert report["accounting"].startswith("R-multiple")
