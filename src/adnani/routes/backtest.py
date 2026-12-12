from fastapi import APIRouter, HTTPException, Query
import httpx
import math

from adnani.engine.backtest import run_backtest
from adnani.services.kucoin import KuCoinPublicMarketData

router = APIRouter(tags=["backtest"])
provider = KuCoinPublicMarketData()


@router.get("/backtest/run")
async def run_symbol_backtest(
    symbol: str = Query(pattern=r"^[A-Z0-9]+USDTM$"),
    interval: str = Query("1h", pattern=r"^(15m|1h|4h|1d)$"),
    limit: int = Query(500, ge=100, le=500),
    slippage_bps: float = Query(2.0, ge=0, le=100),
):
    try:
        contracts, candles = await __load_inputs(symbol, interval, limit)
        contract = next((item for item in contracts if item.get("symbol") == symbol), None)
        if contract is None:
            raise ValueError("Contract is not currently active on KuCoin")
        fee_rate = float(contract["takerFeeRate"])
        if not math.isfinite(fee_rate) or fee_rate < 0:
            raise ValueError("KuCoin contract taker fee is invalid")
        result = run_backtest(
            candles,
            fee_bps=fee_rate * 10_000,
            slippage_bps=slippage_bps,
        )
        return {
            "symbol": symbol,
            "interval": interval,
            "fee_source": "KuCoin active-contract takerFeeRate",
            **result,
        }
    except (KeyError, TypeError, ValueError, httpx.HTTPError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


async def __load_inputs(symbol: str, interval: str, limit: int):
    contracts, candles = await __fetch(symbol, interval, limit)
    return contracts, candles


async def __fetch(symbol: str, interval: str, limit: int):
    import asyncio

    return await asyncio.gather(
        provider.active_contracts(),
        provider.candles(symbol, interval, limit),
    )
