import asyncio
import math
from statistics import mean

from adnani.services.kucoin import KuCoinPublicMarketData

TIMEFRAMES = ("4h", "1h", "15m")


class MarketScanner:
    """Bounded multi-timeframe watchlist scanner. It does not create trade signals."""

    def __init__(
        self,
        provider: KuCoinPublicMarketData | None = None,
        concurrency: int = 4,
    ):
        self.provider = provider or KuCoinPublicMarketData()
        self.semaphore = asyncio.Semaphore(concurrency)

    @staticmethod
    def _turnover(contract: dict) -> float:
        try:
            value = float(contract.get("turnoverOf24h", 0))
        except (TypeError, ValueError):
            return 0.0
        return value if math.isfinite(value) and value > 0 else 0.0

    @staticmethod
    def _trend(candles: list[dict]) -> tuple[str, float]:
        closes = [float(item["close"]) for item in candles]
        if len(closes) < 60 or not all(math.isfinite(value) and value > 0 for value in closes):
            raise ValueError("Insufficient or invalid candle history")
        fast = mean(closes[-8:])
        slow = mean(closes[-34:])
        last = closes[-1]
        if fast > slow and last > fast:
            return "BULLISH", last
        if fast < slow and last < fast:
            return "BEARISH", last
        return "NEUTRAL", last

    async def _candles(self, symbol: str, timeframe: str) -> list[dict]:
        async with self.semaphore:
            return await self.provider.candles(symbol, timeframe, 80)

    async def _scan_symbol(self, contract: dict) -> dict:
        symbol = contract["symbol"]
        results = await asyncio.gather(
            *(self._candles(symbol, timeframe) for timeframe in TIMEFRAMES),
            return_exceptions=True,
        )
        if any(isinstance(result, Exception) for result in results):
            errors = [
                f"{timeframe}: {type(result).__name__}"
                for timeframe, result in zip(TIMEFRAMES, results)
                if isinstance(result, Exception)
            ]
            return {"symbol": symbol, "status": "DATA_UNAVAILABLE", "errors": errors}

        trends = {}
        last_prices = {}
        for timeframe, candles in zip(TIMEFRAMES, results):
            trend, last = self._trend(candles)
            trends[timeframe] = trend
            last_prices[timeframe] = last

        aligned = set(trends.values())
        candidate = next(iter(aligned)) if len(aligned) == 1 else "MIXED"
        if candidate not in ("BULLISH", "BEARISH"):
            status = "NO_CONFLUENCE"
        else:
            status = "WATCH_LONG" if candidate == "BULLISH" else "WATCH_SHORT"

        return {
            "symbol": symbol,
            "status": status,
            "trend": trends,
            "last_price_15m": last_prices["15m"],
            "turnover_24h": self._turnover(contract),
            "aligned_timeframes": 3 if status.startswith("WATCH_") else 0,
            "note": "Watchlist candidate only; not an entry signal.",
        }

    async def scan(self, limit: int = 15) -> dict:
        if not 1 <= limit <= 50:
            raise ValueError("Scan limit must be between 1 and 50")
        contracts = await self.provider.active_contracts()
        ranked = sorted(
            (
                contract for contract in contracts
                if self._turnover(contract) > 0
            ),
            key=self._turnover,
            reverse=True,
        )[:limit]
        if not ranked:
            return {
                "status": "NO_LIQUID_CONTRACTS",
                "contracts_available": len(contracts),
                "scanned": 0,
                "watchlist": [],
                "unavailable": [],
            }

        results = await asyncio.gather(
            *(self._scan_symbol(contract) for contract in ranked),
            return_exceptions=True,
        )
        watchlist = []
        unavailable = []
        for contract, result in zip(ranked, results):
            if isinstance(result, Exception):
                unavailable.append({
                    "symbol": contract["symbol"],
                    "reason": type(result).__name__,
                })
            elif result["status"] == "DATA_UNAVAILABLE":
                unavailable.append(result)
            else:
                watchlist.append(result)

        watchlist.sort(
            key=lambda item: (
                item["status"].startswith("WATCH_"),
                item["turnover_24h"],
            ),
            reverse=True,
        )
        return {
            "status": "COMPLETED_WITH_GAPS" if unavailable else "COMPLETED",
            "contracts_available": len(contracts),
            "scanned": len(ranked),
            "watchlist": watchlist,
            "unavailable": unavailable,
            "warning": (
                "Watchlist only. No entry, stop-loss, take-profit or win probability is produced."
            ),
        }
