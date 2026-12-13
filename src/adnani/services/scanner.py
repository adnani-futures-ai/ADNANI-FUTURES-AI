import asyncio
import math

from adnani.engine.structure import analyze_structure
from adnani.engine.smart_money import analyze_smart_money
from adnani.engine.signal import build_signal
from adnani.services.kucoin import KuCoinPublicMarketData

TIMEFRAMES = ("4h", "1h", "15m")
TIMEFRAME_MS = {"4h": 14_400_000, "1h": 3_600_000, "15m": 900_000}


class MarketScanner:
    """Bounded multi-timeframe price-structure watchlist scanner; no trade execution."""

    def __init__(
        self,
        provider: KuCoinPublicMarketData | None = None,
        concurrency: int = 4,
    ):
        if concurrency < 1:
            raise ValueError("Scanner concurrency must be positive")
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
    def _validate_candle_spacing(candles: list[dict], timeframe: str) -> None:
        """Reject missing/irregular bars instead of treating distant bars as adjacent."""
        interval_ms = TIMEFRAME_MS[timeframe]
        try:
            timestamps = [int(candle["timestamp"]) for candle in candles]
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Candle timestamps are missing or malformed") from exc
        if len(timestamps) < 2 or any(
            current <= previous for previous, current in zip(timestamps, timestamps[1:])
        ):
            raise ValueError("Candle timestamps are not strictly increasing")
        if any(
            current - previous > interval_ms * 1.5
            for previous, current in zip(timestamps, timestamps[1:])
        ):
            raise ValueError(f"{timeframe} candle history contains missing intervals")

    @staticmethod
    def _trend(candles: list[dict]) -> dict:
        return analyze_structure(candles)

    async def _candles(self, symbol: str, timeframe: str) -> list[dict]:
        async with self.semaphore:
            candles = await self.provider.candles(symbol, timeframe, 80)
        self._validate_candle_spacing(candles, timeframe)
        return candles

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

        analyses = {
            timeframe: {
                "structure": self._trend(candles),
                "smart_money": analyze_smart_money(candles),
            }
            for timeframe, candles in zip(TIMEFRAMES, results)
        }
        trends = {
            timeframe: item["structure"]["trend"]
            for timeframe, item in analyses.items()
        }
        last_prices = {
            timeframe: item["structure"]["close"]
            for timeframe, item in analyses.items()
        }
        smart_money = {
            timeframe: item["smart_money"]
            for timeframe, item in analyses.items()
        }
        aligned = set(trends.values())
        candidate = next(iter(aligned)) if len(aligned) == 1 else "MIXED"
        if candidate not in ("BULLISH", "BEARISH"):
            status = "NO_CONFLUENCE"
        else:
            status = "WATCH_LONG" if candidate == "BULLISH" else "WATCH_SHORT"

        signal_candidate = None
        if candidate in ("BULLISH", "BEARISH"):
            proposed = build_signal(symbol, "15m", results[2])
            expected_side = "LONG" if candidate == "BULLISH" else "SHORT"
            if (
                proposed.get("status") == "CANDIDATE_NOT_LIVE"
                and proposed.get("side") == expected_side
            ):
                signal_candidate = proposed

        structure = {
            timeframe: {
                "swing_high": item["structure"]["swing_high"],
                "swing_low": item["structure"]["swing_low"],
                "bullish_bos": item["structure"]["bullish_bos"],
                "bearish_bos": item["structure"]["bearish_bos"],
                "bullish_liquidity_sweep": item["structure"]["bullish_liquidity_sweep"],
                "bearish_liquidity_sweep": item["structure"]["bearish_liquidity_sweep"],
            }
            for timeframe, item in analyses.items()
        }
        return {
            "symbol": symbol,
            "status": status,
            "trend": trends,
            "structure": structure,
            "smart_money": smart_money,
            "signal_candidate": signal_candidate,
            "smart_money_aligned_timeframes": sum(
                1 for timeframe, item in smart_money.items()
                if item["confluence"]["direction"] == (
                    "BULLISH" if candidate == "BULLISH" else "BEARISH"
                )
            ) if candidate in ("BULLISH", "BEARISH") else 0,
            "last_price_15m": last_prices["15m"],
            "turnover_24h": self._turnover(contract),
            "aligned_timeframes": 3 if status.startswith("WATCH_") else 0,
            "note": (
                "Watchlist plus optional CANDIDATE_NOT_LIVE research levels; no order is executed."
            ),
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
                "Price-structure watchlist only. No entry, stop-loss, take-profit "
                "or win probability is produced."
            ),
        }
