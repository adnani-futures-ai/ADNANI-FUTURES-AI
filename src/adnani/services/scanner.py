import asyncio
import math

from adnani.engine.signal import build_signal
from adnani.engine.smart_money import analyze_smart_money
from adnani.engine.structure import analyze_structure
from adnani.services.kucoin import KuCoinPublicMarketData

TIMEFRAMES = ("4h", "1h", "15m")
TIMEFRAME_MS = {"4h": 14_400_000, "1h": 3_600_000, "15m": 900_000}


class MarketScanner:
    """Bounded multi-timeframe KuCoin scanner; emits research candidates only."""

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
            candles = await self.provider.candles(symbol, timeframe, 150)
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

        candles_by_tf = dict(zip(TIMEFRAMES, results))
        analyses = {
            timeframe: self._trend(candles_by_tf[timeframe])
            for timeframe in TIMEFRAMES
        }
        trends = {timeframe: item["trend"] for timeframe, item in analyses.items()}
        last_prices = {timeframe: item["close"] for timeframe, item in analyses.items()}
        aligned = set(trends.values())
        aligned_trend = next(iter(aligned)) if len(aligned) == 1 else "MIXED"
        if aligned_trend not in ("BULLISH", "BEARISH"):
            status = "NO_CONFLUENCE"
        else:
            status = "WATCH_LONG" if aligned_trend == "BULLISH" else "WATCH_SHORT"

        structure = {
            timeframe: {
                "swing_high": item["swing_high"],
                "swing_low": item["swing_low"],
                "bullish_bos": item["bullish_bos"],
                "bearish_bos": item["bearish_bos"],
                "bullish_choch": item["bullish_choch"],
                "bearish_choch": item["bearish_choch"],
                "bullish_liquidity_sweep": item["bullish_liquidity_sweep"],
                "bearish_liquidity_sweep": item["bearish_liquidity_sweep"],
            }
            for timeframe, item in analyses.items()
        }

        # Smart Money is a fail-soft diagnostic layer: missing/invalid indicator
        # inputs never break the existing price-structure scan or suppress candidates.
        smart_money = {}
        for timeframe in TIMEFRAMES:
            try:
                smart_money[timeframe] = analyze_smart_money(candles_by_tf[timeframe])
            except Exception:
                # Keep the price-structure scanner available if an optional
                # indicator calculation encounters an unexpected runtime error.
                smart_money[timeframe] = {
                    "calibration": "UNAVAILABLE",
                    "confluence": {"direction": "UNAVAILABLE"},
                }
        smart_money_aligned_timeframes = sum(
            smart_money[timeframe].get("confluence", {}).get("direction")
            == trends[timeframe]
            for timeframe in TIMEFRAMES
        )

        research_candidate = None
        candidate_reason = "higher_timeframe_confluence_not_confirmed"
        if aligned_trend in ("BULLISH", "BEARISH"):
            candidate = build_signal(symbol, "15m", candles_by_tf["15m"])
            if candidate.get("status") == "CANDIDATE_NOT_LIVE":
                expected_side = "LONG" if aligned_trend == "BULLISH" else "SHORT"
                if candidate.get("side") == expected_side:
                    research_candidate = candidate
                    candidate["smart_money_confirmation"] = smart_money["15m"]
                    candidate_reason = None
                else:
                    candidate_reason = "15m_signal_conflicts_with_higher_timeframes"
            else:
                candidate_reason = candidate.get("reason", candidate.get("status", "not_confirmed"))

        return {
            "symbol": symbol,
            "status": status,
            "trend": trends,
            "structure": structure,
            "last_price_15m": last_prices["15m"],
            "turnover_24h": self._turnover(contract),
            "aligned_timeframes": 3 if status.startswith("WATCH_") else 0,
            "smart_money": smart_money,
            "smart_money_aligned_timeframes": smart_money_aligned_timeframes,
            "research_candidate": research_candidate,
            "candidate_reason": candidate_reason,
            "note": (
                "A research candidate is not a validated strategy signal or a trade instruction. "
                "No order is placed."
            ),
        }

    async def scan(self, limit: int = 15) -> dict:
        if not 1 <= limit <= 50:
            raise ValueError("Scan limit must be between 1 and 50")
        contracts = await self.provider.active_contracts()
        ranked = sorted(
            (contract for contract in contracts if self._turnover(contract) > 0),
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
                "research_candidate_count": 0,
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
                item.get("research_candidate") is not None,
                item["status"].startswith("WATCH_"),
                item.get("smart_money_aligned_timeframes", 0),
                item["turnover_24h"],
            ),
            reverse=True,
        )
        candidate_count = sum(
            item.get("research_candidate") is not None for item in watchlist
        )
        return {
            "status": "COMPLETED_WITH_GAPS" if unavailable else "COMPLETED",
            "contracts_available": len(contracts),
            "scanned": len(ranked),
            "watchlist": watchlist,
            "unavailable": unavailable,
            "research_candidate_count": candidate_count,
            "warning": (
                "Research candidates are experimental and NOT validated for live trading. "
                "No win probability is calculated and no exchange order is submitted."
            ),
        }
