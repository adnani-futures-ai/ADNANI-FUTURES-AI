import pytest

from adnani.engine.statistics import bootstrap_mean_interval


def test_bootstrap_interval_is_deterministic_and_contains_stable_mean():
    values = [1.0] * 40
    result = bootstrap_mean_interval(values, iterations=300)
    assert result is not None
    assert result["lower"] == pytest.approx(1.0)
    assert result["upper"] == pytest.approx(1.0)
    assert result["method"] == "circular_moving_block_bootstrap"


def test_bootstrap_withholds_interval_for_small_samples():
    assert bootstrap_mean_interval([1.0] * 29) is None


def test_bootstrap_rejects_nonfinite_values_and_invalid_options():
    with pytest.raises(ValueError, match="finite"):
        bootstrap_mean_interval([1.0] * 29 + [float("nan")])
    with pytest.raises(ValueError, match="iterations"):
        bootstrap_mean_interval([1.0] * 30, iterations=10)
