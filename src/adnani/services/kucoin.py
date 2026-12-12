from datetime import datetime, timezone
import re

import httpx

from adnani.config import settings

BASE_URL = "https://api-futures.kucoin.com"
INTERVAL_MINUTES = {"5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440}
SYMBOL_RE = re.compile(r"^[A-Z0-9]+USDTM$")


class KuCoinPublicMarketData:
    """Read-only adapter for KuCoin classic USDT-margined perpetual futures."""

    def __init__(self, base_url: str = BASE_URL):
        self.base_url = base_url.rstrip("/")

    async def _get(self, path: str, params: dict | None = None):
        timeout = httpx.Timeout(12.0, connect=5.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.get(self.base_url + path, params=params)
            response.raise_for_status()
            payload = response.json()
        if not isinstance(payload, dict) or payload.get("code") != "200000":
            raise ValueError("KuCoin returned an unsuccessful or malformed response")
        return payload.get("data")

    async def active_contracts(self) -> list[dict]:
        data = await self._get("/api/v1/contracts/active")
        if not isinstance(data, list):
            raise ValueError("Unexpected KuCoin contracts response")
        contracts = []
        for item in data:
            if not isinstance(item, dict):
                continue
            symbol = item.get("symbol")
            if (
                isinstance(symbol, str)
                and SYMBOL_RE.fullmatch(symbol)
                and item.get("quoteCurrency") == "USDT"
                and item.get("settleCurrency") == "USDT"
                and item.get("status", "Open") == "Open"
            ):
                contracts.append(item)
        return sorted(contracts, key=lambda item: item["symbol"])

    async def candles(self, symbol: str, interval: str, limit: int = 150) -> list[dict]:
        if not isinstance(symbol, str) or not SYMBOL_RE.fullmatch(symbol):
            raise ValueError("Expected a KuCoin USDT-margined futures symbol such as XBTUSDTM")
        if interval not in INTERVAL_MINUTES:
            raise ValueError("Unsupported KuCoin candle interval")
        if not 60 <= limit <= 500:
            raise ValueError("Candle limit must be between 60 and 500")

        interval_ms = INTERVAL_MINUTES[interval] * 60_000
        end_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        start_ms = end_ms - interval_ms * limit
        data = await self._get(
            "/api/v1/kline/query",
            {"symbol": symbol, "granularity": INTERVAL_MINUTES[interval],
             "from": start_ms, "to": end_ms},
        )
        if not isinstance(data, list) or len(data) < 60:
            raise ValueError("Unexpected or insufficient KuCoin candle response")

        normalized = []
        for row in data:
            if not isinstance(row, list) or len(row) < 6:
                raise ValueError("Malformed KuCoin candle row")
            try:
                timestamp = int(row[0])
                # KuCoin classic Futures Kline timestamps are milliseconds.
                candle = {
                    "timestamp": timestamp,
                    "open": float(row[1]),
                    "high": float(row[2]),
                    "low": float(row[3]),
                    "close": float(row[4]),
                    "volume": float(row[5]),
                }
            except (TypeError, ValueError, IndexError) as exc:
                raise ValueError("Malformed KuCoin candle values") from exc

            prices = (candle["open"], candle["high"], candle["low"], candle["close"])
            if min(prices) <= 0 or candle["volume"] < 0:
                raise ValueError("Invalid KuCoin OHLCV values")
            if candle["high"] < max(prices) or candle["low"] > min(prices):
                raise ValueError("Invalid KuCoin candle high/low")
            normalized.append(candle)

        normalized.sort(key=lambda item: item["timestamp"])
        if any(b["timestamp"] <= a["timestamp"] for a, b in zip(normalized, normalized[1:])):
            raise ValueError("Duplicate or unordered KuCoin candle timestamps")
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        if now_ms - normalized[-1]["timestamp"] > interval_ms * 2:
            raise ValueError("Stale KuCoin market data")
        return normalized[-limit:]
