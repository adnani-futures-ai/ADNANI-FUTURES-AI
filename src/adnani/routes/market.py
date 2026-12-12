from fastapi import APIRouter, HTTPException, Query

from adnani.services.toobit import ToobitPublicMarketData

router = APIRouter(tags=["market"])
provider = ToobitPublicMarketData()


@router.get("/market/candles")
async def candles(
    symbol: str = Query(pattern=r"^[A-Z0-9]+-SWAP-USDT$"),
    interval: str = Query("1h", pattern=r"^(5m|15m|1h|4h|1d)$"),
    limit: int = Query(100, ge=20, le=500),
):
    try:
        return await provider.candles(symbol, interval, limit)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
