from scripts.walk_forward_validation import (
    FOLD_COUNT,
    FOLD_TEST_BARS,
    HISTORY_DAYS,
    WARMUP_BARS,
    BASE_INTERVAL_MS,
    base_timeframe_history_start,
    HIGHER_TIMEFRAME_INTERVALS_MS,
    higher_timeframe_history_start,
)


def test_base_timeframe_history_includes_warmup_outside_all_oos_folds():
    end_ms = 1_800_000_000_000
    start_ms = base_timeframe_history_start(end_ms)
    required_bars = FOLD_COUNT * FOLD_TEST_BARS + WARMUP_BARS

    assert required_bars == 7_800
    assert start_ms % BASE_INTERVAL_MS == 0
    assert end_ms - start_ms == required_bars * BASE_INTERVAL_MS


def test_walk_forward_loads_confirmed_higher_timeframe_warmup_before_first_fold():
    end_ms = 1_800_000_000_000
    earliest_test_start = end_ms - FOLD_COUNT * FOLD_TEST_BARS * 15 * 60_000
    assert FOLD_COUNT == 8
    assert HISTORY_DAYS == 80

    for timeframe, interval_ms in HIGHER_TIMEFRAME_INTERVALS_MS.items():
        start_ms = higher_timeframe_history_start(end_ms, interval_ms)
        assert start_ms % interval_ms == 0
        assert start_ms <= earliest_test_start - 30 * 4 * 60 * 60_000
        assert (end_ms - start_ms) // interval_ms < (2_100 if timeframe == "1h" else 600)


def test_walk_forward_rejects_unknown_higher_timeframe_interval():
    import pytest

    with pytest.raises(ValueError, match="Unsupported higher-timeframe"):
        higher_timeframe_history_start(1_800_000_000_000, 15 * 60_000)
