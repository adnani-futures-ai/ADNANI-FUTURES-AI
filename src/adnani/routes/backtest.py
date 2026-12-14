import asyncio
import math

from fastapi import APIRouter, HTTPException, Query
import httpx

from adnani.config import settings
from adnani.engine.backtest import run_backtest
from adnani.services.kucoin import KuCoinPublicMarketData

router = APIRouter(tags=["backtest"])
provider = KuCoinPublicMarketData()
BASE_INTERVAL_MS = 900_000
HIGHER_TIMEFRAMES = {
    "1h": {"interval_ms": 3_600_000},
    "4h": {"interval_ms": 14_400_000},
}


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
    limit: int = Query(500, ge=300, le=500),
    slippage_bps: float = Query(2.0, ge=0, le=100),
):
    try:
        contracts, base_candles, candles_1h, candles_4h = await asyncio.gather(
            provider.active_contracts(),
            provider.candles(symbol, "15m", limit),
            provider.candles(symbol, "1h", 500),
            provider.candles(symbol, "4h", 500),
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
            base_candles[0]["timestamp"],
            base_candles[-1]["timestamp"],
        )
        if not funding:
            raise ValueError("No historical public funding records for selected candle window")

        higher = {
            "1h": {
                "candles": candles_1h,
                "interval_ms": HIGHER_TIMEFRAMES["1h"]["interval_ms"],
            },
            "4h": {
                "candles": candles_4h,
                "interval_ms": HIGHER_TIMEFRAMES["4h"]["interval_ms"],
            },
        }
        parameters = {
            "fee_bps": fee_rate * 10_000,
            "slippage_bps": slippage_bps,
            "risk_fraction": settings.risk_per_trade_percent / 100,
            "contract_multiplier": multiplier,
            "lot_size": lot_size,
            "max_leverage": min(contract_max_leverage, settings.max_backtest_leverage),
            "expected_interval_ms": BASE_INTERVAL_MS,
            "max_position_notional": max_position_notional,
            "max_contracts": max_contracts,
        }
        full_mtf = run_backtest(
            base_candles,
            funding_history=funding,
            strategy="multi_timeframe_structure",
            higher_timeframes=higher,
            **parameters,
        )
        full_structure = run_backtest(
            base_candles,
            funding_history=funding,
            strategy="price_structure",
            **parameters,
        )
        full_ema = run_backtest(
            base_candles,
            funding_history=funding,
            strategy="ema_baseline",
            **parameters,
        )

        split_index = int(len(base_candles) * 0.7)
        training_candles = base_candles[:split_index]
        test_candles = base_candles[split_index - 60:]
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

        in_mtf = run_backtest(
            training_candles,
            funding_history=training_funding,
            strategy="multi_timeframe_structure",
            higher_timeframes=higher,
            **parameters,
        )
        out_mtf = run_backtest(
            test_candles,
            funding_history=test_funding,
            start_index=60,
            strategy="multi_timeframe_structure",
            higher_timeframes=higher,
            **parameters,
        )
        in_structure = run_backtest(
            training_candles,
            funding_history=training_funding,
            strategy="price_structure",
            **parameters,
        )
        out_structure = run_backtest(
            test_candles,
            funding_history=test_funding,
            start_index=60,
            strategy="price_structure",
            **parameters,
        )
        in_ema = run_backtest(
            training_candles,
            funding_history=training_funding,
            strategy="ema_baseline",
            **parameters,
        )
        out_ema = run_backtest(
            test_candles,
            funding_history=test_funding,
            start_index=60,
            strategy="ema_baseline",
            **parameters,
        )
        return {
            "symbol": symbol,
            "base_timeframe": "15m",
            "higher_timeframes": ["1h", "4h"],
            "fee_source": "KuCoin active-contract takerFeeRate",
            "funding_source": "KuCoin public funding history",
            **full_mtf,
            "chronological_holdout": {
                "split": "70% earlier candles / 30% later candles",
                "split_timestamp": base_candles[split_index]["timestamp"],
                "warmup_bars_for_out_of_sample": 60,
                "parameters_changed_after_split": False,
                "multi_timeframe_structure": {
                    "full_sample": _summary(full_mtf),
                    "in_sample": _summary(in_mtf),
                    "out_of_sample": _summary(out_mtf),
                },
                "single_timeframe_structure": {
                    "full_sample": _summary(full_structure),
                    "in_sample": _summary(in_structure),
                    "out_of_sample": _summary(out_structure),
                },
                "ema_baseline_comparator": {
                    "full_sample": _summary(full_ema),
                    "in_sample": _summary(in_ema),
                    "out_of_sample": _summary(out_ema),
                },
                "warning": (
                    "Fixed-parameter chronological holdout only; it is not a walk-forward "
                    "optimization and does not establish future profitability."
                ),
            },
        }
    except (KeyError, TypeError, ValueError, httpx.HTTPError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
