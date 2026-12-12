import argparse
import asyncio
import json
import math
from datetime import datetime, timezone

from adnani.config import settings
from adnani.engine.backtest import run_backtest
from adnani.services.kucoin import KuCoinPublicMarketData
from adnani.engine.statistics import bootstrap_mean_interval

FOLD_TEST_BARS = 960  # ten days of 15-minute bars per out-of-sample fold
FOLD_COUNT = 8  # eighty days across eight chronological out-of-sample regimes
HISTORY_DAYS = FOLD_COUNT * 10
WARMUP_BARS = 120
HIGHER_TIMEFRAME_WARMUP_BARS = 30
BASE_INTERVAL_MS = 15 * 60_000
HIGHER_TIMEFRAME_INTERVALS_MS = {"1h": 60 * 60_000, "4h": 4 * 60 * 60_000}
PIVOT_WINDOWS = (1, 2, 3, 4)
REWARD_RISK_MULTIPLES = (1.5, 1.8, 2.1)


def base_timeframe_history_start(end_ms: int) -> int:
    """Include all out-of-sample bars plus the pre-fold 15m warmup."""
    if not isinstance(end_ms, int) or end_ms <= 0 or end_ms % BASE_INTERVAL_MS:
        raise ValueError("Base-timeframe history end must be an aligned millisecond timestamp")
    required_bars = FOLD_COUNT * FOLD_TEST_BARS + WARMUP_BARS
    return end_ms - required_bars * BASE_INTERVAL_MS


def higher_timeframe_history_start(end_ms: int, interval_ms: int) -> int:
    """Include confirmed higher-timeframe history before the first OOS fold."""
    if interval_ms not in HIGHER_TIMEFRAME_INTERVALS_MS.values():
        raise ValueError("Unsupported higher-timeframe interval")
    earliest_test_start = end_ms - FOLD_COUNT * FOLD_TEST_BARS * BASE_INTERVAL_MS
    required_warmup_ms = HIGHER_TIMEFRAME_WARMUP_BARS * max(
        HIGHER_TIMEFRAME_INTERVALS_MS.values()
    )
    return ((earliest_test_start - required_warmup_ms) // interval_ms) * interval_ms


def summarize(result: dict) -> dict:
    history = result.get("trade_history", [])
    expectancy_interval = bootstrap_mean_interval(
        [trade["return_r"] for trade in history]
    )
    win_rate_interval = bootstrap_mean_interval(
        [1.0 if trade["net_pnl"] > 0 else 0.0 for trade in history]
    )
    return {
        "status": result["status"],
        "candles_including_warmup": result["candles"],
        "trades": result["trades"],
        "win_rate_pct": result["win_rate_pct"],
        "profit_factor": result["profit_factor"],
        "expectancy_r": result["expectancy_r"],
        "expectancy_r_ci95_moving_block": expectancy_interval,
        "win_rate_ci95_pct_moving_block": (
            {
                "lower": win_rate_interval["lower"] * 100,
                "upper": win_rate_interval["upper"] * 100,
                "confidence": win_rate_interval["confidence"],
                "sample_size": win_rate_interval["sample_size"],
                "method": win_rate_interval["method"],
            }
            if win_rate_interval else None
        ),
        "net_return_pct": result["net_return_pct"],
        "max_drawdown_pct": result["max_drawdown_pct"],
        "diagnostics": result["diagnostics"],
    }


async def main(symbol: str) -> int:
    provider = KuCoinPublicMarketData()
    contracts = await provider.active_contracts()
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    end_15m = now_ms // 900_000 * 900_000
    end_1h = now_ms // 3_600_000 * 3_600_000
    end_4h = now_ms // 14_400_000 * 14_400_000
    # The requested range must include both the 80 OOS days and the
    # 120 completed 15m warmup bars used before the first fold.
    history_start_15m = base_timeframe_history_start(end_15m)
    history_start_1h = higher_timeframe_history_start(
        end_1h, HIGHER_TIMEFRAME_INTERVALS_MS["1h"]
    )
    history_start_4h = higher_timeframe_history_start(
        end_4h, HIGHER_TIMEFRAME_INTERVALS_MS["4h"]
    )
    async def load_research_history(interval, start_ms, end_ms, max_bars):
        try:
            return await provider.candles_range(
                symbol, interval, start_ms, end_ms, max_bars=max_bars
            )
        except ValueError as exc:
            if not str(exc).startswith("Incomplete historical candle range:"):
                raise
            report = {
                "symbol": symbol,
                "verdict": "NOT_VALIDATED",
                "reason": "INCOMPLETE_HISTORICAL_MARKET_DATA",
                "interval": interval,
                "data_quality_error": str(exc),
                "limitations": [
                    "KuCoin did not return a complete continuous candle range.",
                    "Missing candles were not synthesized or forward-filled.",
                    "The affected research run was stopped before backtesting.",
                ],
            }
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return None

    candles = await load_research_history(
        "15m", history_start_15m, end_15m, 8_000
    )
    if candles is None:
        return 2
    one_hour = await load_research_history(
        "1h", history_start_1h, end_1h, 2_100
    )
    if one_hour is None:
        return 2
    four_hour = await load_research_history(
        "4h", history_start_4h, end_4h, 600
    )
    if four_hour is None:
        return 2
    contract = next((item for item in contracts if item.get("symbol") == symbol), None)
    if contract is None:
        raise RuntimeError(f"{symbol} is not an active KuCoin USDT-M contract.")
    minimum_candles = FOLD_TEST_BARS * FOLD_COUNT + WARMUP_BARS
    if len(candles) < minimum_candles:
        report = {
            "symbol": symbol,
            "verdict": "NOT_VALIDATED",
            "reason": "INSUFFICIENT_COMPLETED_15M_HISTORY",
            "required_completed_15m_candles": minimum_candles,
            "received_completed_15m_candles": len(candles),
            "first_candle_timestamp": candles[0]["timestamp"] if candles else None,
            "last_candle_timestamp": candles[-1]["timestamp"] if candles else None,
            "higher_timeframe_completed_candles": {
                "1h": len(one_hour),
                "4h": len(four_hour),
            },
            "limitations": [
                "The requested out-of-sample window could not be formed.",
                "No missing candles were synthesized or forward-filled.",
                "No strategy performance conclusion can be drawn from this run.",
            ],
        }
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2
    funding = await provider.funding_history(
        symbol, candles[0]["timestamp"], candles[-1]["timestamp"]
    )
    if not funding:
        report = {
            "symbol": symbol,
            "verdict": "NOT_VALIDATED",
            "reason": "NO_HISTORICAL_FUNDING_DATA",
            "candle_start_timestamp": candles[0]["timestamp"],
            "candle_end_timestamp": candles[-1]["timestamp"],
            "funding_records_received": 0,
            "limitations": [
                "Net futures performance cannot be evaluated without historical funding rates.",
                "No funding costs were estimated, omitted, or replaced with synthetic values.",
                "No strategy performance conclusion can be drawn from this run.",
            ],
        }
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2

    multiplier = float(contract["multiplier"])
    lot_size = float(contract["lotSize"])
    leverage = min(float(contract["maxLeverage"]), settings.max_backtest_leverage)
    fee_bps = float(contract["takerFeeRate"]) * 10_000
    max_notional = float(contract["maxRiskLimit"])
    max_contracts = float(contract["marketMaxOrderQty"])
    numeric = (multiplier, lot_size, leverage, fee_bps, max_notional, max_contracts)
    if not all(math.isfinite(value) for value in numeric) or min(
        multiplier, lot_size, leverage, max_notional, max_contracts
    ) <= 0:
        raise RuntimeError("KuCoin contract metadata failed validation.")

    higher = {
        "1h": {"candles": one_hour, "interval_ms": 3_600_000},
        "4h": {"candles": four_hour, "interval_ms": 14_400_000},
    }
    folds = []
    sensitivity = {
        (pivot, pivot, rr): []
        for pivot in PIVOT_WINDOWS
        for rr in REWARD_RISK_MULTIPLES
    }
    for fold_number in range(FOLD_COUNT):
        test_start = len(candles) - (FOLD_COUNT - fold_number) * FOLD_TEST_BARS
        test_end = test_start + FOLD_TEST_BARS
        segment_start = max(0, test_start - WARMUP_BARS)
        segment = candles[segment_start:test_end]
        segment_funding = [
            item for item in funding
            if segment[0]["timestamp"] <= item["timestamp"] <= segment[-1]["timestamp"]
        ]
        if len(segment) < WARMUP_BARS + FOLD_TEST_BARS or not segment_funding:
            report = {
                "symbol": symbol,
                "verdict": "NOT_VALIDATED",
                "reason": "INCOMPLETE_FOLD_RESEARCH_INPUTS",
                "fold": fold_number + 1,
                "required_warmup_and_test_candles": WARMUP_BARS + FOLD_TEST_BARS,
                "received_candles": len(segment),
                "funding_records_in_fold": len(segment_funding),
                "fold_start_timestamp": segment[0]["timestamp"] if segment else None,
                "fold_end_timestamp": segment[-1]["timestamp"] if segment else None,
                "available_funding_start": funding[0]["timestamp"] if funding else None,
                "available_funding_end": funding[-1]["timestamp"] if funding else None,
                "limitations": [
                    "Every chronological fold requires its own market warmup and funding observations.",
                    "Missing funding or candles were not synthesized or forward-filled.",
                    "No partial-fold performance was promoted as a complete validation result.",
                ],
            }
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 2
        common = {
            "fee_bps": fee_bps,
            "slippage_bps": 2.0,
            "risk_fraction": settings.risk_per_trade_percent / 100,
            "contract_multiplier": multiplier,
            "lot_size": lot_size,
            "max_leverage": leverage,
            "funding_history": segment_funding,
            "expected_interval_ms": 900_000,
            "max_position_notional": max_notional,
            "max_contracts": max_contracts,
            "start_index": WARMUP_BARS,
            "strategy": "multi_timeframe_structure",
            "higher_timeframes": higher,
        }
        baseline = run_backtest(
            segment, pivot_left_bars=2, pivot_right_bars=2,
            reward_risk_multiple=1.8, **common,
        )
        folds.append({
            "fold": fold_number + 1,
            "test_start": segment[WARMUP_BARS]["timestamp"],
            "test_end": segment[-1]["timestamp"],
            "baseline": summarize(baseline),
        })
        for pivot in PIVOT_WINDOWS:
            for rr in REWARD_RISK_MULTIPLES:
                result = run_backtest(
                    segment,
                    pivot_left_bars=pivot,
                    pivot_right_bars=pivot,
                    reward_risk_multiple=rr,
                    **common,
                )
                sensitivity[(pivot, pivot, rr)].append(summarize(result))

    parameter_results = []
    for (left, right, rr), fold_results in sensitivity.items():
        profitable = sum(
            1 for item in fold_results
            if item["net_return_pct"] is not None and item["net_return_pct"] > 0
        )
        enough_trades = sum(1 for item in fold_results if item["trades"] >= 30)
        parameter_results.append({
            "pivot_left_bars": left,
            "pivot_right_bars": right,
            "reward_risk_multiple": rr,
            "profitable_folds": profitable,
            "folds_with_30_or_more_trades": enough_trades,
            "fold_metrics": fold_results,
        })
    total_trades = sum(item["baseline"]["trades"] for item in folds)
    positive_folds = sum(1 for item in folds if item["baseline"]["net_return_pct"] > 0)
    report = {
        "symbol": symbol,
        "method": (
            f"{FOLD_COUNT} chronological ten-day rolling out-of-sample folds "
            f"across {HISTORY_DAYS} days; "
            "120 prior 15-minute candles and 30 prior completed 4-hour candles "
            "are warmup only."
        ),
        "data": {
            "15m_completed_candles": len(candles),
            "1h_completed_candles": len(one_hour),
            "4h_completed_candles": len(four_hour),
            "funding_records": len(funding),
        },
        "baseline": {
            "strategy": "4H/1H aligned 15M price structure",
            "pivot_window": [2, 2],
            "reward_risk_multiple": 1.8,
            "folds": folds,
            "total_out_of_sample_trades": total_trades,
            "profitable_folds": positive_folds,
        },
        "parameter_sensitivity": parameter_results,
        "verdict": (
            "NOT_VALIDATED"
            if total_trades < 100 or positive_folds < 2
            else "REQUIRES_INDEPENDENT_REPLICATION"
        ),
        "limitations": [
            f"The {HISTORY_DAYS}-day sample may not include multiple "
            "independent market regimes.",
            f"{FOLD_COUNT} ten-day folds are still a limited research sample, "
            "not a long-term validation window.",
            "Funding uses completed-candle-close proxy prices, not exact "
            "historical mark prices.",
            "Parameter grid is sensitivity analysis, not a fitted or "
            "optimized parameter selection.",
            "Data source and implementation are not independent; "
            "external replication is still required.",
            "No simulated result guarantees live execution performance.",
        ],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["verdict"] != "NOT_VALIDATED" else 2


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Rolling walk-forward and parameter sensitivity research."
    )
    parser.add_argument("symbol", nargs="?", default="XBTUSDTM")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main(args.symbol)))
