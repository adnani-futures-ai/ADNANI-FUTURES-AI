from bisect import bisect_right
from statistics import mean, median
import math

from adnani.engine.structure import analyze_structure


def _ema_series(values: list[float], period: int) -> list[float | None]:
    if period < 1:
        raise ValueError("EMA period must be positive")
    result: list[float | None] = [None] * len(values)
    if len(values) < period:
        return result
    alpha = 2 / (period + 1)
    result[period - 1] = mean(values[:period])
    for index in range(period, len(values)):
        previous = result[index - 1]
        result[index] = alpha * values[index] + (1 - alpha) * previous
    return result


def _validate_candles(
    candles: list[dict],
) -> tuple[list[int], list[float], list[float], list[float]]:
    if len(candles) < 100:
        raise ValueError("At least 100 candles are required for this prototype backtest")
    timestamps, highs, lows, closes = [], [], [], []
    previous_timestamp = None
    for candle in candles:
        try:
            timestamp = int(candle["timestamp"])
            values = [float(candle[key]) for key in ("open", "high", "low", "close")]
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Malformed OHLC candle in backtest input") from exc
        if not all(math.isfinite(value) and value > 0 for value in values):
            raise ValueError("Backtest candles must contain finite positive OHLC values")
        open_price, high, low, close = values
        if high < max(open_price, close, low) or low > min(open_price, close, high):
            raise ValueError("Invalid OHLC range in backtest input")
        if previous_timestamp is not None and timestamp <= previous_timestamp:
            raise ValueError("Backtest candles must be strictly time-ordered")
        timestamps.append(timestamp)
        previous_timestamp = timestamp
        highs.append(high)
        lows.append(low)
        closes.append(close)
    return timestamps, highs, lows, closes


def _normalize_funding(
    funding_history: list[dict] | None,
    timestamps: list[int],
) -> list[dict]:
    if funding_history is None:
        return []
    normalized = []
    seen = set()
    for item in funding_history:
        try:
            timestamp = int(item["timestamp"])
            rate = float(item["funding_rate"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Malformed historical funding record") from exc
        if not math.isfinite(rate) or abs(rate) > 0.1:
            raise ValueError("Invalid historical funding rate")
        if not timestamps[0] <= timestamp <= timestamps[-1]:
            raise ValueError("Funding record falls outside backtest candle range")
        if timestamp in seen:
            raise ValueError("Duplicate historical funding timestamp")
        seen.add(timestamp)
        normalized.append({"timestamp": timestamp, "funding_rate": rate})
    return sorted(normalized, key=lambda item: item["timestamp"])


def run_backtest(
    candles: list[dict],
    *,
    fee_bps: float,
    slippage_bps: float = 2.0,
    risk_fraction: float = 0.01,
    initial_equity: float = 10_000.0,
    max_holding_bars: int = 48,
    contract_multiplier: float = 1.0,
    lot_size: float = 1.0,
    max_leverage: float = 20.0,
    funding_history: list[dict] | None = None,
    expected_interval_ms: int | None = None,
    max_position_notional: float | None = None,
    max_contracts: float | None = None,
    start_index: int = 60,
    strategy: str = "ema_baseline",
    higher_timeframes: dict | None = None,
    pivot_left_bars: int = 2,
    pivot_right_bars: int = 2,
    reward_risk_multiple: float = 1.8,
) -> dict:
    """Research baseline using linear USDT-M contract multipliers and historical funding."""
    timestamps, highs, lows, closes = _validate_candles(candles)
    numeric = [
        fee_bps,
        slippage_bps,
        risk_fraction,
        initial_equity,
        contract_multiplier,
        lot_size,
        max_leverage,
        reward_risk_multiple,
    ]
    if max_position_notional is not None:
        numeric.append(max_position_notional)
    if max_contracts is not None:
        numeric.append(max_contracts)
    if not all(math.isfinite(value) for value in numeric):
        raise ValueError("Backtest parameters must be finite")
    if not 0 <= fee_bps <= 100 or not 0 <= slippage_bps <= 100:
        raise ValueError("Fee and slippage must be between 0 and 100 basis points")
    if not 0 < risk_fraction <= 0.01:
        raise ValueError("Risk fraction must be greater than zero and at most 1%")
    if not 1 <= pivot_left_bars <= 5 or not 1 <= pivot_right_bars <= 5:
        raise ValueError("Pivot confirmation windows must be between 1 and 5 bars")
    if not 1.0 <= reward_risk_multiple <= 4.0:
        raise ValueError("Reward-to-risk multiple must be between 1 and 4")
    if initial_equity <= 0 or not 1 <= max_holding_bars <= 500:
        raise ValueError("Invalid equity or holding-period parameter")
    if contract_multiplier <= 0 or lot_size <= 0 or not 1 <= max_leverage <= 125:
        raise ValueError("Invalid contract multiplier, lot size or leverage cap")
    if max_position_notional is not None and max_position_notional <= 0:
        raise ValueError("Maximum position notional must be positive")
    if max_contracts is not None and max_contracts <= 0:
        raise ValueError("Maximum contract quantity must be positive")
    if not 60 <= start_index < len(candles) - 1:
        raise ValueError("Invalid backtest start index")
    if strategy not in ("ema_baseline", "price_structure", "multi_timeframe_structure"):
        raise ValueError("Unsupported backtest strategy")
    if strategy == "multi_timeframe_structure" and expected_interval_ms != 900_000:
        raise ValueError("Multi-timeframe structure backtest requires 15-minute candles")

    intervals = [b - a for a, b in zip(timestamps, timestamps[1:])]
    candle_interval_ms = int(median(intervals))
    if candle_interval_ms <= 0:
        raise ValueError("Invalid candle interval for funding alignment")
    if expected_interval_ms is not None:
        if expected_interval_ms <= 0 or any(
            gap > expected_interval_ms * 1.5 for gap in intervals
        ):
            raise ValueError("Candle history has missing intervals; backtest rejected")

    prepared_higher = {}
    if strategy == "multi_timeframe_structure":
        if not isinstance(higher_timeframes, dict):
            raise ValueError("Higher-timeframe candles are required for multi-timeframe backtest")
        required_intervals = {"1h": 3_600_000, "4h": 14_400_000}
        for timeframe, interval_ms in required_intervals.items():
            item = higher_timeframes.get(timeframe)
            if not isinstance(item, dict) or item.get("interval_ms") != interval_ms:
                raise ValueError(f"Missing or invalid {timeframe} candle configuration")
            higher_candles = item.get("candles")
            higher_timestamps, _, _, _ = _validate_candles(higher_candles)
            higher_gaps = [
                b - a for a, b in zip(higher_timestamps, higher_timestamps[1:])
            ]
            if any(gap > interval_ms * 1.5 for gap in higher_gaps):
                raise ValueError(f"{timeframe} candle history has missing intervals")
            prepared_higher[timeframe] = {
                "candles": higher_candles,
                "timestamps": higher_timestamps,
                "interval_ms": interval_ms,
            }

    funding = _normalize_funding(funding_history, timestamps)
    ema_fast = _ema_series(closes, 8) if strategy == "ema_baseline" else []
    ema_slow = _ema_series(closes, 34) if strategy == "ema_baseline" else []
    fee_rate = fee_bps / 10_000
    slip_rate = slippage_bps / 10_000
    equity = initial_equity
    peak_equity = initial_equity
    max_drawdown = 0.0
    trades = []
    index = start_index
    funding_events_applied = 0
    diagnostics = {
        "bars_evaluated": 0,
        "bullish_structure_bars": 0,
        "bearish_structure_bars": 0,
        "neutral_structure_bars": 0,
        "higher_timeframe_alignment_rejected": 0,
        "no_directional_trigger": 0,
        "missing_swing_stop": 0,
        "invalid_risk_levels": 0,
        "invalid_risk_per_contract": 0,
        "below_minimum_lot": 0,
        "entries_opened": 0,
    }

    while index < len(candles) - 1 and equity > 0:
        diagnostics["bars_evaluated"] += 1
        signal_trigger = None
        structure = None
        if strategy == "ema_baseline":
            fast = ema_fast[index]
            slow = ema_slow[index]
            signal_close = closes[index]
            if fast > slow and signal_close > fast:
                side, direction = "LONG", 1
            elif fast < slow and signal_close < fast:
                side, direction = "SHORT", -1
            else:
                diagnostics["no_directional_trigger"] += 1
                index += 1
                continue
        else:
            structure = analyze_structure(
                candles[:index + 1],
                left_bars=pivot_left_bars,
                right_bars=pivot_right_bars,
            )
            diagnostics[f'{structure["trend"].lower()}_structure_bars'] += 1
            higher_trends = {}
            if strategy == "multi_timeframe_structure":
                signal_close_time = timestamps[index] + expected_interval_ms
                for timeframe, higher in prepared_higher.items():
                    cutoff = signal_close_time - higher["interval_ms"]
                    available = bisect_right(higher["timestamps"], cutoff)
                    if available < 30:
                        higher_trends[timeframe] = "NEUTRAL"
                    else:
                        higher_trends[timeframe] = analyze_structure(
                            higher["candles"][:available],
                            left_bars=pivot_left_bars,
                            right_bars=pivot_right_bars,
                        )["trend"]
                if not (
                    higher_trends["1h"] == higher_trends["4h"] == structure["trend"]
                ):
                    diagnostics["higher_timeframe_alignment_rejected"] += 1
                    index += 1
                    continue
            else:
                higher_trends = {}

            if structure["trend"] == "BULLISH" and (
                structure["bullish_bos"] or structure["bullish_liquidity_sweep"]
            ):
                side, direction = "LONG", 1
                trigger = (
                    "BULLISH_BOS" if structure["bullish_bos"]
                    else "BULLISH_LIQUIDITY_SWEEP"
                )
                signal_trigger = (
                    f"MTF_{trigger}" if strategy == "multi_timeframe_structure" else trigger
                )
            elif structure["trend"] == "BEARISH" and (
                structure["bearish_bos"] or structure["bearish_liquidity_sweep"]
            ):
                side, direction = "SHORT", -1
                trigger = (
                    "BEARISH_BOS" if structure["bearish_bos"]
                    else "BEARISH_LIQUIDITY_SWEEP"
                )
                signal_trigger = (
                    f"MTF_{trigger}" if strategy == "multi_timeframe_structure" else trigger
                )
            else:
                diagnostics["no_directional_trigger"] += 1
                index += 1
                continue

        raw_entry = float(candles[index + 1]["open"])
        entry = raw_entry * (1 + slip_rate * direction)
        recent_width = max(highs[index - 19:index + 1]) - min(lows[index - 19:index + 1])
        if strategy == "ema_baseline":
            stop_distance = max(recent_width * 0.35, entry * 0.002)
            if direction == 1:
                stop = entry - stop_distance
                target = entry + stop_distance * reward_risk_multiple
                estimated_stop_fill = stop * (1 - slip_rate)
            else:
                stop = entry + stop_distance
                target = entry - stop_distance * reward_risk_multiple
                estimated_stop_fill = stop * (1 + slip_rate)
        else:
            swing_level = (
                structure["swing_low"] if direction == 1 else structure["swing_high"]
            )
            if swing_level is None:
                diagnostics["missing_swing_stop"] += 1
                index += 1
                continue
            buffer = max(entry * 0.001, recent_width * 0.03)
            if direction == 1:
                stop = swing_level - buffer
                target = entry + (entry - stop) * reward_risk_multiple
                estimated_stop_fill = stop * (1 - slip_rate)
            else:
                stop = swing_level + buffer
                target = entry - (stop - entry) * reward_risk_multiple
                estimated_stop_fill = stop * (1 + slip_rate)
        valid_levels = (
            0 < stop < entry < target
            if direction == 1
            else 0 < target < entry < stop
        )
        if not valid_levels:
            diagnostics["invalid_risk_levels"] += 1
            index += 1
            continue

        last_index = min(len(candles) - 1, index + max_holding_bars)
        exit_index = last_index
        exit_reason = "TIME_EXIT"
        raw_exit = closes[last_index]
        for cursor in range(index + 1, last_index + 1):
            stop_hit = lows[cursor] <= stop if direction == 1 else highs[cursor] >= stop
            target_hit = highs[cursor] >= target if direction == 1 else lows[cursor] <= target
            if stop_hit:
                candle_open = float(candles[cursor]["open"])
                raw_exit = min(stop, candle_open) if direction == 1 else max(stop, candle_open)
                exit_index, exit_reason = cursor, "STOP_LOSS"
                break
            if target_hit:
                exit_index, raw_exit, exit_reason = cursor, target, "TAKE_PROFIT"
                break

        entry_timestamp = timestamps[index + 1]
        exit_timestamp = timestamps[exit_index]
        trade_funding = [
            event for event in funding
            if entry_timestamp < event["timestamp"] < exit_timestamp
        ]
        funding_per_contract = 0.0
        for event in trade_funding:
            completed_index = bisect_right(
                timestamps, event["timestamp"] - candle_interval_ms
            ) - 1
            if completed_index < 0:
                raise ValueError("Insufficient completed candles to price a funding event")
            mark_proxy = closes[completed_index]
            funding_per_contract += (
                -direction * contract_multiplier * mark_proxy * event["funding_rate"]
            )

        exit_fill = raw_exit * (1 - slip_rate * direction)
        loss_per_contract = (
            contract_multiplier * abs(entry - estimated_stop_fill)
            + contract_multiplier * entry * fee_rate
            + contract_multiplier * estimated_stop_fill * fee_rate
            + max(0.0, -funding_per_contract)
        )
        risk_cash = equity * risk_fraction
        if loss_per_contract <= 0:
            diagnostics["invalid_risk_per_contract"] += 1
            index += 1
            continue
        quantity_by_risk = risk_cash / loss_per_contract
        notional_per_contract = contract_multiplier * entry
        quantity_by_leverage = equity * max_leverage / notional_per_contract
        quantity_limits = [quantity_by_risk, quantity_by_leverage]
        if max_position_notional is not None:
            quantity_limits.append(max_position_notional / notional_per_contract)
        if max_contracts is not None:
            quantity_limits.append(max_contracts)
        raw_quantity = min(quantity_limits)
        quantity = math.floor((raw_quantity + 1e-12) / lot_size) * lot_size
        if quantity < lot_size:
            diagnostics["below_minimum_lot"] += 1
            index += 1
            continue

        entry_fee = quantity * contract_multiplier * entry * fee_rate
        exit_fee = quantity * contract_multiplier * exit_fill * fee_rate
        gross_pnl = (
            quantity * contract_multiplier * (exit_fill - entry) * direction
        )
        funding_pnl = quantity * funding_per_contract
        total_fees = entry_fee + exit_fee
        net_pnl = gross_pnl - total_fees + funding_pnl
        planned_risk = loss_per_contract * quantity
        r_multiple = net_pnl / planned_risk if planned_risk else 0.0
        equity_before = equity
        notional = quantity * contract_multiplier * entry
        actual_leverage = notional / equity_before
        equity += net_pnl
        peak_equity = max(peak_equity, equity)
        drawdown = (peak_equity - equity) / peak_equity * 100
        max_drawdown = max(max_drawdown, drawdown)
        funding_events_applied += len(trade_funding)

        higher_timeframe_state = (
            higher_trends if strategy == "multi_timeframe_structure" else None
        )
        diagnostics["entries_opened"] += 1
        trades.append({
            "side": side,
            "signal_trigger": signal_trigger,
            "higher_timeframe_trend": higher_timeframe_state,
            "entry_timestamp": entry_timestamp,
            "exit_timestamp": exit_timestamp,
            "entry_price": round(entry, 10),
            "exit_price": round(exit_fill, 10),
            "stop_loss": round(stop, 10),
            "take_profit": round(target, 10),
            "exit_reason": exit_reason,
            "quantity_contracts": round(quantity, 8),
            "contract_multiplier": contract_multiplier,
            "notional_usdt": round(notional, 8),
            "actual_leverage": round(actual_leverage, 6),
            "fees_paid": round(total_fees, 8),
            "planned_stop_risk_usdt": round(planned_risk, 8),
            "risk_budget_utilization_pct": round(
                planned_risk / risk_cash * 100, 6
            ) if risk_cash else 0.0,
            "funding_cashflow": round(funding_pnl, 8),
            "funding_events": len(trade_funding),
            "net_pnl": round(net_pnl, 8),
            "return_r": round(r_multiple, 6),
            "equity_before": round(equity_before, 8),
            "equity_after": round(equity, 8),
        })
        index = exit_index + 1

    wins = [trade for trade in trades if trade["net_pnl"] > 0]
    losses = [trade for trade in trades if trade["net_pnl"] < 0]
    gross_profit = sum(trade["net_pnl"] for trade in wins)
    gross_loss = abs(sum(trade["net_pnl"] for trade in losses))
    profit_factor = gross_profit / gross_loss if gross_loss else None
    expectancy_r = mean(trade["return_r"] for trade in trades) if trades else None
    return {
        "status": "INSUFFICIENT_SAMPLE" if len(trades) < 100 else "RESEARCH_ONLY",
        "strategy": (
            "EMA 8/34 comparison baseline"
            if strategy == "ema_baseline"
            else (
                "4H/1H aligned with 15M confirmed swing structure and BOS/liquidity-sweep trigger"
                if strategy == "multi_timeframe_structure"
                else (
                    "Confirmed swing structure with BOS/liquidity-sweep trigger and "
                    f"{reward_risk_multiple:.2f}R target"
                )
            )
        ),
        "candles": len(candles),
        "trades": len(trades),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate_pct": round(len(wins) / len(trades) * 100, 4) if trades else None,
        "profit_factor": round(profit_factor, 6) if profit_factor is not None else None,
        "expectancy_r": round(expectancy_r, 6) if expectancy_r is not None else None,
        "net_pnl": round(equity - initial_equity, 8),
        "net_return_pct": round((equity / initial_equity - 1) * 100, 6),
        "max_drawdown_pct": round(max_drawdown, 6),
        "initial_equity": initial_equity,
        "final_equity": round(equity, 8),
        "risk_per_trade_pct": risk_fraction * 100,
        "strategy_parameters": {
            "pivot_left_bars": pivot_left_bars,
            "pivot_right_bars": pivot_right_bars,
            "reward_risk_multiple": reward_risk_multiple,
        },
        "contract_multiplier": contract_multiplier,
        "lot_size": lot_size,
        "max_leverage_cap": max_leverage,
        "max_position_notional": max_position_notional,
        "max_contracts": max_contracts,
        "fee_bps_per_side": fee_bps,
        "slippage_bps_per_side": slippage_bps,
        "funding_included": funding_history is not None,
        "funding_data_points": len(funding),
        "funding_events_applied": funding_events_applied,
        "diagnostics": diagnostics,
        "funding_mark_price_method": (
            "Latest fully completed candle close before each settlement; proxy, not exact mark."
        ),
        "intrabar_policy": (
            "Stop is assumed first if stop and target are both touched in one candle; "
            "funding events inside the exit candle are excluded because intrabar order is unknown."
        ),
        "risk_note": (
            "The configured risk cap is planned stop risk, not a guaranteed maximum loss. "
            "Gaps, liquidity, execution delays and funding-price approximation can increase "
            "realized losses beyond the planned amount."
        ),
        "validation_warning": (
            "Research prototype only. This run does not establish profitability; "
            "use the separate rolling walk-forward and parameter-sensitivity report."
        ),
        "trade_history": trades,
    }
