from contextlib import asynccontextmanager

from fastapi import FastAPI

from adnani.database import Database
from adnani.routes import backtest, health, market, signals, telegram


@asynccontextmanager
async def lifespan(_: FastAPI):
    Database().initialize()
    yield


app = FastAPI(
    title="ADNANI FUTURES AI",
    version="0.1.0",
    description="Signal-only market research API. Exchange order execution is not implemented.",
    lifespan=lifespan,
)
app.include_router(health.router)
app.include_router(market.router, prefix="/api/v1")
app.include_router(signals.router, prefix="/api/v1")
app.include_router(backtest.router, prefix="/api/v1")
app.include_router(telegram.router, prefix="/api/v1")
