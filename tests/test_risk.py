from adnani.engine.risk import validate_levels


def test_valid_long_levels():
    assert validate_levels(100, 95, 110, "LONG") == (True, "accepted")


def test_invalid_long_levels():
    assert validate_levels(100, 105, 110, "LONG")[0] is False


def test_low_reward_ratio():
    assert validate_levels(100, 95, 106, "LONG")[0] is False
