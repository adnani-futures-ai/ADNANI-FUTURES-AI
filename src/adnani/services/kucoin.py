import asyncio
from datetime import datetime, timezone
import math
import re
import time

import httpx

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

    @staticmethod
    def _valid_symbol(symbol: str) -> bool:
        return isinstance(symbol, str) and SYMBOL_RE.fullmatch(symbol) is not None

    @staticmethod
    def _positive_number(value, label: str) -> float:
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Malformed KuCoin {label}") from exc
        if not math.isfinite(number) or number <= 0:
            raise ValueError(f"Invalid KuCoin {label}")
        return number

    @staticmethod
    def _timestamp_ns(value) -> int:
        try:
            timestamp = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("Malformed KuCoin trade/order-book timestamp") from exc
        if timestamp <= 0:
            raise ValueError("Invalid KuCoin trade/order-book timestamp")
        return timestamp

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
                self._valid_symbol(symbol)
                and item.get("quoteCurrency") == "USDT"
                and item.get("settleCurrency") == "USDT"
                and item.get("status", "Open") == "Open"
            ):
                contracts.append(item)
        return sorted(contracts, key=lambda item: item["symbol"])

    async def candles(self, symbol: str, interval: str, limit: int = 150) -> list[dict]:
        if not self._valid_symbol(symbol):
            raise ValueError("Expected a KuCoin USDT-margined futures symbol such as XBTUSDTM")
        if interval not in INTERVAL_MINUTES:
            raise ValueError("Unsupported KuCoin candle interval")
        if not 60 <= limit <= 500:
            raise ValueError("Candle limit must be between 60 and 500")

        interval_ms = INTERVAL_MINUTES[interval] * 60_000
        end_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        required_rows = min(limit + 2, 500)
        remaining = required_rows
        page_end = end_ms
        raw_rows = []
        while remaining > 0:
            page_size = min(60, remaining)
            page_start = page_end - interval_ms * page_size
            params = {
                "symbol": symbol,
                "granularity": INTERVAL_MINUTES[interval],
                "from": page_start,
                "to": page_end - 1,
            }
            for attempt in range(4):
                try:
                    data = await self._get("/api/v1/kline/query", params)
                    break
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code != 429 or attempt == 3:
                        raise
                    await asyncio.sleep(min(8, 2 ** attempt))
            if not isinstance(data, list):
                raise ValueError("Unexpected KuCoin candle response")
            for row in data:
                if not isinstance(row, list) or len(row) < 6:
                    raise ValueError("Malformed KuCoin candle row")
                try:
                    row_timestamp = int(row[0])
                except (TypeError, ValueError, IndexError) as exc:
                    raise ValueError("Malformed KuCoin candle timestamp") from exc
                if row_timestamp < 100_000_000_000:
                    row_timestamp *= 1000
                if page_start <= row_timestamp < page_end:
                    raw_rows.append(row)
            remaining -= page_size
            page_end = page_start

        if len(raw_rows) < 60:
            raise ValueError("Unexpected or insufficient KuCoin candle response")

        normalized = []
        for row in raw_rows:
            try:
                timestamp = int(row[0])
                # KuCoin Futures REST Klines may return second- or millisecond-based timestamps.
                if timestamp < 100_000_000_000:
                    timestamp *= 1000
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
            if not all(math.isfinite(value) and value > 0 for value in prices):
                raise ValueError("Invalid KuCoin OHLC prices")
            if not math.isfinite(candle["volume"]) or candle["volume"] < 0:
                raise ValueError("Invalid KuCoin candle volume")
            if candle["high"] < max(prices) or candle["low"] > min(prices):
                raise ValueError("Invalid KuCoin candle high/low")
            normalized.append(candle)

        normalized.sort(key=lambda item: item["timestamp"])
        deduplicated = []
        for candle in normalized:
            if deduplicated and candle["timestamp"] == deduplicated[-1]["timestamp"]:
                if candle != deduplicated[-1]:
                    raise ValueError("Conflicting duplicate KuCoin candle timestamps")
                continue
            deduplicated.append(candle)
        normalized = deduplicated
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        if now_ms - normalized[-1]["timestamp"] > interval_ms * 2:
            raise ValueError("Stale KuCoin market data")
        completed = [
            candle for candle in normalized
            if candle["timestamp"] + interval_ms <= now_ms
        ]
        if len(completed) < 60:
            raise ValueError("Insufficient completed KuCoin candles")
        return completed[-limit:]

    async def candles_range(
        self,
        symbol: str,
        interval: str,
        start_ms: int,
        end_ms: int,
        *,
        max_bars: int = 3_200,
    ) -> list[dict]:
        """Fetch a longer completed-candle window in bounded 60-bar pages."""
        if not self._valid_symbol(symbol):
            raise ValueError("Invalid KuCoin futures symbol")
        if interval not in INTERVAL_MINUTES:
            raise ValueError("Unsupported KuCoin candle interval")
        interval_ms = INTERVAL_MINUTES[interval] * 60_000
        if (
            not isinstance(start_ms, int) or not isinstance(end_ms, int)
            or start_ms <= 0 or end_ms <= start_ms
            or start_ms % interval_ms or end_ms % interval_ms
        ):
            raise ValueError("Historical candle range must use aligned millisecond timestamps")
        expected = (end_ms - start_ms) // interval_ms
        if expected < 100 or expected > max_bars or max_bars > 10_000:
            raise ValueError("Historical candle range is outside the configured bar limit")
        if end_ms > int(datetime.now(timezone.utc).timestamp() * 1000):
            raise ValueError("Historical candle end cannot be in the future")

        raw_rows = []
        cursor = start_ms
        # KuCoin Futures returns at most 200 candles per request. Keep a
        # margin below that cap so pagination remains deterministic.
        page_size = 180
        while cursor < end_ms:
            page_end = min(end_ms, cursor + page_size * interval_ms)
            params = {
                "symbol": symbol,
                "granularity": INTERVAL_MINUTES[interval],
                "from": cursor,
                "to": page_end - 1,
            }
            for attempt in range(4):
                try:
                    data = await self._get("/api/v1/kline/query", params)
                    break
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code != 429 or attempt == 3:
                        raise
                    await asyncio.sleep(min(8, 2 ** attempt))
            if not isinstance(data, list):
                raise ValueError("Unexpected KuCoin historical candle response")
            for row in data:
                if not isinstance(row, list) or len(row) < 6:
                    raise ValueError("Malformed KuCoin historical candle row")
                try:
                    timestamp = int(row[0])
                except (TypeError, ValueError, IndexError) as exc:
                    raise ValueError("Malformed KuCoin historical candle timestamp") from exc
                if timestamp < 100_000_000_000:
                    timestamp *= 1000
                if cursor <= timestamp < page_end:
                    raw_rows.append(row)
            cursor = page_end
            if cursor < end_ms:
                await asyncio.sleep(0.25)

        normalized = []
        for row in raw_rows:
            try:
                timestamp = int(row[0])
                if timestamp < 100_000_000_000:
                    timestamp *= 1000
                candle = {
                    "timestamp": timestamp,
                    "open": float(row[1]),
                    "high": float(row[2]),
                    "low": float(row[3]),
                    "close": float(row[4]),
                    "volume": float(row[5]),
                }
            except (TypeError, ValueError, IndexError) as exc:
                raise ValueError("Malformed KuCoin historical candle values") from exc
            prices = (candle["open"], candle["high"], candle["low"], candle["close"])
            if (
                not all(math.isfinite(value) and value > 0 for value in prices)
                or candle["high"] < max(prices)
                or candle["low"] > min(prices)
                or not math.isfinite(candle["volume"])
                or candle["volume"] < 0
            ):
                raise ValueError("Invalid KuCoin historical OHLCV values")
            normalized.append(candle)

        normalized.sort(key=lambda item: item["timestamp"])
        deduplicated = []
        for candle in normalized:
            if deduplicated and candle["timestamp"] == deduplicated[-1]["timestamp"]:
                if candle != deduplicated[-1]:
                    raise ValueError("Conflicting historical candle timestamps")
                continue
            deduplicated.append(candle)
        completed = [
            candle for candle in deduplicated
            if candle["timestamp"] + interval_ms <= end_ms
        ]
        if len(completed) != expected:
            raise ValueError(
                "Incomplete historical candle range: "
                f"expected {expected}, received {len(completed)}"
            )
        for previous, current in zip(completed, completed[1:]):
            if current["timestamp"] - previous["timestamp"] != interval_ms:
                raise ValueError("Historical candle range contains a missing interval")
        return completed

    async def mark_price(self, symbol: str) -> dict:
        if not self._valid_symbol(symbol):
            raise ValueError("Invalid KuCoin futures symbol")
        data = await self._get(f"/api/v1/mark-price/{symbol}/current")
        if not isinstance(data, dict) or data.get("symbol") != symbol:
            raise ValueError("Malformed KuCoin mark-price response")
        try:
            mark = float(data["value"])
            index = float(data["indexPrice"])
            timestamp = int(data["timePoint"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Malformed KuCoin mark-price values") from exc
        if not all(math.isfinite(value) and value > 0 for value in (mark, index)):
            raise ValueError("Invalid KuCoin mark or index price")
        now_ms = time.time_ns() // 1_000_000
        if timestamp <= 0 or timestamp > now_ms + 5_000 or now_ms - timestamp > 10_000:
            raise ValueError("Stale or future KuCoin mark price")
        return {
            "symbol": symbol,
            "mark_price": mark,
            "index_price": index,
            "timestamp": timestamp,
        }

    async def funding_rate(self, symbol: str) -> dict:
        if not self._valid_symbol(symbol):
            raise ValueError("Invalid KuCoin futures symbol")
        data = await self._get(f"/api/v1/funding-rate/{symbol}/current")
        if not isinstance(data, dict):
            raise ValueError("Malformed KuCoin funding-rate response")
        try:
            rate = float(data["value"])
            interval_ms = int(data["granularity"])
            funding_time = int(data["fundingTime"])
            predicted_raw = data.get("predictedValue")
            predicted = float(predicted_raw) if predicted_raw is not None else None
        except (KeyError, TypeError, ValueError) as exc:
            fields = ",".join(sorted(data.keys()))
            raise ValueError(
                f"Malformed KuCoin funding-rate values; fields={fields}"
            ) from exc
        if (
            not math.isfinite(rate)
            or (predicted is not None and not math.isfinite(predicted))
            or interval_ms <= 0
        ):
            raise ValueError("Invalid KuCoin funding-rate values")
        return {
            "symbol": symbol,
            "funding_rate": rate,
            "predicted_funding_rate": predicted,
            "funding_interval_ms": interval_ms,
            "next_funding_time": funding_time,
        }

    async def order_book(self, symbol: str, depth: int = 20) -> dict:
        if not self._valid_symbol(symbol):
            raise ValueError("Invalid KuCoin futures symbol")
        if depth not in (20, 100):
            raise ValueError("KuCoin order-book depth must be 20 or 100")
        data = await self._get(f"/api/v1/level2/depth{depth}", {"symbol": symbol})
        if not isinstance(data, dict) or data.get("symbol") != symbol:
            raise ValueError("Malformed KuCoin order-book response")
        bids_raw, asks_raw = data.get("bids"), data.get("asks")
        if not isinstance(bids_raw, list) or not isinstance(asks_raw, list):
            raise ValueError("Malformed KuCoin order-book sides")

        def normalize_levels(rows, side):
            levels = []
            for row in rows:
                if not isinstance(row, list) or len(row) < 2:
                    raise ValueError("Malformed KuCoin order-book level")
                price = self._positive_number(row[0], "order-book price")
                size = self._positive_number(row[1], "order-book size")
                levels.append({"price": price, "size_contracts": size})
            if not levels:
                raise ValueError("Empty KuCoin order-book side")
            prices = [level["price"] for level in levels]
            expected = sorted(prices, reverse=(side == "bids"))
            if prices != expected:
                raise ValueError("Unordered KuCoin order-book levels")
            return levels

        bids = normalize_levels(bids_raw, "bids")
        asks = normalize_levels(asks_raw, "asks")
        if bids[0]["price"] >= asks[0]["price"]:
            raise ValueError("Crossed or invalid KuCoin order book")
        bid_size = sum(level["size_contracts"] for level in bids)
        ask_size = sum(level["size_contracts"] for level in asks)
        total = bid_size + ask_size
        try:
            sequence = int(data["sequence"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Malformed KuCoin order-book sequence") from exc
        timestamp_ns = self._timestamp_ns(data.get("ts"))
        now_ns = time.time_ns()
        if timestamp_ns > now_ns + 5_000_000_000 or now_ns - timestamp_ns > 60_000_000_000:
            raise ValueError("Stale or future KuCoin order-book snapshot")
        mid = (bids[0]["price"] + asks[0]["price"]) / 2
        return {
            "symbol": symbol,
            "depth": depth,
            "sequence": sequence,
            "timestamp_ns": timestamp_ns,
            "timestamp_ms": timestamp_ns // 1_000_000,
            "best_bid": bids[0]["price"],
            "best_ask": asks[0]["price"],
            "spread": asks[0]["price"] - bids[0]["price"],
            "mid_price": mid,
            "bid_size_contracts": bid_size,
            "ask_size_contracts": ask_size,
            "imbalance": (bid_size - ask_size) / total,
            "bids": bids,
            "asks": asks,
            "warning": "Single REST snapshot only; not a live order-flow or queue-position feed.",
        }

    async def recent_trades(self, symbol: str) -> dict:
        if not self._valid_symbol(symbol):
            raise ValueError("Invalid KuCoin futures symbol")
        data = await self._get("/api/v1/trade/history", {"symbol": symbol})
        if not isinstance(data, list) or not data:
            raise ValueError("Unexpected or empty KuCoin recent-trades response")
        trades = []
        for item in data:
            if not isinstance(item, dict) or item.get("side") not in ("buy", "sell"):
                raise ValueError("Malformed KuCoin recent trade")
            price = self._positive_number(item.get("price"), "trade price")
            size = self._positive_number(item.get("size"), "trade size")
            timestamp_ns = self._timestamp_ns(item.get("ts"))
            trades.append({
                "trade_id": str(item.get("tradeId", "")),
                "side": item["side"],
                "price": price,
                "size_contracts": size,
                "timestamp_ns": timestamp_ns,
                "timestamp_ms": timestamp_ns // 1_000_000,
            })
        trades.sort(key=lambda item: item["timestamp_ns"])
        now_ns = time.time_ns()
        if (
            trades[-1]["timestamp_ns"] > now_ns + 5_000_000_000
            or now_ns - trades[-1]["timestamp_ns"] > 300_000_000_000
        ):
            raise ValueError("Stale or future KuCoin recent-trades sample")
        buy_size = sum(item["size_contracts"] for item in trades if item["side"] == "buy")
        sell_size = sum(item["size_contracts"] for item in trades if item["side"] == "sell")
        return {
            "symbol": symbol,
            "trade_count": len(trades),
            "buy_size_contracts": buy_size,
            "sell_size_contracts": sell_size,
            "sample_delta_contracts": buy_size - sell_size,
            "sample_delta_ratio": (
                (buy_size - sell_size) / (buy_size + sell_size)
                if buy_size + sell_size else 0.0
            ),
            "trades": trades,
            "warning": "Last 100 public trades only; sample delta is not cumulative CVD.",
        }

    async def funding_history(
        self, symbol: str, start_ms: int, end_ms: int
    ) -> list[dict]:
        if not self._valid_symbol(symbol):
            raise ValueError("Invalid KuCoin futures symbol")
        if start_ms <= 0 or end_ms <= start_ms:
            raise ValueError("Invalid KuCoin funding-history time range")
        if end_ms - start_ms > 90 * 24 * 60 * 60 * 1000:
            raise ValueError("Funding-history range cannot exceed 90 days")

        # Split long windows into bounded requests. This avoids relying on
        # undocumented response-size behavior for multi-week research ranges.
        chunk_ms = 7 * 24 * 60 * 60 * 1000
        normalized = []
        seen_timestamps = set()
        cursor = start_ms
        while cursor <= end_ms:
            chunk_end = min(end_ms, cursor + chunk_ms - 1)
            data = await self._get(
                "/api/v1/contract/funding-rates",
                {"symbol": symbol, "from": cursor, "to": chunk_end},
            )
            if not isinstance(data, list):
                raise ValueError("Unexpected KuCoin public funding-history response")

            for item in data:
                if not isinstance(item, dict) or item.get("symbol") != symbol:
                    raise ValueError("Malformed KuCoin public funding-history record")
                try:
                    rate = float(item["fundingRate"])
                    timestamp = int(item["timepoint"])
                except (KeyError, TypeError, ValueError) as exc:
                    raise ValueError("Malformed KuCoin public funding-history values") from exc
                if not math.isfinite(rate) or timestamp <= 0:
                    raise ValueError("Invalid KuCoin public funding-history values")
                if not cursor <= timestamp <= chunk_end:
                    raise ValueError("KuCoin funding-history timestamp is outside requested chunk")
                if timestamp in seen_timestamps:
                    raise ValueError("Duplicate KuCoin funding-history timestamp")
                seen_timestamps.add(timestamp)
                normalized.append({
                    "symbol": symbol,
                    "funding_rate": rate,
                    "timestamp": timestamp,
                })
            cursor = chunk_end + 1

        normalized.sort(key=lambda item: item["timestamp"])
        return normalized
