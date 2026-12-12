import pytest

from adnani.engine.backtest import run_backtest


def _uptrend_candles(count=180):
    rows = []
    for index in range(count):
        close = 100 + index * 0.2
        rows.append({
            "timestamp": 1_700_000_000_000 + index * 3_600_000,
            "open": close - 0.05,
            "high": close + 0.5,
            "low": close - 0.5,
            "close": close,
        })
    return rows


def test_backtest_uses_next_candle_open_and_returns_metrics():
    candles = _uptrend_candles()
    result = run_backtest(candles, fee_bps=6, slippage_bps=2)
    assert result["trades"] > 0
    assert result["trade_history"][0]["entry_timestamp"] > candles[60]["timestamp"]
    assert result["funding_included"] is False
    assert result["status"] == "INSUFFICIENT_SAMPLE"


def test_fees_and_slippage_reduce_net_pnl():
    candles = _uptrend_candles()
    free = run_backtest(candles, fee_bps=0, slippage_bps=0)
    charged = run_backtest(candles, fee_bps=6, slippage_bps=2)
    assert charged["net_pnl"] < free["net_pnl"]


def test_backtest_rejects_invalid_candles():
    candles = _uptrend_candles()
    candles[10]["high"] = 1
    with pytest.raises(ValueError):
        run_backtest(candles, fee_bps=6)


def test_backtest_rejects_risk_over_one_percent():
    with pytest.raises(ValueError):
        run_backtest(_uptrend_candles(), fee_bps=6, risk_fraction=0.02)


def test_backtest_assumes_stop_first_when_both_levels_hit():
    candles = _uptrend_candles(120)
    result = run_backtest(candles, fee_bps=0, slippage_bps=0, max_holding_bars=10)
    first = result["trade_history"][0]
    entry_bar = next(
        i for i, candle in enumerate(candles)
        if candle["timestamp"] == first["entry_timestamp"]
    )
    candles[entry_bar]["low"] = first["stop_loss"] - 1
    candles[entry_bar]["high"] = first["take_profit"] + 1
    repeated = run_backtest(candles, fee_bps=6, slippage_bps=2, max_holding_bars=10)
    stop_trade = repeated["trade_history"][0]
    assert stop_trade["exit_reason"] == "STOP_LOSS"
    assert stop_trade["return_r"] >= -1.0001
