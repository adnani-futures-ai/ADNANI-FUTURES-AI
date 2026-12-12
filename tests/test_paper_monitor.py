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
                "risk_reward": 1.8,
                "trigger": "BULLISH_BOS",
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
