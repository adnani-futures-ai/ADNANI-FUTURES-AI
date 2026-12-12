from fastapi import FastAPI
from adnani.routes import health, market, signals, telegram

app = FastAPI(
    title="ADNANI FUTURES AI",
    version="0.1.0",
    description="Signal-only market research API. Exchange order execution is not implemented.",
)
app.include_router(health.router)
app.include_router(market.router, prefix="/api/v1")
app.include_router(signals.router, prefix="/api/v1")
app.include_router(telegram.router, prefix="/api/v1")
