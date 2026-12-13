from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import httpx
import time

import pytest

from adnani.services.kucoin import KuCoinPublicMarketData


def _rows(count=65):
    now = int(datetime.now(timezone.utc).timestamp() * 1000)
    step = 60 * 60_000
    start = now - (count - 1) * step
    return [[start + i * step, 100, 102, 99, 101, 12, 1200] for i in range(count)]


@pytest.mark.asyncio
async def test_candles_normalize_and_use_kucoin_params():
    provider = KuCoinPublicMarketData()
    with patch.object(provider, "_get", new=AsyncMock(return_value=_rows())) as get:
        result = await provider.candles("XBTUSDTM", "1h", 60)
    assert len(result) == 60
    assert result[-1]["close"] == 101
    args = get.await_args
    assert args.args[0] == "/api/v1/kline/query"
    assert args.args[1]["symbol"] == "XBTUSDTM"
    assert args.args[1]["granularity"] == 60
    assert get.await_count == 2
    assert args.args[1]["to"] > 0
    assert args.args[1]["from"] < args.args[1]["to"]


@pytest.mark.asyncio
async def test_candles_retries_rate_limited_page_without_losing_history():
    provider = KuCoinPublicMarketData()
    rows = _rows(count=65)
    rate_limited = httpx.HTTPStatusError(
        "rate limited",
        request=httpx.Request("GET", "https://api-futures.kucoin.com/api/v1/kline/query"),
        response=httpx.Response(429),
    )
    with (
        patch.object(
            provider, "_get", new=AsyncMock(side_effect=[rate_limited, rows, rows])
        ) as get,
        patch("adnani.services.kucoin.asyncio.sleep", new=AsyncMock()) as sleep,
    ):
        result = await provider.candles("XBTUSDTM", "1h", 60)

    assert len(result) == 60
    assert get.await_count == 3
    sleep.assert_awaited_once_with(1)


@pytest.mark.asyncio
async def test_candles_fetch_three_bounded_pages_for_smart_money_warmup():
    provider = KuCoinPublicMarketData()
    rows = _rows(count=155)
    with patch.object(provider, "_get", new=AsyncMock(return_value=rows)) as get:
        result = await provider.candles("XBTUSDTM", "1h", 150)

    assert len(result) == 150
    assert all(
        current["timestamp"] - previous["timestamp"] == 60 * 60_000
        for previous, current in zip(result, result[1:])
    )
    assert get.await_count == 3
    assert all(
        call.args[1]["to"] > call.args[1]["from"]
        for call in get.await_args_list
    )


@pytest.mark.asyncio
async def test_active_contracts_only_usdtm_open_contracts():
    provider = KuCoinPublicMarketData()
    payload = [
        {"symbol": "XBTUSDTM", "quoteCurrency": "USDT", "settleCurrency": "USDT", "status": "Open"},
        {"symbol": "XBTUSDM", "quoteCurrency": "USD", "settleCurrency": "XBT", "status": "Open"},
        {"symbol": "ETHUSDTM", "quoteCurrency": "USDT", "settleCurrency": "USDT", "status": "Open"},
        {
            "symbol": "OLDUSDTM",
            "quoteCurrency": "USDT",
            "settleCurrency": "USDT",
            "status": "DeListing",
        },
    ]
    with patch.object(provider, "_get", new=AsyncMock(return_value=payload)):
        result = await provider.active_contracts()
    assert [x["symbol"] for x in result] == ["ETHUSDTM", "XBTUSDTM"]


@pytest.mark.asyncio
async def test_rejects_non_kucoin_symbols_and_bad_intervals():
    provider = KuCoinPublicMarketData()
    with pytest.raises(ValueError):
        await provider.candles("BTC-SWAP-USDT", "1h", 60)
    with pytest.raises(ValueError):
        await provider.candles("XBTUSDTM", "2h", 60)


@pytest.mark.asyncio
async def test_rejects_bad_ohlc():
    provider = KuCoinPublicMarketData()
    rows = _rows()
    rows[-2] = [rows[-2][0], 100, 98, 99, 101, 1]
    with patch.object(provider, "_get", new=AsyncMock(return_value=rows)):
        with pytest.raises(ValueError):
            await provider.candles("XBTUSDTM", "1h", 60)


@pytest.mark.asyncio
async def test_rejects_stale_candles():
    provider = KuCoinPublicMarketData()
    rows = _rows()
    old = int(datetime(2020, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
    for i, row in enumerate(rows):
        row[0] = old + i * 60 * 60_000
    with patch.object(provider, "_get", new=AsyncMock(return_value=rows)):
        with pytest.raises(ValueError, match="insufficient KuCoin candle response"):
            await provider.candles("XBTUSDTM", "1h", 60)


@pytest.mark.asyncio
async def test_mark_price_is_normalized():
    provider = KuCoinPublicMarketData()
    payload = {
        "symbol": "XBTUSDTM",
        "value": "65000",
        "indexPrice": "64990",
        "timePoint": time.time_ns() // 1_000_000,
    }
    with patch.object(provider, "_get", new=AsyncMock(return_value=payload)):
        result = await provider.mark_price("XBTUSDTM")
    assert result["mark_price"] == 65000
    assert result["index_price"] == 64990


@pytest.mark.asyncio
async def test_mark_price_rejects_stale_snapshot():
    provider = KuCoinPublicMarketData()
    payload = {
        "symbol": "XBTUSDTM",
        "value": "65000",
        "indexPrice": "64990",
        "timePoint": int(time.time() * 1000) - 11_000,
    }
    with patch.object(provider, "_get", new=AsyncMock(return_value=payload)):
        with pytest.raises(ValueError, match="Stale"):
            await provider.mark_price("XBTUSDTM")


@pytest.mark.asyncio
async def test_funding_rate_is_normalized_and_can_be_negative():
    provider = KuCoinPublicMarketData()
    payload = {
        "symbol": ".XBTUSDTMFPI8H",
        "value": "-0.0001",
        "predictedValue": "-0.0002",
        "granularity": 28_800_000,
        "fundingTime": 123456,
    }
    with patch.object(provider, "_get", new=AsyncMock(return_value=payload)):
        result = await provider.funding_rate("XBTUSDTM")
    assert result["funding_rate"] == -0.0001
    assert result["predicted_funding_rate"] == -0.0002
    assert result["funding_interval_ms"] == 28_800_000


@pytest.mark.asyncio
async def test_order_book_normalizes_and_calculates_imbalance():
    provider = KuCoinPublicMarketData()
    payload = {
        "symbol": "XBTUSDTM",
        "sequence": 123,
        "ts": time.time_ns(),
        "bids": [[100, 3], [99, 2]],
        "asks": [[101, 1], [102, 2]],
    }
    with patch.object(provider, "_get", new=AsyncMock(return_value=payload)) as get:
        result = await provider.order_book("XBTUSDTM")
    assert get.await_args.args[0] == "/api/v1/level2/depth20"
    assert get.await_args.args[1] == {"symbol": "XBTUSDTM"}
    assert result["spread"] == 1
    assert result["bid_size_contracts"] == 5
    assert result["ask_size_contracts"] == 3
    assert result["imbalance"] == pytest.approx(0.25)


@pytest.mark.asyncio
async def test_order_book_rejects_crossed_book():
    provider = KuCoinPublicMarketData()
    payload = {
        "symbol": "XBTUSDTM",
        "sequence": 123,
        "ts": time.time_ns(),
        "bids": [[102, 3]],
        "asks": [[101, 1]],
    }
    with patch.object(provider, "_get", new=AsyncMock(return_value=payload)):
        with pytest.raises(ValueError, match="Crossed"):
            await provider.order_book("XBTUSDTM")


@pytest.mark.asyncio
async def test_recent_trades_calculate_sample_delta_not_cvd():
    provider = KuCoinPublicMarketData()
    payload = [
        {"tradeId": "2", "side": "sell", "price": "99", "size": 2, "ts": time.time_ns()},
        {
            "tradeId": "1",
            "side": "buy",
            "price": "100",
            "size": 5,
            "ts": time.time_ns() - 1_000_000,
        },
    ]
    with patch.object(provider, "_get", new=AsyncMock(return_value=payload)) as get:
        result = await provider.recent_trades("XBTUSDTM")
    assert get.await_args.args[0] == "/api/v1/trade/history"
    assert get.await_args.args[1] == {"symbol": "XBTUSDTM"}
    assert result["buy_size_contracts"] == 5
    assert result["sell_size_contracts"] == 2
    assert result["sample_delta_contracts"] == 3
    assert result["trades"][0]["trade_id"] == "1"


@pytest.mark.asyncio
async def test_recent_trades_reject_invalid_side():
    provider = KuCoinPublicMarketData()
    payload = [
        {"side": "unknown", "price": "99", "size": 2, "ts": 1_729_166_101_216_000_000}
    ]
    with patch.object(provider, "_get", new=AsyncMock(return_value=payload)):
        with pytest.raises(ValueError):
            await provider.recent_trades("XBTUSDTM")


@pytest.mark.asyncio
async def test_incomplete_latest_candle_is_excluded():
    provider = KuCoinPublicMarketData()
    rows = _rows()
    with patch.object(provider, "_get", new=AsyncMock(return_value=rows)):
        result = await provider.candles("XBTUSDTM", "1h", 60)
    assert len(result) == 60
    assert result[-1]["timestamp"] < rows[-1][0]



@pytest.mark.asyncio
async def test_candles_normalize_kucoin_second_timestamps_to_milliseconds():
    provider = KuCoinPublicMarketData()
    rows = _rows()
    for row in rows:
        row[0] //= 1000
    with patch.object(provider, "_get", new=AsyncMock(return_value=rows)):
        result = await provider.candles("XBTUSDTM", "1h", 60)
    assert len(result) == 60
    assert result[-1]["timestamp"] > 1_000_000_000_000
    assert result[-1]["timestamp"] - result[-2]["timestamp"] == 3_600_000

@pytest.mark.asyncio
async def test_order_book_rejects_stale_snapshot():
    provider = KuCoinPublicMarketData()
    payload = {
        "symbol": "XBTUSDTM",
        "sequence": 123,
        "ts": time.time_ns() - 61_000_000_000,
        "bids": [[100, 3]],
        "asks": [[101, 1]],
    }
    with patch.object(provider, "_get", new=AsyncMock(return_value=payload)):
        with pytest.raises(ValueError, match="Stale"):
            await provider.order_book("XBTUSDTM")


@pytest.mark.asyncio
async def test_recent_trades_reject_stale_sample():
    provider = KuCoinPublicMarketData()
    payload = [
        {
            "tradeId": "old",
            "side": "buy",
            "price": "100",
            "size": 1,
            "ts": time.time_ns() - 301_000_000_000,
        }
    ]
    with patch.object(provider, "_get", new=AsyncMock(return_value=payload)):
        with pytest.raises(ValueError, match="Stale"):
            await provider.recent_trades("XBTUSDTM")



@pytest.mark.asyncio
async def test_funding_rate_allows_missing_optional_prediction():
    provider = KuCoinPublicMarketData()
    payload = {
        "symbol": ".XBTUSDTMFPI8H",
        "value": "0.0001",
        "granularity": 28_800_000,
        "fundingTime": 123456,
    }
    with patch.object(provider, "_get", new=AsyncMock(return_value=payload)):
        result = await provider.funding_rate("XBTUSDTM")
    assert result["funding_rate"] == 0.0001
    assert result["predicted_funding_rate"] is None

@pytest.mark.asyncio
async def test_candles_range_fetches_aligned_historical_pages_and_rejects_gaps():
    provider = KuCoinPublicMarketData()
    interval = 60 * 60_000
    end = int(time.time() * 1000) // interval * interval
    start = end - 240 * interval
    rows = [
        [start + index * interval, 100, 102, 99, 101, 12, 1200]
        for index in range(240)
    ]
    with patch.object(provider, "_get", new=AsyncMock(return_value=rows)) as get:
        result = await provider.candles_range("XBTUSDTM", "1h", start, end)
    assert len(result) == 240
    assert result[0]["timestamp"] == start
    assert result[-1]["timestamp"] == end - interval
    assert get.await_count == 2
    assert get.await_args_list[0].args[1]["from"] == start
    assert get.await_args_list[0].args[1]["to"] == start + 180 * interval - 1
    assert get.await_args_list[-1].args[1]["to"] == end - 1

    missing = rows[:20] + rows[21:]
    with patch.object(provider, "_get", new=AsyncMock(return_value=missing)):
        with pytest.raises(ValueError, match="Incomplete historical candle range"):
            await provider.candles_range("XBTUSDTM", "1h", start, end)


@pytest.mark.asyncio
async def test_candles_range_rejects_unaligned_and_oversized_windows():
    provider = KuCoinPublicMarketData()
    interval = 60 * 60_000
    end = int(time.time() * 1000) // interval * interval
    start = end - 100 * interval
    with pytest.raises(ValueError, match="aligned"):
        await provider.candles_range("XBTUSDTM", "1h", start + 1, end)
    with pytest.raises(ValueError, match="configured bar limit"):
        await provider.candles_range("XBTUSDTM", "1h", end - 200 * interval, end, max_bars=100)
