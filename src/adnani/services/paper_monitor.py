from __future__ import annotations

from adnani.database import Database
from adnani.services.kucoin import KuCoinPublicMarketData


class PaperTradeMonitor:
    """Read-only KuCoin observer for the SQLite paper-candidate lifecycle.

    This service never submits orders. A deployment scheduler must call run_once()
    periodically; constructing the service does not start background work.
    """

    def __init__(
        self,
        database: Database,
        provider: KuCoinPublicMarketData | None = None,
    ):
        self.database = database
        self.provider = provider or KuCoinPublicMarketData()

    async def run_once(self, limit: int = 100) -> dict:
        if not 1 <= limit <= 100:
            raise ValueError("Paper monitor limit must be between 1 and 100")

        candidates = self.database.get_recent_signal_candidates(limit)
        entry_touches = 0
        terminal = 0
        ambiguous = 0
        unavailable = []

        # Only candidates without a paper entry need a fresh mark-price check.
        for candidate in candidates:
            if candidate["status"] != "CANDIDATE_NOT_LIVE":
                continue
            symbol = candidate["symbol"]
            try:
                quote = await self.provider.mark_price(symbol)
                if quote.get("symbol") != symbol:
                    raise ValueError("KuCoin mark-price symbol mismatch")
                entry_touches += self.database.record_candidate_entry_touch(
                    symbol, quote["mark_price"]
                )
            except Exception as exc:
                unavailable.append({
                    "candidate_id": candidate["id"],
                    "symbol": symbol,
                    "reason": type(exc).__name__,
                })

        # Refresh after entry-touch updates, then inspect completed candles only.
        candidates = self.database.get_recent_signal_candidates(limit)
        for candidate in candidates:
            if candidate["status"] != "PAPER_ENTRY_TOUCHED":
                continue
            try:
                candles = await self.provider.candles(
                    candidate["symbol"], candidate["timeframe"], 80
                )
                for candle in candles:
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
                    "symbol": candidate["symbol"],
                    "reason": type(exc).__name__,
                })

        return {
            "observed_candidates": len(candidates),
            "paper_entry_touches": entry_touches,
            "paper_take_or_stop_outcomes": terminal,
            "ambiguous_outcomes": ambiguous,
            "unavailable": unavailable,
            "orders_submitted": 0,
        }
