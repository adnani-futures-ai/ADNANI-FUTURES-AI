from unittest.mock import AsyncMock, patch

import pytest

from adnani.services.kucoin import KuCoinPublicMarketData


@pytest.mark.asyncio
async def test_public_funding_history_is_normalized_and_sorted():
    provider = KuCoinPublicMarketData()
    payload = [
        {"symbol": "XBTUSDTM", "fundingRate": "-0.0001", "timepoint": 3000},
        {"symbol": "XBTUSDTM", "fundingRate": "0.0002", "timepoint": 2000},
    ]
    with patch.object(provider, "_get", new=AsyncMock(return_value=payload)) as get:
        result = await provider.funding_history("XBTUSDTM", 1000, 4000)
    assert [item["timestamp"] for item in result] == [2000, 3000]
    assert result[0]["funding_rate"] == 0.0002
    assert result[1]["funding_rate"] == -0.0001
    assert get.await_args.args[0] == "/api/v1/contract/funding-rates"
    assert get.await_args.args[1] == {
        "symbol": "XBTUSDTM",
        "from": 1000,
        "to": 4000,
    }


@pytest.mark.asyncio
async def test_public_funding_history_paginates_long_ranges_without_gaps():
    provider = KuCoinPublicMarketData()
    day = 86_400_000
    start = 1_000
    end = start + 15 * day
    payloads = [
        [{"symbol": "XBTUSDTM", "fundingRate": "0.0001", "timepoint": start}],
        [{"symbol": "XBTUSDTM", "fundingRate": "0.0002", "timepoint": start + 7 * day}],
        [{"symbol": "XBTUSDTM", "fundingRate": "0.0003", "timepoint": start + 14 * day}],
    ]
    with patch.object(provider, "_get", new=AsyncMock(side_effect=payloads)) as get:
        result = await provider.funding_history("XBTUSDTM", start, end)

    assert [item["timestamp"] for item in result] == [
        start, start + 7 * day, start + 14 * day
    ]
    assert get.await_count == 3
    assert get.await_args_list[0].args[1] == {
        "symbol": "XBTUSDTM", "from": start, "to": start + 7 * day - 1
    }
    assert get.await_args_list[1].args[1] == {
        "symbol": "XBTUSDTM", "from": start + 7 * day, "to": start + 14 * day - 1
    }
    assert get.await_args_list[2].args[1] == {
        "symbol": "XBTUSDTM", "from": start + 14 * day, "to": end
    }


@pytest.mark.asyncio
async def test_public_funding_history_rejects_overlong_range():
    provider = KuCoinPublicMarketData()
    with pytest.raises(ValueError, match="90 days"):
        await provider.funding_history("XBTUSDTM", 1, 1 + 91 * 86_400_000)


@pytest.mark.asyncio
async def test_public_funding_history_rejects_duplicate_timestamps():
    provider = KuCoinPublicMarketData()
    payload = [
        {"symbol": "XBTUSDTM", "fundingRate": "0.0001", "timepoint": 2000},
        {"symbol": "XBTUSDTM", "fundingRate": "0.0002", "timepoint": 2000},
    ]
    with patch.object(provider, "_get", new=AsyncMock(return_value=payload)):
        with pytest.raises(ValueError, match="Duplicate"):
            await provider.funding_history("XBTUSDTM", 1000, 3000)


@pytest.mark.asyncio
async def test_public_funding_history_allows_empty_window():
    provider = KuCoinPublicMarketData()
    with patch.object(provider, "_get", new=AsyncMock(return_value=[])):
        assert await provider.funding_history("XBTUSDTM", 1000, 3000) == []
