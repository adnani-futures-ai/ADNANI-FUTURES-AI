import math

import pytest

from adnani.engine.backtest import run_backtest


def _uptrend_candles(count=180, interval_ms=3_600_000):
    rows = []
    for index in range(count):
        close = 100 + index * 0.2
        rows.append({
            "timestamp": 1_700_000_000_000 + index * interval_ms,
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
    assert result["diagnostics"]["entries_opened"] == result["trades"]
    assert result["diagnostics"]["bars_evaluated"] > 0
    assert result["trade_history"][0]["entry_timestamp"] > candles[60]["timestamp"]
    assert result["funding_included"] is False
    assert result["status"] == "INSUFFICIENT_SAMPLE"
    assert "not a guaranteed maximum loss" in result["risk_note"]


def test_fees_and_slippage_reduce_net_pnl():
    candles = _uptrend_candles()
    free = run_backtest(candles, fee_bps=0, slippage_bps=0)
    charged = run_backtest(candles, fee_bps=6, slippage_bps=2)
    assert charged["net_pnl"] < free["net_pnl"]


def test_contract_multiplier_and_leverage_cap_limit_position_size():
    result = run_backtest(
        _uptrend_candles(),
        fee_bps=6,
        contract_multiplier=0.001,
        lot_size=1,
        max_leverage=20,
    )
    for trade in result["trade_history"]:
        assert trade["actual_leverage"] <= 20.000001
        assert trade["quantity_contracts"] >= 1
        assert trade["notional_usdt"] > 0


def test_contract_position_limits_are_applied():
    result = run_backtest(
        _uptrend_candles(),
        fee_bps=6,
        contract_multiplier=0.001,
        lot_size=1,
        max_leverage=20,
        max_position_notional=100,
        max_contracts=3,
    )
    for trade in result["trade_history"]:
        assert trade["quantity_contracts"] <= 3
        assert trade["notional_usdt"] <= 100


def test_funding_changes_long_cashflow():
    candles = _uptrend_candles()
    no_funding = run_backtest(
        candles,
        fee_bps=6,
        contract_multiplier=0.001,
    )
    first = no_funding["trade_history"][0]
    funding_timestamp = first["entry_timestamp"] + 2 * 3_600_000
    funding = [{"timestamp": funding_timestamp, "funding_rate": 0.001}]
    charged = run_backtest(
        candles,
        fee_bps=6,
        contract_multiplier=0.001,
        funding_history=funding,
    )
    assert charged["funding_included"] is True
    assert charged["funding_events_applied"] > 0
    assert charged["trade_history"][0]["funding_cashflow"] < 0


def test_funding_is_included_in_stop_risk_sizing():
    candles = _uptrend_candles()
    initial = run_backtest(
        candles,
        fee_bps=6,
        contract_multiplier=0.001,
        max_holding_bars=10,
    )
    trade = initial["trade_history"][0]
    entry_index = next(
        index for index, candle in enumerate(candles)
        if candle["timestamp"] == trade["entry_timestamp"]
    )
    exit_index = entry_index + 2
    candles[exit_index]["low"] = trade["stop_loss"] - 1
    event_timestamp = candles[entry_index + 1]["timestamp"]
    result = run_backtest(
        candles,
        fee_bps=6,
        contract_multiplier=0.001,
        max_holding_bars=10,
        funding_history=[{"timestamp": event_timestamp, "funding_rate": 0.01}],
    )
    stop_trade = result["trade_history"][0]
    assert stop_trade["exit_reason"] == "STOP_LOSS"
    assert stop_trade["funding_cashflow"] < 0
    assert stop_trade["return_r"] >= -1.0001


def test_chronological_holdout_start_index_excludes_training_entries():
    candles = _uptrend_candles(400)
    split_index = 280
    warmup_candles = candles[split_index - 60:]
    result = run_backtest(warmup_candles, fee_bps=6, start_index=60)
    assert result["trades"] > 0
    assert result["trade_history"][0]["entry_timestamp"] > candles[split_index]["timestamp"]


def test_backtest_rejects_missing_candle_intervals():
    candles = _uptrend_candles()
    candles.pop(80)
    with pytest.raises(ValueError, match="missing intervals"):
        run_backtest(candles, fee_bps=6, expected_interval_ms=3_600_000)


def test_ema_series_uses_exponential_smoothing():
    from adnani.engine.backtest import _ema_series

    values = [1.0, 2.0, 3.0, 4.0, 5.0]
    result = _ema_series(values, 3)
    assert result[:2] == [None, None]
    assert result[2:] == pytest.approx([2.0, 3.0, 4.0])


def test_backtest_rejects_invalid_candles():
    candles = _uptrend_candles()
    candles[10]["high"] = 1
    with pytest.raises(ValueError):
        run_backtest(candles, fee_bps=6)


def test_backtest_rejects_risk_over_one_percent():
    with pytest.raises(ValueError):
        run_backtest(_uptrend_candles(), fee_bps=6, risk_fraction=0.02)


def test_backtest_rejects_invalid_funding_history():
    with pytest.raises(ValueError):
        run_backtest(
            _uptrend_candles(),
            fee_bps=6,
            funding_history=[{"timestamp": 1, "funding_rate": 0.001}],
        )


def test_r_multiple_uses_actual_position_risk_after_quantity_caps():
    result = run_backtest(
        _uptrend_candles(),
        fee_bps=6,
        contract_multiplier=0.001,
        max_leverage=1,
        max_contracts=2,
    )
    trade = result["trade_history"][0]
    assert trade["planned_stop_risk_usdt"] > 0
    assert trade["risk_budget_utilization_pct"] < 100
    expected_r = trade["net_pnl"] / trade["planned_stop_risk_usdt"]
    assert trade["return_r"] == pytest.approx(expected_r)


def test_stop_exit_accounts_for_gap_beyond_stop():
    candles = _uptrend_candles()
    initial = run_backtest(
        candles,
        fee_bps=0,
        slippage_bps=0,
        contract_multiplier=0.001,
        max_holding_bars=10,
    )
    trade = initial["trade_history"][0]
    entry_index = next(
        index for index, candle in enumerate(candles)
        if candle["timestamp"] == trade["entry_timestamp"]
    )
    gap_candle = candles[entry_index + 2]
    gap_candle["open"] = trade["stop_loss"] - 5
    gap_candle["low"] = min(gap_candle["open"], gap_candle["close"]) - 1
    gap_candle["high"] = max(gap_candle["open"], gap_candle["close"]) + 1
    result = run_backtest(
        candles,
        fee_bps=0,
        slippage_bps=0,
        contract_multiplier=0.001,
        max_holding_bars=10,
    )
    stop_trade = result["trade_history"][0]
    assert stop_trade["exit_reason"] == "STOP_LOSS"
    assert stop_trade["exit_price"] < stop_trade["stop_loss"]


def test_price_structure_backtest_uses_confirmed_swing_breaks():
    candles = []
    for index in range(400):
        close = 100 + 0.25 * index + 2 * math.sin(index * math.pi / 6)
        candles.append({
            "timestamp": 1_700_000_000_000 + index * 3_600_000,
            "open": close,
            "high": close + 0.3,
            "low": close - 0.3,
            "close": close,
        })
    result = run_backtest(candles, fee_bps=6, strategy="price_structure")
    assert result["trades"] > 0
    assert "Confirmed swing structure" in result["strategy"]
    assert all(trade["side"] == "LONG" for trade in result["trade_history"])
    assert all(trade["signal_trigger"] for trade in result["trade_history"])


def _timeframe_wave(
    count: int,
    interval_ms: int,
    start_timestamp: int,
    direction: float,
):
    rows = []
    for index in range(count):
        close = 100 + direction * 0.25 * index + 2 * math.sin(index * math.pi / 6)
        rows.append({
            "timestamp": start_timestamp + index * interval_ms,
            "open": close,
            "high": close + 0.3,
            "low": close - 0.3,
            "close": close,
        })
    return rows


def test_multi_timeframe_backtest_requires_4h_and_1h_alignment():
    base_start = 1_700_000_000_000
    base = _timeframe_wave(400, 900_000, base_start, 1)
    one_hour = _timeframe_wave(
        500, 3_600_000, base_start - 400 * 3_600_000, 1
    )
    four_hour = _timeframe_wave(
        500, 14_400_000, base_start - 400 * 14_400_000, 1
    )
    higher = {
        "1h": {"candles": one_hour, "interval_ms": 3_600_000},
        "4h": {"candles": four_hour, "interval_ms": 14_400_000},
    }
    result = run_backtest(
        base,
        fee_bps=6,
        expected_interval_ms=900_000,
        strategy="multi_timeframe_structure",
        higher_timeframes=higher,
    )
    assert result["trades"] > 0
    assert all(trade["side"] == "LONG" for trade in result["trade_history"])
    assert all(
        trade["higher_timeframe_trend"] == {"1h": "BULLISH", "4h": "BULLISH"}
        for trade in result["trade_history"]
    )


def test_multi_timeframe_backtest_rejects_conflicting_higher_timeframe():
    base_start = 1_700_000_000_000
    base = _timeframe_wave(400, 900_000, base_start, 1)
    one_hour = _timeframe_wave(
        500, 3_600_000, base_start - 400 * 3_600_000, 1
    )
    four_hour = _timeframe_wave(
        500, 14_400_000, base_start - 400 * 14_400_000, -0.1
    )
    higher = {
        "1h": {"candles": one_hour, "interval_ms": 3_600_000},
        "4h": {"candles": four_hour, "interval_ms": 14_400_000},
    }
    result = run_backtest(
        base,
        fee_bps=6,
        expected_interval_ms=900_000,
        strategy="multi_timeframe_structure",
        higher_timeframes=higher,
    )
    assert result["trades"] == 0
    assert result["diagnostics"]["higher_timeframe_alignment_rejected"] > 0
    assert result["diagnostics"]["entries_opened"] == 0


def test_multi_timeframe_backtest_fails_without_higher_timeframes():
    with pytest.raises(ValueError, match="Higher-timeframe"):
        run_backtest(
            _uptrend_candles(400, 900_000),
            fee_bps=6,
            expected_interval_ms=900_000,
            strategy="multi_timeframe_structure",
        )


def test_multi_timeframe_backtest_does_not_use_future_higher_timeframe_bars():
    base_start = 1_700_000_000_000
    base = _timeframe_wave(400, 900_000, base_start, 1)
    one_hour = _timeframe_wave(
        500, 3_600_000, base_start - 400 * 3_600_000, 1
    )
    four_hour = []
    pivot_price = 100 + 0.25 * 424 + 2 * math.sin(424 * math.pi / 6)
    for index in range(500):
        if index <= 424:
            close = 100 + 0.25 * index + 2 * math.sin(index * math.pi / 6)
        else:
            offset = index - 424
            close = pivot_price - 0.25 * offset + 2 * math.sin(offset * math.pi / 6)
        four_hour.append({
            "timestamp": base_start - 400 * 14_400_000 + index * 14_400_000,
            "open": close,
            "high": close + 0.3,
            "low": close - 0.3,
            "close": close,
        })
    higher = {
        "1h": {"candles": one_hour, "interval_ms": 3_600_000},
        "4h": {"candles": four_hour, "interval_ms": 14_400_000},
    }
    result = run_backtest(
        base,
        fee_bps=6,
        expected_interval_ms=900_000,
        strategy="multi_timeframe_structure",
        higher_timeframes=higher,
    )
    assert result["trades"] > 0
    assert result["trade_history"][0]["higher_timeframe_trend"] == {
        "1h": "BULLISH",
        "4h": "BULLISH",
    }


def test_backtest_exposes_pivot_and_reward_risk_sensitivity_parameters():
    candles = _timeframe_wave(300, 900_000, 1_700_000_000_000, 1)
    one_hour = _timeframe_wave(300, 3_600_000, 1_699_000_000_000, 1)
    four_hour = _timeframe_wave(300, 14_400_000, 1_695_000_000_000, 1)
    result = run_backtest(
        candles,
        fee_bps=6,
        expected_interval_ms=900_000,
        strategy="multi_timeframe_structure",
        higher_timeframes={
            "1h": {"candles": one_hour, "interval_ms": 3_600_000},
            "4h": {"candles": four_hour, "interval_ms": 14_400_000},
        },
        pivot_left_bars=3,
        pivot_right_bars=3,
        reward_risk_multiple=2.1,
    )
    assert result["strategy_parameters"] == {
        "pivot_left_bars": 3,
        "pivot_right_bars": 3,
        "reward_risk_multiple": 2.1,
    }


def test_backtest_rejects_invalid_sensitivity_parameters():
    with pytest.raises(ValueError, match="Pivot confirmation"):
        run_backtest(_uptrend_candles(), fee_bps=6, pivot_left_bars=0)
    with pytest.raises(ValueError, match="Reward-to-risk"):
        run_backtest(_uptrend_candles(), fee_bps=6, reward_risk_multiple=5)
