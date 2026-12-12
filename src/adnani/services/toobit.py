from datetime import datetime, timezone

import httpx

from adnani.config import settings

INTERVAL_MS = {
    "5m": 5 * 60_000,
    "15m": 15 * 60_000,
    "1h": 60 * 60_000,
    "4h": 4 * 60 * 60_000,
    "1d": 24 * 60 * 60_000,
}


class ToobitPublicMarketData:
    """Read-only Toobit USDT-M public market adapter."""

    async def candles(self, symbol: str, interval: str, limit: int = 100) -> list[dict]:
        if interval not in INTERVAL_MS:
            raise ValueError("Unsupported interval")
        if not 20 <= limit <= 1000:
            raise ValueError("Candle limit must be between 20 and 1000")
        if "-SWAP-USDT" not in symbol:
            raise ValueError("Expected a Toobit USDT-M contract symbol")

        interval_ms = INTERVAL_MS[interval]
        end_time = int(datetime.now(timezone.utc).timestamp() * 1000)
        start_time = end_time - interval_ms * limit
        url = settings.toobit_base_url.rstrip("/") + settings.toobit_klines_path
        params = {
            "symbol": symbol,
            "interval": interval,
            "startTime": start_time,
            "endTime": end_time,
            "limit": limit,
        }
        timeout = httpx.Timeout(10.0, connect=5.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.get(url, params=params)
            response.raise_for_status()
            payload = response.json()

        rows = payload.get("data", payload) if isinstance(payload, dict) else payload
        if not isinstance(rows, list) or len(rows) < 20:
            raise ValueError("Unexpected or insufficient candle response")

        normalized = []
        for row in rows:
            try:
                if isinstance(row, dict):
                    candle = {
                        "timestamp": int(row.get("time", row.get("timestamp"))),
                        "open": float(row["open"]),
                        "high": float(row["high"]),
                        "low": float(row["low"]),
                        "close": float(row["close"]),
                        "volume": float(row.get("volume", 0)),
                    }
                elif isinstance(row, list) and len(row) >= 6:
                    candle = {
                        "timestamp": int(row[0]),
                        "open": float(row[1]),
                        "high": float(row[2]),
                        "low": float(row[3]),
                        "close": float(row[4]),
                        "volume": float(row[5]),
                    }
                else:
                    raise ValueError("Unsupported candle row")
            except (KeyError, TypeError, ValueError, IndexError) as exc:
                raise ValueError("Malformed candle response") from exc

            prices = (candle["open"], candle["high"], candle["low"], candle["close"])
            if min(prices) <= 0:
                raise ValueError("Non-positive OHLC value")
            if candle["high"] < max(candle["open"], candle["close"], candle["low"]):
                raise ValueError("Invalid candle high")
            if candle["low"] > min(candle["open"], candle["close"], candle["high"]):
                raise ValueError("Invalid candle low")
            if candle["volume"] < 0:
                raise ValueError("Negative volume")
            normalized.append(candle)

        normalized.sort(key=lambda item: item["timestamp"])
        for previous, current in zip(normalized, normalized[1:]):
            if current["timestamp"] <= previous["timestamp"]:
                raise ValueError("Duplicate candle timestamps")

        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        if now_ms - normalized[-1]["timestamp"] > interval_ms * 2:
            raise ValueError("Stale market data")
        return normalized
