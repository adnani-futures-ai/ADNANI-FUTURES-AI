import math

import pytest

from adnani.services.scanner import MarketScanner


class FakeProvider:
    def __init__(self):
        self.calls = []

    async def active_contracts(self):
        return [
            {"symbol": "XBTUSDTM", "turnoverOf24h": "900"},
            {"symbol": "ETHUSDTM", "turnoverOf24h": "500"},
            {"symbol": "LOWUSDTM", "turnoverOf24h": "10"},
            {"symbol": "ZEROUSDTM", "turnoverOf24h": "0"},
        ]

    async def candles(self, symbol, timeframe, limit):
        self.calls.append((symbol, timeframe, limit))
        interval_ms = {"4h": 14_400_000, "1h": 3_600_000, "15m": 900_000}[timeframe]
        rows = []
        for index in range(limit):
            close = 100 + 0.25 * index + 2 * math.sin(index * math.pi / 6)
            rows.append({
                "timestamp": 1_700_000_000_000 + index * interval_ms,
                "open": close,
                "high": close + 0.3,
                "low": close - 0.3,
                "close": close,
            })
        return rows


@pytest.mark.asyncio
async def test_scanner_ranks_liquid_contracts_and_uses_structure():
    provider = FakeProvider()
    scanner = MarketScanner(provider=provider, concurrency=2)
    result = await scanner.scan(limit=2)
    assert result["scanned"] == 2
    assert {item["symbol"] for item in result["watchlist"]} == {"XBTUSDTM", "ETHUSDTM"}
    assert all(item["status"] == "WATCH_LONG" for item in result["watchlist"])
    assert all("structure" in item for item in result["watchlist"])
    assert all("smart_money" in item for item in result["watchlist"])
    assert all(0 <= item["smart_money_aligned_timeframes"] <= 3 for item in result["watchlist"])
    assert {call[2] for call in provider.calls} == {150}
    assert all(
        item["smart_money"][timeframe]["wavetrend"]["wt1"] is not None
        for item in result["watchlist"]
        for timeframe in ("4h", "1h", "15m")
    )
    assert len(provider.calls) == 6


@pytest.mark.asyncio
async def test_scanner_rejects_invalid_limit():
    scanner = MarketScanner(provider=FakeProvider())
    with pytest.raises(ValueError):
        await scanner.scan(limit=0)


@pytest.mark.asyncio
async def test_scanner_marks_missing_timeframe_as_unavailable():
    class BrokenProvider(FakeProvider):
        async def candles(self, symbol, timeframe, limit):
            if timeframe == "1h":
                raise RuntimeError("upstream failure")
            return await super().candles(symbol, timeframe, limit)

    scanner = MarketScanner(provider=BrokenProvider())
    result = await scanner.scan(limit=1)
    assert result["unavailable"][0]["symbol"] == "XBTUSDTM"
    assert not result["watchlist"]


@pytest.mark.asyncio
async def test_scanner_rejects_missing_candle_intervals():
    class GappedProvider(FakeProvider):
        async def candles(self, symbol, timeframe, limit):
            rows = await super().candles(symbol, timeframe, limit)
            if timeframe == "15m":
                rows.pop(40)
            return rows

    scanner = MarketScanner(provider=GappedProvider())
    result = await scanner.scan(limit=1)
    assert result["status"] == "COMPLETED_WITH_GAPS"
    assert not result["watchlist"]
    assert result["unavailable"][0]["status"] == "DATA_UNAVAILABLE"
    assert "ValueError" in result["unavailable"][0]["errors"][0]


def test_scanner_rejects_non_positive_concurrency():
    with pytest.raises(ValueError):
        MarketScanner(provider=FakeProvider(), concurrency=0)


@pytest.mark.asyncio
async def test_scanner_exposes_candidate_only_after_three_timeframe_alignment_and_15m_trigger():
    class BreakoutProvider(FakeProvider):
        async def candles(self, symbol, timeframe, limit):
            rows = await super().candles(symbol, timeframe, limit)
            if timeframe == "15m":
                previous_high = max(row["high"] for row in rows[:-3])
                rows[-1]["close"] = previous_high + 2
                rows[-1]["open"] = previous_high + 1
                rows[-1]["high"] = previous_high + 2.5
                rows[-1]["low"] = previous_high + 0.5
            return rows

    result = await MarketScanner(provider=BreakoutProvider()).scan(limit=1)
    item = result["watchlist"][0]
    assert item["trend"] == {"4h": "BULLISH", "1h": "BULLISH", "15m": "BULLISH"}
    assert item["research_candidate"]["status"] == "CANDIDATE_NOT_LIVE"
    assert item["research_candidate"]["side"] == "LONG"
    assert item["research_candidate"]["stop_loss"] < item["research_candidate"]["entry"]
    assert item["research_candidate"]["entry"] < item["research_candidate"]["take_profit"]
    assert result["research_candidate_count"] == 1
    assert "smart_money_confirmation" in item["research_candidate"]
    assert item["research_candidate"]["take_profit_1"] < item["research_candidate"]["take_profit_2"]


@pytest.mark.asyncio
async def test_scanner_does_not_create_candidate_when_higher_timeframes_disagree():
    class MixedProvider(FakeProvider):
        async def candles(self, symbol, timeframe, limit):
            rows = await super().candles(symbol, timeframe, limit)
            if timeframe == "4h":
                rows = []
                for index in range(limit):
                    close = 130 - 0.25 * index + 2 * math.sin(index * math.pi / 6)
                    rows.append({
                        "timestamp": 1_700_000_000_000 + index * 14_400_000,
                        "open": close, "high": close + 0.3,
                        "low": close - 0.3, "close": close,
                    })
            return rows

    result = await MarketScanner(provider=MixedProvider()).scan(limit=1)
    assert result["watchlist"][0]["research_candidate"] is None
    assert "smart_money" in result["watchlist"][0]
    assert result["research_candidate_count"] == 0



@pytest.mark.asyncio
async def test_smart_money_failure_does_not_break_structure_scan(monkeypatch):
    def unavailable(_candles):
        raise RuntimeError("unexpected indicator runtime failure")

    monkeypatch.setattr("adnani.services.scanner.analyze_smart_money", unavailable)
    result = await MarketScanner(provider=FakeProvider()).scan(limit=1)
    item = result["watchlist"][0]
    assert item["status"] == "WATCH_LONG"
    assert item["smart_money_aligned_timeframes"] == 0
    assert all(
        item["smart_money"][timeframe]["calibration"] == "UNAVAILABLE"
        for timeframe in ("4h", "1h", "15m")
    )



@pytest.mark.asyncio
async def test_scanner_exposes_choch_diagnostics_without_changing_candidate_gate():
    result = await MarketScanner(provider=FakeProvider()).scan(limit=1)
    item = result["watchlist"][0]
    assert set(item["structure"]["15m"]) >= {
        "bullish_choch", "bearish_choch",
    }
    assert item["research_candidate"] is None or (
        item["research_candidate"]["status"] == "CANDIDATE_NOT_LIVE"
    )
