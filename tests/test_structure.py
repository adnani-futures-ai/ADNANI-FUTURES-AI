import math

import pytest

from adnani.engine.structure import analyze_structure


def _wave(direction: float, count: int = 80):
    rows = []
    for index in range(count):
        close = 100 + direction * 0.25 * index + 2 * math.sin(index * math.pi / 6)
        rows.append({
            "high": close + 0.3,
            "low": close - 0.3,
            "close": close,
        })
    return rows


def test_higher_highs_and_higher_lows_classify_bullish_structure():
    result = analyze_structure(_wave(1))
    assert result["trend"] == "BULLISH"
    assert result["swing_high"] is not None
    assert result["swing_low"] is not None


def test_lower_highs_and_lower_lows_classify_bearish_structure():
    result = analyze_structure(_wave(-1))
    assert result["trend"] == "BEARISH"


def test_equal_swing_levels_remain_neutral():
    result = analyze_structure(_wave(0))
    assert result["trend"] == "NEUTRAL"


def test_structure_rejects_invalid_ohlc():
    candles = _wave(1)
    candles[-1]["low"] = candles[-1]["high"] + 1
    with pytest.raises(ValueError):
        analyze_structure(candles)


def test_structure_requires_confirmed_pivots():
    with pytest.raises(ValueError):
        analyze_structure(_wave(1, 20))


def test_bullish_liquidity_sweep_is_detected():
    candles = _wave(1)
    swing = analyze_structure(candles)["swing_low"]
    candles[-1]["low"] = swing - 1
    candles[-1]["close"] = swing + 0.1
    result = analyze_structure(candles)
    assert result["bullish_liquidity_sweep"] is True


def test_bearish_liquidity_sweep_is_detected():
    candles = _wave(-1)
    swing = analyze_structure(candles)["swing_high"]
    candles[-1]["high"] = swing + 1
    candles[-1]["close"] = swing - 0.1
    result = analyze_structure(candles)
    assert result["bearish_liquidity_sweep"] is True


def test_break_of_structure_is_detected_from_closed_price():
    candles = _wave(1)
    swing = analyze_structure(candles)["swing_high"]
    candles[-1]["close"] = swing + 0.5
    candles[-1]["high"] = swing + 0.6
    candles[-1]["low"] = swing + 0.4
    result = analyze_structure(candles)
    assert result["bullish_bos"] is True
    assert result["bullish_choch"] is False
    assert result["bearish_bos"] is False



def test_change_of_character_flags_close_through_opposing_confirmed_swing():
    candles = _wave(1)
    baseline = analyze_structure(candles)
    assert baseline["trend"] == "BULLISH"
    swing = baseline["swing_low"]
    candles[-1]["close"] = swing - 0.2
    candles[-1]["low"] = swing - 0.3
    candles[-1]["high"] = swing - 0.1
    result = analyze_structure(candles)
    assert result["bearish_choch"] is True
    assert result["bullish_choch"] is False
    assert result["bearish_bos"] is False
    assert result["bullish_bos"] is False


def test_change_of_character_is_false_without_opposing_trend():
    result = analyze_structure(_wave(0))
    assert result["bullish_choch"] is False
    assert result["bearish_choch"] is False
