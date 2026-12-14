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
        for index in range(80):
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
async def test_disabled_higher_timeframe_filter_does_not_block_aligned_lower_timeframes():
    class DivergentProvider(FakeProvider):
        async def candles(self, symbol, timeframe, limit):
            if timeframe != "4h":
                return await super().candles(symbol, timeframe, limit)
            interval_ms = 14_400_000
            rows = []
            for index in range(80):
                close = 100 - 0.25 * index + 2 * math.sin(index * math.pi / 6)
                rows.append({
                    "timestamp": 1_700_000_000_000 + index * interval_ms,
                    "open": close,
                    "high": close + 0.3,
                    "low": close - 0.3,
                    "close": close,
                })
            return rows

    scanner = MarketScanner(
        provider=DivergentProvider(),
        filters={"trend_4h": False, "trend_1h": True, "trend_15m": True},
    )
    result = await scanner.scan(limit=1)
    assert result["watchlist"][0]["status"] == "WATCH_LONG"
    assert result["watchlist"][0]["aligned_timeframes"] == 2
    assert result["active_filters"]["trend_4h"] is False
    assert all(call[1] != "4h" for call in provider.calls)


def test_scanner_requires_at_least_one_trend_filter():
    with pytest.raises(ValueError, match="At least one timeframe"):
        MarketScanner(filters={
            "trend_4h": False, "trend_1h": False, "trend_15m": False,
        })


def test_bos_filter_requires_directional_break_of_structure():
    scanner = MarketScanner(filters={"bos": True})
    base = {
        "4h": {"trend": "BULLISH"},
        "1h": {"trend": "BULLISH"},
        "15m": {
            "trend": "BULLISH", "bullish_bos": False, "bearish_bos": False,
            "bullish_liquidity_sweep": False, "bearish_liquidity_sweep": False,
        },
    }
    assert scanner._classify(base)[0] == "NO_CONFLUENCE"
    base["15m"]["bullish_bos"] = True
    assert scanner._classify(base)[0] == "WATCH_LONG"


def test_sweep_filter_requires_directional_liquidity_sweep():
    scanner = MarketScanner(filters={"liquidity_sweep": True})
    base = {
        "4h": {"trend": "BEARISH"},
        "1h": {"trend": "BEARISH"},
        "15m": {
            "trend": "BEARISH", "bullish_bos": False, "bearish_bos": False,
            "bullish_liquidity_sweep": False, "bearish_liquidity_sweep": False,
        },
    }
    assert scanner._classify(base)[0] == "NO_CONFLUENCE"
    base["15m"]["bearish_liquidity_sweep"] = True
    assert scanner._classify(base)[0] == "WATCH_SHORT"
