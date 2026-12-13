import math

import pytest

from adnani.engine.smart_money import analyze_smart_money


def _candles(direction: float = 1.0, count: int = 100):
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


def test_smart_money_engine_returns_expected_components():
    result = analyze_smart_money(_candles())
    assert result["supertrend"]["direction"] in {"BULLISH", "BEARISH"}
    assert result["cloud"]["direction"] == "BULLISH"
    assert result["momentum"]["rsi_14"] is not None
    assert result["confluence"]["required_votes"] == 2
    assert result["calibration"] == "UNVALIDATED_INDICATOR_CONFLUENCE"


def test_smart_money_engine_handles_bearish_market():
    result = analyze_smart_money(_candles(-1))
    assert result["cloud"]["direction"] == "BEARISH"
    assert result["momentum"]["direction"] == "BEARISH"


def test_smart_money_engine_fails_closed_on_short_history():
    with pytest.raises(ValueError, match="insufficient_history"):
        analyze_smart_money(_candles(count=40))


def test_smart_money_engine_rejects_invalid_ohlcv():
    candles = _candles()
    candles[-1]["low"] = candles[-1]["high"] + 1
    with pytest.raises(ValueError, match="invalid_ohlcv"):
        analyze_smart_money(candles)


def test_smart_money_engine_accepts_missing_volume_as_unconfirmed():
    candles = _candles()
    for candle in candles:
        candle.pop("volume")
    result = analyze_smart_money(candles)
    assert result["volume"]["confirmed"] is False
    assert result["volume"]["ratio_vs_10_bar_median"] is None
