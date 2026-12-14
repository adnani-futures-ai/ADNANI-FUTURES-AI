import asyncio

from fastapi import APIRouter, HTTPException, Query
import httpx

from adnani.services.kucoin import KuCoinPublicMarketData
from adnani.services.scanner import MarketScanner

router = APIRouter(tags=["market"])
provider = KuCoinPublicMarketData()
scanner = MarketScanner(provider)


@router.get("/market/contracts")
async def active_contracts():
    try:
        return await provider.active_contracts()
    except (ValueError, httpx.HTTPError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/market/candles")
async def candles(
    symbol: str = Query(pattern=r"^[A-Z0-9]+USDTM$"),
    interval: str = Query("1h", pattern=r"^(5m|15m|1h|4h|1d)$"),
    limit: int = Query(150, ge=60, le=500),
):
    try:
        return await provider.candles(symbol, interval, limit)
    except (ValueError, httpx.HTTPError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/market/metrics")
async def market_metrics(symbol: str = Query(pattern=r"^[A-Z0-9]+USDTM$")):
    try:
        mark_price, funding_rate = await asyncio.gather(
            provider.mark_price(symbol),
            provider.funding_rate(symbol),
        )
        return {"mark_price": mark_price, "funding": funding_rate}
    except (ValueError, httpx.HTTPError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/market/orderbook")
async def order_book(
    symbol: str = Query(pattern=r"^[A-Z0-9]+USDTM$"),
    depth: int = Query(20, ge=20, le=100),
):
    if depth not in (20, 100):
        raise HTTPException(status_code=422, detail="Depth must be 20 or 100")
    try:
        return await provider.order_book(symbol, depth)
    except (ValueError, httpx.HTTPError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/market/trades")
async def recent_trades(symbol: str = Query(pattern=r"^[A-Z0-9]+USDTM$")):
    try:
        return await provider.recent_trades(symbol)
    except (ValueError, httpx.HTTPError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/market/scan")
async def scan_market(limit: int = Query(15, ge=1, le=50)):
    try:
        return await scanner.scan(limit)
    except (ValueError, httpx.HTTPError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
