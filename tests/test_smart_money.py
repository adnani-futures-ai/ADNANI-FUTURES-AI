import math

import pytest

from adnani.engine.smart_money import (
    DEFAULTS,
    _confirmed_divergence,
    analyze_smart_money,
)


def _candles(direction: float = 1.0, count: int = 150):
    rows = []
    for index in range(count):
        close = 100 + direction * 0.3 * index + 1.5 * math.sin(index * math.pi / 6)
        rows.append({
            "open": close - direction * 0.05,
            "high": close + 0.4,
            "low": close - 0.4,
            "close": close,
            "volume": 100 + index,
        })
    return rows


def test_smart_money_engine_returns_expected_components_and_defaults():
    result = analyze_smart_money(_candles())
    assert result["supertrend"]["direction"] in {"BULLISH", "BEARISH"}
    assert result["cloud"]["direction"] == "BULLISH"
    assert result["volume"]["direction"] == "BULLISH"
    assert result["momentum"]["rsi_14"] is not None
    assert result["confluence"]["required_votes"] == 2
    assert result["calibration"] == "UNVALIDATED_INDICATOR_CONFLUENCE"
    assert result["settings"]["supertrend_atr_period"] == 10
    assert result["settings"]["supertrend_multiplier"] == 3.0
    assert result["settings"]["wavetrend_source"] == "HLC3"
    assert result["settings"]["wavetrend_signal_smoothing"] == 4
    assert result["settings"]["required_votes"] == DEFAULTS["required_votes"]
    assert isinstance(result["wavetrend"]["bullish_cross"], bool)
    assert isinstance(result["wavetrend"]["bearish_cross"], bool)


def test_smart_money_engine_handles_bearish_market():
    result = analyze_smart_money(_candles(-1))
    assert result["cloud"]["direction"] == "BEARISH"
    assert result["volume"]["direction"] == "BEARISH"
    assert result["momentum"]["direction"] == "BEARISH"


def test_smart_money_engine_fails_closed_on_short_history():
    with pytest.raises(ValueError, match="insufficient_history"):
        analyze_smart_money(_candles(count=40))


def test_smart_money_engine_rejects_invalid_ohlcv():
    candles = _candles()
    candles[-1]["low"] = candles[-1]["high"] + 1
    with pytest.raises(ValueError, match="invalid_ohlcv"):
        analyze_smart_money(candles)


def test_missing_volume_is_unconfirmed_and_preserves_legacy_field():
    candles = _candles()
    for candle in candles:
        candle.pop("volume")
    result = analyze_smart_money(candles)
    assert result["volume"]["confirmed"] is False
    assert result["volume"]["ratio_vs_10_bar_median"] is None
    assert result["volume"]["ratio_vs_previous_10_bar_median"] is None


def test_volume_spike_uses_only_previous_completed_bars_as_baseline():
    candles = _candles()
    for candle in candles:
        candle["volume"] = 100
    candles[-1]["volume"] = 300
    result = analyze_smart_money(candles)
    assert result["volume"]["ratio_vs_previous_10_bar_median"] == 3.0
    assert result["volume"]["confirmed"] is True


def test_invalid_indicator_parameters_are_rejected():
    with pytest.raises(ValueError, match="invalid_indicator_parameters"):
        analyze_smart_money(_candles(), atr_multiplier=0)
    with pytest.raises(ValueError, match="invalid_indicator_parameters"):
        analyze_smart_money(_candles(), volume_multiplier=-1)



def test_confirmed_divergence_and_trailing_stop_are_diagnostic_only():
    result = analyze_smart_money(_candles())
    assert set(result["divergence"]) >= {
        "bullish", "bearish", "method", "confirmed_price_highs",
        "confirmed_price_lows",
    }
    reference = result["trailing_stop_reference"]
    assert reference["method"] == "supertrend"
    assert reference["price"] > 0
    assert reference["status"] == "DIAGNOSTIC_ONLY_NOT_AN_ACTIVE_EXIT"


def test_divergence_does_not_use_last_unconfirmed_pivot():
    result = analyze_smart_money(_candles())
    assert result["divergence"]["method"] == "confirmed_2_2_pivots_vs_wavetrend_wt1"
    assert result["divergence"]["confirmed_price_highs"] >= 0
    assert result["divergence"]["confirmed_price_lows"] >= 0



def test_confirmed_bearish_wavetrend_divergence_requires_two_confirmed_highs():
    highs = [9, 10, 12, 10, 9, 10, 13, 11, 10]
    lows = [8, 7, 9, 8, 7, 8, 9, 8, 7]
    oscillator = [None, None, 70, 65, 60, 55, 50, 45, 40]
    result = _confirmed_divergence(highs, lows, oscillator)
    assert result["bearish"] is True
    assert result["bullish"] is False
    assert result["confirmed_price_highs"] == 2


def test_confirmed_bullish_wavetrend_divergence_requires_two_confirmed_lows():
    highs = [12, 13, 14, 13, 12, 13, 15, 14, 13]
    lows = [12, 11, 10, 11, 12, 11, 8, 10, 11]
    oscillator = [None, None, -60, -55, -50, -45, -40, -35, -30]
    result = _confirmed_divergence(highs, lows, oscillator)
    assert result["bullish"] is True
    assert result["bearish"] is False
    assert result["confirmed_price_lows"] == 2


def test_divergence_ignores_a_pivot_without_two_right_confirmation_bars():
    highs = [9, 10, 12, 10, 9, 10, 13, 14, 15]
    lows = [8, 7, 9, 8, 7, 8, 9, 8, 7]
    oscillator = [None, None, 70, 65, 60, 55, 50, 45, 40]
    result = _confirmed_divergence(highs, lows, oscillator)
    assert result["confirmed_price_highs"] == 1
    assert result["bearish"] is False



def test_wavetrend_does_not_publish_values_before_full_indicator_warmup():
    result = analyze_smart_money(_candles(count=80))
    assert result["wavetrend"]["wt1"] is None
    assert result["wavetrend"]["wt2"] is None
    assert result["divergence"]["bullish"] is False
    assert result["divergence"]["bearish"] is False


def test_wavetrend_is_available_after_full_indicator_warmup():
    result = analyze_smart_money(_candles(count=150))
    assert result["wavetrend"]["wt1"] is not None
    assert result["wavetrend"]["wt2"] is not None
