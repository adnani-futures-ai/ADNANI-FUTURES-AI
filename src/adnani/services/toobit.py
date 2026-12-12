import httpx
from adnani.config import settings

class ToobitPublicMarketData:
    """Read-only public market adapter. Endpoint and payload need live verification."""

    async def candles(self, symbol: str, interval: str, limit: int = 100) -> list[dict]:
        url = settings.toobit_base_url.rstrip("/") + settings.toobit_klines_path
        async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=5.0)) as client:
            response = await client.get(
                url, params={"symbol": symbol, "interval": interval, "limit": limit}
            )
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
                        "open": float(row["open"]), "high": float(row["high"]),
                        "low": float(row["low"]), "close": float(row["close"]),
                        "volume": float(row.get("volume", 0)),
                    }
                elif isinstance(row, list) and len(row) >= 6:
                    candle = {
                        "timestamp": int(row[0]), "open": float(row[1]),
                        "high": float(row[2]), "low": float(row[3]),
                        "close": float(row[4]), "volume": float(row[5]),
                    }
                else:
                    raise ValueError("Unsupported candle row")
            except (KeyError, TypeError, ValueError, IndexError) as exc:
                raise ValueError("Malformed candle response") from exc

            if min(candle["open"], candle["high"], candle["low"], candle["close"]) <= 0:
                raise ValueError("Non-positive OHLC value")
            if candle["high"] < max(candle["open"], candle["close"], candle["low"]):
                raise ValueError("Invalid candle high")
            if candle["low"] > min(candle["open"], candle["close"], candle["high"]):
                raise ValueError("Invalid candle low")
            if candle["volume"] < 0:
                raise ValueError("Negative volume")
            normalized.append(candle)

        normalized.sort(key=lambda item: item["timestamp"])
        if any(b["timestamp"] <= a["timestamp"] for a, b in zip(normalized, normalized[1:])):
            raise ValueError("Duplicate candle timestamps")
        return normalized
