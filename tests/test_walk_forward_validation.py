from scripts.walk_forward_validation import (
    HIGHER_TIMEFRAME_INTERVALS_MS,
    higher_timeframe_history_start,
)


def test_walk_forward_loads_confirmed_higher_timeframe_warmup_before_first_fold():
    end_ms = 1_800_000_000_000
    earliest_test_start = end_ms - 3 * 960 * 15 * 60_000

    for timeframe, interval_ms in HIGHER_TIMEFRAME_INTERVALS_MS.items():
        start_ms = higher_timeframe_history_start(end_ms, interval_ms)
        assert start_ms % interval_ms == 0
        assert start_ms <= earliest_test_start - 30 * 4 * 60 * 60_000
        assert (end_ms - start_ms) // interval_ms < (900 if timeframe == "1h" else 300)


def test_walk_forward_rejects_unknown_higher_timeframe_interval():
    import pytest

    with pytest.raises(ValueError, match="Unsupported higher-timeframe"):
        higher_timeframe_history_start(1_800_000_000_000, 15 * 60_000)
