from datetime import timedelta

import pytest

from adnani.database import Database, _utc_now
from adnani.services.paper_monitor import PaperTradeMonitor


class FakePaperProvider:
    def __init__(self, mark_price=100.0, candles=None):
        self.price = mark_price
        self.rows = candles or []
        self.mark_calls = []
        self.candle_calls = []

    async def mark_price(self, symbol):
        self.mark_calls.append(symbol)
        return {"symbol": symbol, "mark_price": self.price}

    async def candles(self, symbol, timeframe, limit):
        self.candle_calls.append((symbol, timeframe, limit))
        return self.rows


def _scan():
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
                "entry": 100.0,
                "stop_loss": 95.0,
                "take_profit": 109.0,
                "take_profit_1": 105.0,
                "take_profit_2": 110.0,
                "take_profit_3": 115.0,
                "risk_reward": 1.8,
                "trigger": "BULLISH_BOS",
            },
            "smart_money": {
                "15m": {
                    "calibration": "UNVALIDATED_INDICATOR_CONFLUENCE",
                    "trailing_stop_reference": {
                        "price": 104.0,
                        "status": "DIAGNOSTIC_ONLY_NOT_AN_ACTIVE_EXIT",
                    },
                }
            },
        }],
        "unavailable": [],
    }


@pytest.mark.asyncio
async def test_monitor_marks_entry_and_never_submits_orders(tmp_path):
    db = Database(tmp_path / "paper-monitor.sqlite3")
    db.initialize()
    db.save_scan_run(_scan())
    provider = FakePaperProvider(mark_price=101.0)
    result = await PaperTradeMonitor(db, provider).run_once()

    assert result["paper_entry_touches"] == 1
    assert result["orders_submitted"] == 0
    assert provider.mark_calls == ["XBTUSDTM"]
    assert db.get_recent_signal_candidates()[0]["status"] == "PAPER_ENTRY_TOUCHED"


@pytest.mark.asyncio
async def test_monitor_evaluates_completed_candles_after_entry(tmp_path):
    db = Database(tmp_path / "paper-monitor-exit.sqlite3")
    db.initialize()
    db.save_scan_run(_scan())
    candidate = db.get_recent_signal_candidates()[0]
    entered_at = (_utc_now() - timedelta(minutes=30)).isoformat()
    db.record_candidate_entry_touch("XBTUSDTM", 100.0, observed_at=entered_at)
    candle_timestamp = int(_utc_now().timestamp() * 1000)
    provider = FakePaperProvider(candles=[{
        "timestamp": candle_timestamp, "high": 110.0, "low": 101.0
    }])

    result = await PaperTradeMonitor(db, provider).run_once()
    assert result["paper_take_or_stop_outcomes"] == 1
    assert result["orders_submitted"] == 0
    assert provider.candle_calls == [("XBTUSDTM", "15m", 80)]
    assert db.get_recent_signal_candidates()[0]["status"] == "PAPER_TP_HIT"


@pytest.mark.asyncio
async def test_monitor_rotates_candidate_after_temporary_candle_fetch_failure(tmp_path):
    class UnavailableCandlesProvider(FakePaperProvider):
        async def candles(self, symbol, timeframe, limit):
            raise RuntimeError("temporary KuCoin candle outage")

    db = Database(tmp_path / "paper-monitor-rotation.sqlite3")
    db.initialize()
    db.save_scan_run(_scan())
    entered_at = (_utc_now() - timedelta(minutes=30)).isoformat()
    db.record_candidate_entry_touch("XBTUSDTM", 100.0, observed_at=entered_at)

    result = await PaperTradeMonitor(
        db, UnavailableCandlesProvider()
    ).run_once()

    candidate = db.get_recent_signal_candidates()[0]
    assert result["unavailable"][0]["reason"] == "RuntimeError"
    assert candidate["status"] == "PAPER_ENTRY_TOUCHED"
    assert candidate["last_checked_at"] is not None
    assert result["orders_submitted"] == 0


@pytest.mark.asyncio
async def test_smart_money_diagnostics_persist_without_changing_paper_exit_levels(tmp_path):
    db = Database(tmp_path / "paper-smart-money-compatibility.sqlite3")
    db.initialize()
    db.save_scan_run(_scan())

    saved_scan = db.get_latest_scan()
    saved_item = saved_scan["payload"]["watchlist"][0]
    candidate = db.get_recent_signal_candidates()[0]

    assert saved_item["smart_money"]["15m"]["trailing_stop_reference"]["status"] == (
        "DIAGNOSTIC_ONLY_NOT_AN_ACTIVE_EXIT"
    )
    assert candidate["take_profit"] == 109.0
    assert candidate["risk_reward"] == 1.8

    entered_at = (_utc_now() - timedelta(minutes=30)).isoformat()
    db.record_candidate_entry_touch("XBTUSDTM", 100.0, observed_at=entered_at)
    provider = FakePaperProvider(candles=[{
        "timestamp": int(_utc_now().timestamp() * 1000),
        "high": 106.0,
        "low": 101.0,
    }])

    result = await PaperTradeMonitor(db, provider).run_once()

    # TP1 and the diagnostic trailing-stop reference are not active exits.
    assert result["paper_take_or_stop_outcomes"] == 0
    assert db.get_recent_signal_candidates()[0]["status"] == "PAPER_ENTRY_TOUCHED"
    assert result["orders_submitted"] == 0
