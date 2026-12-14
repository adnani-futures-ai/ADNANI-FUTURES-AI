import asyncio
import math

from adnani.engine.structure import analyze_structure
from adnani.services.kucoin import KuCoinPublicMarketData

TIMEFRAMES = ("4h", "1h", "15m")
TIMEFRAME_MS = {"4h": 14_400_000, "1h": 3_600_000, "15m": 900_000}
DEFAULT_FILTERS = {
    "trend_4h": True,
    "trend_1h": True,
    "trend_15m": True,
    "bos": False,
    "liquidity_sweep": False,
}
TREND_FILTER_TIMEFRAMES = {
    "trend_4h": "4h",
    "trend_1h": "1h",
    "trend_15m": "15m",
}


class MarketScanner:
    """Bounded multi-timeframe price-structure watchlist scanner; no trade execution."""

    def __init__(
        self,
        provider: KuCoinPublicMarketData | None = None,
        concurrency: int = 4,
        filters: dict[str, bool] | None = None,
    ):
        if concurrency < 1:
            raise ValueError("Scanner concurrency must be positive")
        self.provider = provider or KuCoinPublicMarketData()
        self.semaphore = asyncio.Semaphore(concurrency)
        self.filters = dict(DEFAULT_FILTERS)
        if filters is not None:
            self.set_filters(filters)

    def set_filters(self, filters: dict[str, bool]) -> None:
        if not isinstance(filters, dict) or set(filters) - set(DEFAULT_FILTERS):
            raise ValueError("Unknown scanner filter")
        updated = dict(DEFAULT_FILTERS)
        for key, value in filters.items():
            if not isinstance(value, bool):
                raise ValueError(f"{key} must be a boolean")
            updated[key] = value
        if not any(updated[key] for key in TREND_FILTER_TIMEFRAMES):
            raise ValueError("At least one timeframe trend filter must remain enabled")
        self.filters = updated

    def _classify(self, analyses: dict[str, dict]) -> tuple[str, int]:
        enabled = [
            timeframe
            for key, timeframe in TREND_FILTER_TIMEFRAMES.items()
            if self.filters[key]
        ]
        directions = {analyses[timeframe]["trend"] for timeframe in enabled}
        if len(directions) != 1 or next(iter(directions)) not in ("BULLISH", "BEARISH"):
            return "NO_CONFLUENCE", 0

        direction = next(iter(directions))
        structure = analyses.get("15m", {})
        required_triggers = []
        if self.filters["bos"]:
            required_triggers.append(
                structure.get("bullish_bos", False) if direction == "BULLISH"
                else structure.get("bearish_bos", False)
            )
        if self.filters["liquidity_sweep"]:
            required_triggers.append(
                structure.get("bullish_liquidity_sweep", False) if direction == "BULLISH"
                else structure.get("bearish_liquidity_sweep", False)
            )
        if required_triggers and not all(required_triggers):
            return "NO_CONFLUENCE", 0
        return ("WATCH_LONG" if direction == "BULLISH" else "WATCH_SHORT", len(enabled))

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
        required_timeframes = [
            timeframe
            for key, timeframe in TREND_FILTER_TIMEFRAMES.items()
            if self.filters[key]
        ]
        if self.filters["bos"] or self.filters["liquidity_sweep"]:
            if "15m" not in required_timeframes:
                required_timeframes.append("15m")
        results = await asyncio.gather(
            *(self._candles(symbol, timeframe) for timeframe in required_timeframes),
            return_exceptions=True,
        )
        errors = [
            f"{timeframe}: {type(result).__name__}"
            for timeframe, result in zip(required_timeframes, results)
            if isinstance(result, Exception)
        ]
        if errors:
            return {"symbol": symbol, "status": "DATA_UNAVAILABLE", "errors": errors}

        analyses = {
            timeframe: self._trend(candles)
            for timeframe, candles in zip(required_timeframes, results)
        }
        trends = {timeframe: item["trend"] for timeframe, item in analyses.items()}
        status, aligned_timeframes = self._classify(analyses)

        structure = {
            timeframe: {
                "swing_high": item["swing_high"],
                "swing_low": item["swing_low"],
                "bullish_bos": item["bullish_bos"],
                "bearish_bos": item["bearish_bos"],
                "bullish_liquidity_sweep": item["bullish_liquidity_sweep"],
                "bearish_liquidity_sweep": item["bearish_liquidity_sweep"],
            }
            for timeframe, item in analyses.items()
        }
        return {
            "symbol": symbol,
            "status": status,
            "trend": trends,
            "structure": structure,
            "last_price_15m": analyses.get("15m", {}).get("close"),
            "turnover_24h": self._turnover(contract),
            "aligned_timeframes": aligned_timeframes,
            "active_filters": dict(self.filters),
            "note": (
                "Price-structure watchlist only; no entry, stop or target is generated."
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
            "active_filters": dict(self.filters),
            "warning": (
                "Price-structure watchlist only. No entry, stop-loss, take-profit "
                "or win probability is produced."
            ),
        }
