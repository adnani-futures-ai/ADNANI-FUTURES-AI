from statistics import mean
import math


def _validate_candles(
    candles: list[dict],
) -> tuple[list[float], list[float], list[float], list[float]]:
    if len(candles) < 100:
        raise ValueError("At least 100 candles are required for this prototype backtest")
    opens, highs, lows, closes = [], [], [], []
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
        previous_timestamp = timestamp
        opens.append(open_price)
        highs.append(high)
        lows.append(low)
        closes.append(close)
    return opens, highs, lows, closes


def run_backtest(
    candles: list[dict],
    *,
    fee_bps: float,
    slippage_bps: float = 2.0,
    risk_fraction: float = 0.01,
    initial_equity: float = 10_000.0,
    max_holding_bars: int = 48,
) -> dict:
    """Evaluate a deliberately simple research baseline; never a live signal generator."""
    opens, highs, lows, closes = _validate_candles(candles)
    numeric = (fee_bps, slippage_bps, risk_fraction, initial_equity)
    if not all(math.isfinite(value) for value in numeric):
        raise ValueError("Backtest parameters must be finite")
    if not 0 <= fee_bps <= 100 or not 0 <= slippage_bps <= 100:
        raise ValueError("Fee and slippage must be between 0 and 100 basis points")
    if not 0 < risk_fraction <= 0.01:
        raise ValueError("Risk fraction must be greater than zero and at most 1%")
    if initial_equity <= 0 or not 1 <= max_holding_bars <= 500:
        raise ValueError("Invalid equity or holding-period parameter")

    fee_rate = fee_bps / 10_000
    slip_rate = slippage_bps / 10_000
    equity = initial_equity
    peak_equity = initial_equity
    max_drawdown = 0.0
    trades = []
    index = 60

    while index < len(candles) - 1 and equity > 0:
        fast = mean(closes[index - 7:index + 1])
        slow = mean(closes[index - 33:index + 1])
        signal_close = closes[index]
        if fast > slow and signal_close > fast:
            side, direction = "LONG", 1
        elif fast < slow and signal_close < slow:
            side, direction = "SHORT", -1
        else:
            index += 1
            continue

        raw_entry = opens[index + 1]
        entry = raw_entry * (1 + slip_rate * direction)
        recent_width = max(highs[index - 19:index + 1]) - min(lows[index - 19:index + 1])
        stop_distance = max(recent_width * 0.35, entry * 0.002)
        if direction == 1:
            stop = entry - stop_distance
            target = entry + stop_distance * 1.8
            estimated_stop_fill = stop * (1 - slip_rate)
        else:
            stop = entry + stop_distance
            target = entry - stop_distance * 1.8
            estimated_stop_fill = stop * (1 + slip_rate)
        if stop <= 0 or target <= 0:
            index += 1
            continue

        risk_cash = equity * risk_fraction
        loss_per_contract = (
            abs(entry - estimated_stop_fill)
            + abs(entry) * fee_rate
            + abs(estimated_stop_fill) * fee_rate
        )
        if loss_per_contract <= 0:
            index += 1
            continue
        quantity = risk_cash / loss_per_contract
        entry_fee = abs(quantity * entry) * fee_rate
        last_index = min(len(candles) - 1, index + max_holding_bars)
        exit_index = last_index
        exit_reason = "TIME_EXIT"
        raw_exit = closes[last_index]

        for cursor in range(index + 1, last_index + 1):
            stop_hit = lows[cursor] <= stop if direction == 1 else highs[cursor] >= stop
            target_hit = highs[cursor] >= target if direction == 1 else lows[cursor] <= target
            if stop_hit:
                exit_index, raw_exit, exit_reason = cursor, stop, "STOP_LOSS"
                break
            if target_hit:
                exit_index, raw_exit, exit_reason = cursor, target, "TAKE_PROFIT"
                break

        exit_fill = raw_exit * (1 - slip_rate * direction)
        exit_fee = abs(quantity * exit_fill) * fee_rate
        gross_pnl = quantity * (exit_fill - entry) * direction
        total_fees = entry_fee + exit_fee
        net_pnl = gross_pnl - total_fees
        r_multiple = net_pnl / risk_cash if risk_cash else 0.0
        equity_before = equity
        equity += net_pnl
        peak_equity = max(peak_equity, equity)
        drawdown = (peak_equity - equity) / peak_equity * 100
        max_drawdown = max(max_drawdown, drawdown)

        trades.append({
            "side": side,
            "entry_timestamp": candles[index + 1]["timestamp"],
            "exit_timestamp": candles[exit_index]["timestamp"],
            "entry_price": round(entry, 10),
            "exit_price": round(exit_fill, 10),
            "stop_loss": round(stop, 10),
            "take_profit": round(target, 10),
            "exit_reason": exit_reason,
            "quantity_contracts": round(quantity, 8),
            "fees_paid": round(total_fees, 8),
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
        "strategy": "EMA 8/34 trend baseline with rolling-range stop and 1.8R target",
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
        "fee_bps_per_side": fee_bps,
        "slippage_bps_per_side": slippage_bps,
        "funding_included": False,
        "funding_warning": "Historical funding cashflows are not included in this prototype.",
        "intrabar_policy": (
            "If stop and target are both touched in one candle, stop-loss is assumed first."
        ),
        "validation_warning": (
            "Prototype baseline only. No walk-forward split, out-of-sample test, "
            "funding model or parameter robustness test has been completed."
        ),
        "trade_history": trades,
    }
