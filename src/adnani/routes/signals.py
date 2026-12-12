from fastapi import APIRouter, HTTPException, Query

from adnani.engine.signal import build_signal
from adnani.services.toobit import ToobitPublicMarketData

router = APIRouter(tags=["signals"])
provider = ToobitPublicMarketData()


@router.get("/signals/evaluate")
async def evaluate(
    symbol: str = Query(pattern=r"^[A-Z0-9]+-SWAP-USDT$"),
    interval: str = Query("1h", pattern=r"^(15m|1h|4h|1d)$"),
):
    try:
        candles = await provider.candles(symbol, interval, 120)
        return build_signal(symbol, interval, candles)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
