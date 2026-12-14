from fastapi import APIRouter, HTTPException, Query
import httpx

from adnani.engine.signal import build_signal
from adnani.services.kucoin import KuCoinPublicMarketData

router = APIRouter(tags=["signals"])
provider = KuCoinPublicMarketData()


@router.get("/signals/evaluate")
async def evaluate(
    symbol: str = Query(pattern=r"^[A-Z0-9]+USDTM$"),
    interval: str = Query("1h", pattern=r"^(15m|1h|4h|1d)$"),
):
    try:
        candles = await provider.candles(symbol, interval, 150)
        return build_signal(symbol, interval, candles)
    except (ValueError, httpx.HTTPError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
