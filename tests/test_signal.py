import math

from adnani.engine.signal import build_signal


def _wave(direction: float, count: int = 80):
    rows = []
    for index in range(count):
        close = 100 + direction * 0.25 * index + 2 * math.sin(index * math.pi / 6)
        rows.append({
            "open": close,
            "high": close + 0.3,
            "low": close - 0.3,
            "close": close,
        })
    return rows


def test_insufficient_history_fails_closed():
    result = build_signal("XBTUSDTM", "1h", [])
    assert result["status"] == "REJECTED"
    assert result["reason"] == "insufficient_history"


def test_neutral_structure_does_not_generate_candidate():
    result = build_signal("XBTUSDTM", "1h", _wave(0))
    assert result["status"] == "NO_SIGNAL"


def test_bullish_structure_break_creates_non_live_candidate():
    candles = _wave(1)
    from adnani.engine.structure import analyze_structure

    swing = analyze_structure(candles)["swing_high"]
    candles[-1]["close"] = swing + 0.5
    candles[-1]["high"] = swing + 0.6
    candles[-1]["low"] = swing + 0.4
    result = build_signal("XBTUSDTM", "15m", candles)
    assert result["status"] == "CANDIDATE_NOT_LIVE"
    assert result["side"] == "LONG"
    assert result["trigger"] == "BULLISH_BOS"
    assert result["stop_loss"] < result["entry"] < result["take_profit"]
    assert result["stop_loss"] < result["entry"] < result["take_profit_1"]
    assert result["take_profit_1"] < result["take_profit_2"] < result["take_profit_3"]
    assert result["take_profit"] < result["take_profit_2"]


def test_bearish_structure_break_creates_non_live_candidate():
    candles = _wave(-1)
    from adnani.engine.structure import analyze_structure

    swing = analyze_structure(candles)["swing_low"]
    candles[-1]["close"] = swing - 0.5
    candles[-1]["low"] = swing - 0.6
    candles[-1]["high"] = swing - 0.4
    result = build_signal("XBTUSDTM", "15m", candles)
    assert result["status"] == "CANDIDATE_NOT_LIVE"
    assert result["side"] == "SHORT"
    assert result["trigger"] == "BEARISH_BOS"
    assert result["take_profit"] < result["entry"] < result["stop_loss"]
    assert result["take_profit_1"] < result["entry"] < result["stop_loss"]
    assert result["take_profit_3"] < result["take_profit_2"] < result["take_profit_1"]
    assert result["take_profit"] > result["take_profit_2"]


def test_candidate_can_include_risk_capped_position_size():
    candles = _wave(1)
    from adnani.engine.structure import analyze_structure

    swing = analyze_structure(candles)["swing_high"]
    candles[-1]["close"] = swing + 0.5
    candles[-1]["high"] = swing + 0.6
    candles[-1]["low"] = swing + 0.4
    result = build_signal(
        "XBTUSDTM", "15m", candles,
        account_equity=1_000, contract_multiplier=1,
        lot_size=0.1, max_leverage=5,
    )
    assert result["status"] == "CANDIDATE_NOT_LIVE"
    assert result["position_sizing"]["status"] == "SIZED"
    assert result["position_sizing"]["planned_risk_fraction"] <= 0.01


def test_candidate_is_rejected_if_risk_budget_cannot_buy_minimum_lot():
    candles = _wave(1)
    from adnani.engine.structure import analyze_structure

    swing = analyze_structure(candles)["swing_high"]
    candles[-1]["close"] = swing + 0.5
    candles[-1]["high"] = swing + 0.6
    candles[-1]["low"] = swing + 0.4
    result = build_signal(
        "XBTUSDTM", "15m", candles,
        account_equity=0.01, contract_multiplier=1,
        lot_size=1, max_leverage=20,
    )
    assert result["status"] == "REJECTED"
    assert result["reason"] == "below_minimum_lot_after_risk_and_leverage_caps"



def test_choch_alone_does_not_create_a_candidate_or_change_entry_gate():
    candles = _wave(1)
    from adnani.engine.structure import analyze_structure

    swing = analyze_structure(candles)["swing_low"]
    candles[-1]["close"] = swing - 0.2
    candles[-1]["high"] = swing - 0.1
    candles[-1]["low"] = swing - 0.3
    result = build_signal("XBTUSDTM", "15m", candles)
    assert result["status"] == "NO_SIGNAL"
    assert result["reason"] == "no_confirmed_structure_trigger"
