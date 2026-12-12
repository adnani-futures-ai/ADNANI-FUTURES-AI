import pytest

from adnani.engine.risk import calculate_position_size, validate_levels


def test_valid_long_levels():
    assert validate_levels(100, 95, 110, "LONG") == (True, "accepted")


def test_invalid_long_levels():
    assert validate_levels(100, 105, 110, "LONG")[0] is False


def test_low_reward_ratio():
    assert validate_levels(100, 95, 106, "LONG")[0] is False


def test_rejects_non_finite_signal_levels():
    assert validate_levels(float("nan"), 95, 110, "LONG") == (False, "non_finite_price")


def test_position_size_respects_one_percent_risk_budget():
    result = calculate_position_size(
        equity=1_000, entry=100, stop=95, side="LONG",
        risk_fraction=0.01, contract_multiplier=1, lot_size=0.1,
        max_leverage=5,
    )
    assert result["status"] == "SIZED"
    assert result["quantity"] == 2.0
    assert result["planned_stop_loss"] == 10.0
    assert result["planned_risk_fraction"] <= 0.01


def test_position_size_respects_leverage_cap():
    result = calculate_position_size(
        equity=100, entry=100, stop=99.9, side="LONG",
        risk_fraction=0.01, contract_multiplier=1, lot_size=0.01,
        max_leverage=2,
    )
    assert result["status"] == "SIZED"
    assert result["notional"] <= 200


def test_position_size_respects_contract_and_notional_caps():
    result = calculate_position_size(
        equity=10_000, entry=100, stop=90, side="SHORT",
        contract_multiplier=1, lot_size=0.1, max_leverage=10,
        max_contracts=3, max_position_notional=250,
    )
    assert result["status"] == "SIZED"
    assert result["quantity"] == 2.5
    assert result["notional"] == 250


def test_rejects_position_when_minimum_lot_exceeds_risk_budget():
    result = calculate_position_size(
        equity=10, entry=100, stop=90, side="LONG",
        contract_multiplier=1, lot_size=1, max_leverage=20,
    )
    assert result["status"] == "REJECTED"
    assert result["quantity"] == 0


@pytest.mark.parametrize(
    "kwargs",
    [
        {"equity": 0, "entry": 100, "stop": 95, "side": "LONG"},
        {"equity": 100, "entry": 95, "stop": 100, "side": "LONG"},
        {"equity": 100, "entry": 100, "stop": 95, "side": "BUY"},
        {"equity": 100, "entry": 100, "stop": 95, "side": "LONG", "risk_fraction": 0.02},
        {"equity": 100, "entry": 100, "stop": 95, "side": "LONG", "max_leverage": 0},
    ],
)
def test_rejects_invalid_position_sizing_inputs(kwargs):
    with pytest.raises(ValueError):
        calculate_position_size(**kwargs)
