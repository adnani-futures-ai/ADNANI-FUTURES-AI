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
        rows = []
        for index in range(80):
            close = 100 + 0.25 * index + 2 * math.sin(index * math.pi / 6)
            rows.append({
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
