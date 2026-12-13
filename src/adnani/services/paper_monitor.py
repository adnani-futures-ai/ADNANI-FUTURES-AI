import asyncio

from adnani.database import Database
from adnani.services.kucoin import KuCoinPublicMarketData


class PaperTradeMonitor:
    """Read-only KuCoin observer for the SQLite paper-candidate lifecycle.

    This service never submits orders. The scanner worker calls run_once()
    periodically; constructing the service does not start background work.
    """

    def __init__(
        self,
        database: Database,
        provider: KuCoinPublicMarketData | None = None,
        concurrency: int = 4,
    ):
        if concurrency < 1:
            raise ValueError("Paper monitor concurrency must be positive")
        self.database = database
        self.provider = provider or KuCoinPublicMarketData()
        self.semaphore = asyncio.Semaphore(concurrency)

    async def _mark_price(self, symbol: str) -> dict:
        async with self.semaphore:
            quote = await self.provider.mark_price(symbol)
        if not isinstance(quote, dict) or quote.get("symbol") != symbol:
            raise ValueError("KuCoin mark-price symbol mismatch")
        return quote

    async def _candles(self, symbol: str, timeframe: str) -> list[dict]:
        async with self.semaphore:
            return await self.provider.candles(symbol, timeframe, 80)

    async def run_once(self, limit: int = 100) -> dict:
        if not 1 <= limit <= 100:
            raise ValueError("Paper monitor limit must be between 1 and 100")

        candidates = self.database.get_open_signal_candidates(limit)
        entry_touches = 0
        terminal = 0
        ambiguous = 0
        unavailable = []

        # A single mark-price request per symbol can update every pending
        # candidate for that symbol. Bound concurrency to protect public API limits.
        pending_symbols = sorted({
            item["symbol"] for item in candidates
            if item["status"] == "CANDIDATE_NOT_LIVE"
        })
        mark_results = await asyncio.gather(
            *(self._mark_price(symbol) for symbol in pending_symbols),
            return_exceptions=True,
        )
        for symbol, result in zip(pending_symbols, mark_results):
            if isinstance(result, Exception):
                unavailable.append({
                    "symbol": symbol,
                    "reason": type(result).__name__,
                })
            else:
                try:
                    entry_touches += self.database.record_candidate_entry_touch(
                        symbol, result["mark_price"]
                    )
                except Exception as exc:
                    unavailable.append({
                        "symbol": symbol,
                        "reason": type(exc).__name__,
                    })
            # Rotate every attempted candidate, including temporary provider
            # failures, so an unavailable symbol cannot monopolize each batch.
            self.database.mark_signal_candidates_checked([
                item["id"] for item in candidates
                if item["symbol"] == symbol
                and item["status"] == "CANDIDATE_NOT_LIVE"
            ])

        # Refresh statuses after entry checks. Fetch each symbol/timeframe
        # candle set once, then apply it independently to all matching candidates.
        candidates = self.database.get_open_signal_candidates(limit)
        groups: dict[tuple[str, str], list[dict]] = {}
        for candidate in candidates:
            if candidate["status"] == "PAPER_ENTRY_TOUCHED":
                key = (candidate["symbol"], candidate["timeframe"])
                groups.setdefault(key, []).append(candidate)

        group_keys = sorted(groups)
        candle_results = await asyncio.gather(
            *(self._candles(symbol, timeframe) for symbol, timeframe in group_keys),
            return_exceptions=True,
        )
        for key, result in zip(group_keys, candle_results):
            symbol, timeframe = key
            if isinstance(result, Exception):
                unavailable.append({
                    "symbol": symbol,
                    "timeframe": timeframe,
                    "reason": type(result).__name__,
                })
                # A failed candle request is still an attempted check. Rotate
                # each candidate so one unavailable market cannot starve others.
                self.database.mark_signal_candidates_checked([
                    candidate["id"] for candidate in groups[key]
                ])
                continue
            for candidate in groups[key]:
                try:
                    for candle in result:
                        status = self.database.evaluate_paper_candidate_candle(
                            candidate["id"], candle
                        )
                        if status in ("PAPER_TP_HIT", "PAPER_SL_HIT"):
                            terminal += 1
                            break
                        if status == "PAPER_AMBIGUOUS":
                            ambiguous += 1
                            break
                except Exception as exc:
                    unavailable.append({
                        "candidate_id": candidate["id"],
                        "symbol": symbol,
                        "reason": type(exc).__name__,
                    })
                finally:
                    self.database.mark_signal_candidates_checked([candidate["id"]])

        return {
            "observed_candidates": len(candidates),
            "paper_entry_touches": entry_touches,
            "paper_take_or_stop_outcomes": terminal,
            "ambiguous_outcomes": ambiguous,
            "unavailable": unavailable,
            "orders_submitted": 0,
        }
