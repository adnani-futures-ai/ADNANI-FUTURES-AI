import asyncio
import math

from fastapi import APIRouter, HTTPException, Query
import httpx

from adnani.config import settings
from adnani.engine.backtest import run_backtest
from adnani.services.kucoin import KuCoinPublicMarketData

router = APIRouter(tags=["backtest"])
provider = KuCoinPublicMarketData()
INTERVAL_MS = {"15m": 900_000, "1h": 3_600_000, "4h": 14_400_000}


def _summary(result: dict) -> dict:
    fields = (
        "status", "candles", "trades", "wins", "losses", "win_rate_pct",
        "profit_factor", "expectancy_r", "net_pnl", "net_return_pct",
        "max_drawdown_pct", "funding_data_points", "funding_events_applied",
    )
    return {key: result[key] for key in fields}


@router.get("/backtest/run")
async def run_symbol_backtest(
    symbol: str = Query(pattern=r"^[A-Z0-9]+USDTM$"),
    interval: str = Query("1h", pattern=r"^(15m|1h|4h)$"),
    limit: int = Query(500, ge=300, le=500),
    slippage_bps: float = Query(2.0, ge=0, le=100),
):
    try:
        contracts, candles = await asyncio.gather(
            provider.active_contracts(),
            provider.candles(symbol, interval, limit),
        )
        contract = next((item for item in contracts if item.get("symbol") == symbol), None)
        if contract is None:
            raise ValueError("Contract is not currently active on KuCoin")

        multiplier = float(contract["multiplier"])
        lot_size = float(contract["lotSize"])
        contract_max_leverage = float(contract["maxLeverage"])
        fee_rate = float(contract["takerFeeRate"])
        max_position_notional = float(contract["maxRiskLimit"])
        max_contracts = float(contract["marketMaxOrderQty"])
        values = (
            multiplier,
            lot_size,
            contract_max_leverage,
            fee_rate,
            max_position_notional,
            max_contracts,
        )
        if not all(math.isfinite(value) for value in values):
            raise ValueError("KuCoin contract metadata contains non-finite values")
        if (
            multiplier <= 0
            or lot_size <= 0
            or contract_max_leverage < 1
            or fee_rate < 0
            or max_position_notional <= 0
            or max_contracts <= 0
        ):
            raise ValueError("KuCoin contract metadata contains invalid sizing values")

        funding = await provider.funding_history(
            symbol,
            candles[0]["timestamp"],
            candles[-1]["timestamp"],
        )
        if not funding:
            raise ValueError("No historical public funding records for selected candle window")

        parameters = {
            "fee_bps": fee_rate * 10_000,
            "slippage_bps": slippage_bps,
            "risk_fraction": settings.risk_per_trade_percent / 100,
            "contract_multiplier": multiplier,
            "lot_size": lot_size,
            "max_leverage": min(contract_max_leverage, settings.max_backtest_leverage),
            "expected_interval_ms": INTERVAL_MS[interval],
            "max_position_notional": max_position_notional,
            "max_contracts": max_contracts,
        }
        full = run_backtest(candles, funding_history=funding, **parameters)

        split_index = int(len(candles) * 0.7)
        training_candles = candles[:split_index]
        test_candles = candles[split_index - 60:]
        training_funding = [
            item for item in funding
            if training_candles[0]["timestamp"] <= item["timestamp"]
            <= training_candles[-1]["timestamp"]
        ]
        test_funding = [
            item for item in funding
            if test_candles[0]["timestamp"] <= item["timestamp"]
            <= test_candles[-1]["timestamp"]
        ]
        if not training_funding or not test_funding:
            raise ValueError("Funding history does not cover both chronological test windows")

        in_sample = run_backtest(
            training_candles,
            funding_history=training_funding,
            **parameters,
        )
        out_sample = run_backtest(
            test_candles,
            funding_history=test_funding,
            start_index=60,
            **parameters,
        )
        return {
            "symbol": symbol,
            "interval": interval,
            "fee_source": "KuCoin active-contract takerFeeRate",
            "funding_source": "KuCoin public funding history",
            **full,
            "chronological_holdout": {
                "split": "70% earlier candles / 30% later candles",
                "split_timestamp": candles[split_index]["timestamp"],
                "warmup_bars_for_out_of_sample": 60,
                "parameters_changed_after_split": False,
                "in_sample": _summary(in_sample),
                "out_of_sample": _summary(out_sample),
                "warning": (
                    "Fixed-parameter chronological holdout only; it is not a walk-forward "
                    "optimization and does not establish future profitability."
                ),
            },
        }
    except (KeyError, TypeError, ValueError, httpx.HTTPError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
