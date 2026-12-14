"""Deterministic, dependency-free port of selected Smart Money Signal calculations.

Uses completed OHLCV candles only. Indicator votes are diagnostics, never a
calibrated probability or a standalone instruction to enter a leveraged trade.
"""
from __future__ import annotations

import math
from statistics import median

DEFAULTS = {
    "supertrend_atr_period": 10,
    "supertrend_multiplier": 3.0,
    "cloud_fast_period": 10,
    "cloud_slow_period": 40,
    "rsi_period": 14,
    "wavetrend_channel": 25,
    "wavetrend_average": 50,
    "wavetrend_signal_smoothing": 4,
    "volume_lookback": 10,
    "volume_multiplier": 1.5,
    "required_votes": 2,
}


def _positive(value: object, name: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid_{name}") from exc
    if not math.isfinite(result) or result <= 0:
        raise ValueError(f"invalid_{name}")
    return result


def _ema(values: list[float], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    if period < 1:
        raise ValueError("period_must_be_positive")
    if len(values) < period:
        return out
    out[period - 1] = sum(values[:period]) / period
    alpha = 2.0 / (period + 1.0)
    for index in range(period, len(values)):
        previous = out[index - 1]
        assert previous is not None
        out[index] = alpha * values[index] + (1.0 - alpha) * previous
    return out


def _rma(values: list[float], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    if period < 1:
        raise ValueError("period_must_be_positive")
    if len(values) < period:
        return out
    out[period - 1] = sum(values[:period]) / period
    for index in range(period, len(values)):
        previous = out[index - 1]
        assert previous is not None
        out[index] = (previous * (period - 1) + values[index]) / period
    return out


def _sma(values: list[float], period: int) -> list[float | None]:
    return [
        None if index + 1 < period
        else sum(values[index - period + 1:index + 1]) / period
        for index in range(len(values))
    ]


def _wma(values: list[float], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    weights = list(range(1, period + 1))
    denominator = sum(weights)
    for index in range(period - 1, len(values)):
        window = values[index - period + 1:index + 1]
        out[index] = sum(value * weight for value, weight in zip(window, weights)) / denominator
    return out


def _vwma(values: list[float], volumes: list[float], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    for index in range(period - 1, len(values)):
        start = index - period + 1
        window_volume = volumes[start:index + 1]
        total_volume = sum(window_volume)
        if total_volume > 0:
            out[index] = sum(
                value * volume
                for value, volume in zip(values[start:index + 1], window_volume)
            ) / total_volume
    return out


def _hma(values: list[float], period: int) -> list[float | None]:
    half = max(1, period // 2)
    root = max(1, int(math.sqrt(period)))
    half_wma = _wma(values, half)
    full_wma = _wma(values, period)
    diff = [
        2 * half_wma[index] - full_wma[index]
        if half_wma[index] is not None and full_wma[index] is not None else 0.0
        for index in range(len(values))
    ]
    return _wma(diff, root)


def _composite_ma(
    closes: list[float], volumes: list[float], period: int
) -> list[float | None]:
    components = (
        _sma(closes, period),
        _ema(closes, period),
        _wma(closes, period),
        _vwma(closes, volumes, period),
        _hma(closes, period),
        _rma(closes, period),
    )
    out: list[float | None] = [None] * len(closes)
    for index in range(len(closes)):
        values = [component[index] for component in components]
        if all(value is not None for value in values):
            out[index] = sum(float(value) for value in values) / len(values)
    return out


def _rsi(closes: list[float], period: int) -> float | None:
    if len(closes) <= period:
        return None
    changes = [current - previous for previous, current in zip(closes, closes[1:])]
    gains = [max(change, 0.0) for change in changes]
    losses = [max(-change, 0.0) for change in changes]
    avg_gain = _rma(gains, period)[-1]
    avg_loss = _rma(losses, period)[-1]
    if avg_gain is None or avg_loss is None:
        return None
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    return 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)


def _true_ranges(
    highs: list[float], lows: list[float], closes: list[float]
) -> list[float]:
    ranges = []
    for index, (high, low) in enumerate(zip(highs, lows)):
        previous_close = closes[index - 1] if index else closes[index]
        ranges.append(max(
            high - low,
            abs(high - previous_close),
            abs(low - previous_close),
        ))
    return ranges


def _supertrend(
    highs: list[float], lows: list[float], closes: list[float],
    period: int, multiplier: float,
) -> tuple[int, float, float]:
    atr_series = _rma(_true_ranges(highs, lows, closes), period)
    atr = atr_series[-1]
    if atr is None or atr <= 0:
        raise ValueError("atr_unavailable")

    upper = lower = None
    trend = 1
    line = None
    for index, current_atr in enumerate(atr_series):
        if current_atr is None:
            continue
        midpoint = (highs[index] + lows[index]) / 2.0
        basic_upper = midpoint + multiplier * current_atr
        basic_lower = midpoint - multiplier * current_atr
        if upper is None:
            upper, lower = basic_upper, basic_lower
            line = lower
            continue
        previous_close = closes[index - 1]
        upper = basic_upper if basic_upper < upper or previous_close > upper else upper
        lower = basic_lower if basic_lower > lower or previous_close < lower else lower
        if trend == -1 and closes[index] > upper:
            trend = 1
        elif trend == 1 and closes[index] < lower:
            trend = -1
        line = lower if trend == 1 else upper

    assert line is not None
    return trend, float(line), float(atr)


def _ema_optional(
    values: list[float | None], period: int
) -> list[float | None]:
    """EMA that seeds only after a full contiguous window of valid observations."""
    if period < 1:
        raise ValueError("period_must_be_positive")
    out: list[float | None] = [None] * len(values)
    seed_values: list[float] = []
    seed_index = None
    alpha = 2.0 / (period + 1.0)
    for index, value in enumerate(values):
        if value is None:
            seed_values.clear()
            seed_index = None
            continue
        seed_values.append(float(value))
        if len(seed_values) > period:
            seed_values.pop(0)
        if seed_index is None and len(seed_values) == period:
            out[index] = sum(seed_values) / period
            seed_index = index
        elif seed_index is not None:
            previous = out[index - 1]
            if previous is not None:
                out[index] = alpha * float(value) + (1.0 - alpha) * previous
            else:
                seed_values = [float(value)]
                seed_index = None
    return out


def _sma_optional(
    values: list[float | None], period: int
) -> list[float | None]:
    if period < 1:
        raise ValueError("period_must_be_positive")
    out: list[float | None] = [None] * len(values)
    for index in range(period - 1, len(values)):
        window = values[index - period + 1:index + 1]
        if all(value is not None for value in window):
            out[index] = sum(float(value) for value in window) / period
    return out


def _wave_trend_series(
    highs: list[float], lows: list[float], closes: list[float],
    channel: int, average: int,
) -> list[float | None]:
    """Calculate WT1 with Pine-style warm-up; unavailable values stay None."""
    source = [
        (high + low + close) / 3.0
        for high, low, close in zip(highs, lows, closes)
    ]
    esa = _ema(source, channel)
    deviation = [
        abs(value - base) if base is not None else None
        for value, base in zip(source, esa)
    ]
    smooth_deviation = _ema_optional(deviation, channel)
    index_values = []
    for value, base, spread in zip(source, esa, smooth_deviation):
        if base is None or spread is None or spread == 0:
            index_values.append(None)
        else:
            index_values.append((value - base) / (0.015 * spread))
    return _ema_optional(index_values, average)


def _wave_trend(
    highs: list[float], lows: list[float], closes: list[float],
    channel: int, average: int,
) -> tuple[float | None, float | None, bool, bool]:
    wt1_series = _wave_trend_series(highs, lows, closes, channel, average)
    wt2_series = _sma_optional(
        wt1_series, DEFAULTS["wavetrend_signal_smoothing"]
    )
    wt1 = wt1_series[-1]
    wt2 = wt2_series[-1]
    previous_wt1 = wt1_series[-2] if len(wt1_series) > 1 else None
    previous_wt2 = wt2_series[-2] if len(wt2_series) > 1 else None
    bullish_cross = bool(
        wt1 is not None and wt2 is not None
        and previous_wt1 is not None and previous_wt2 is not None
        and previous_wt1 <= previous_wt2 and wt1 > wt2
    )
    bearish_cross = bool(
        wt1 is not None and wt2 is not None
        and previous_wt1 is not None and previous_wt2 is not None
        and previous_wt1 >= previous_wt2 and wt1 < wt2
    )
    return wt1, wt2, bullish_cross, bearish_cross


def _wave_trend_line(
    highs: list[float], lows: list[float], closes: list[float],
    channel: int, average: int,
) -> list[float | None]:
    """Return causally calculated WT1 values for confirmed-pivot divergence."""
    return _wave_trend_series(highs, lows, closes, channel, average)


def _confirmed_divergence(
    highs: list[float], lows: list[float], oscillator: list[float | None],
    left_bars: int = 2, right_bars: int = 2,
) -> dict:
    """Compare the last two confirmed price pivots with WT1; no unconfirmed pivot use."""
    swing_highs = []
    swing_lows = []
    end = len(highs) - right_bars
    for index in range(left_bars, end):
        if (
            highs[index] > max(highs[index - left_bars:index])
            and highs[index] >= max(highs[index + 1:index + right_bars + 1])
        ):
            if oscillator[index] is not None:
                swing_highs.append((index, highs[index], float(oscillator[index])))
        if (
            lows[index] < min(lows[index - left_bars:index])
            and lows[index] <= min(lows[index + 1:index + right_bars + 1])
        ):
            if oscillator[index] is not None:
                swing_lows.append((index, lows[index], float(oscillator[index])))

    bullish = bearish = False
    if len(swing_lows) >= 2:
        previous, current = swing_lows[-2:]
        bullish = current[1] < previous[1] and current[2] > previous[2]
    if len(swing_highs) >= 2:
        previous, current = swing_highs[-2:]
        bearish = current[1] > previous[1] and current[2] < previous[2]

    return {
        "bullish": bullish,
        "bearish": bearish,
        "method": "confirmed_2_2_pivots_vs_wavetrend_wt1",
        "confirmed_price_highs": len(swing_highs),
        "confirmed_price_lows": len(swing_lows),
    }


def analyze_smart_money(
    candles: list[dict],
    *,
    atr_period: int = DEFAULTS["supertrend_atr_period"],
    atr_multiplier: float = DEFAULTS["supertrend_multiplier"],
    volume_multiplier: float = DEFAULTS["volume_multiplier"],
) -> dict:
    """Calculate stable baseline settings for Supertrend, MA cloud, RSI, WT and volume."""
    if len(candles) < 60:
        raise ValueError("insufficient_history_for_smart_money")
    if (
        not isinstance(atr_period, int) or isinstance(atr_period, bool) or atr_period < 2
        or not isinstance(atr_multiplier, (int, float))
        or not math.isfinite(atr_multiplier) or atr_multiplier <= 0
        or not isinstance(volume_multiplier, (int, float))
        or not math.isfinite(volume_multiplier) or volume_multiplier <= 0
    ):
        raise ValueError("invalid_indicator_parameters")

    highs: list[float] = []
    lows: list[float] = []
    closes: list[float] = []
    opens: list[float] = []
    volumes: list[float] = []
    for row in candles:
        if not isinstance(row, dict):
            raise ValueError("invalid_ohlcv_row")
        op = _positive(row.get("open", row.get("close")), "open")
        high = _positive(row.get("high"), "high")
        low = _positive(row.get("low"), "low")
        close = _positive(row.get("close"), "close")
        try:
            volume = float(row.get("volume", 0) or 0)
        except (TypeError, ValueError) as exc:
            raise ValueError("invalid_volume") from exc
        if (
            not math.isfinite(volume) or volume < 0
            or high < max(op, close, low) or low > min(op, close, high)
        ):
            raise ValueError("invalid_ohlcv")
        highs.append(high)
        lows.append(low)
        closes.append(close)
        opens.append(op)
        volumes.append(volume)

    trend, supertrend_line, atr = _supertrend(
        highs, lows, closes, atr_period, atr_multiplier
    )
    cloud_fast = _composite_ma(closes, volumes, DEFAULTS["cloud_fast_period"])[-1]
    cloud_slow = _composite_ma(closes, volumes, DEFAULTS["cloud_slow_period"])[-1]
    ribbon_fast = _ema(closes, 12)[-1]
    ribbon_slow = _ema(closes, 26)[-1]
    rsi = _rsi(closes, DEFAULTS["rsi_period"])
    wt1, wt2, wt_bull_cross, wt_bear_cross = _wave_trend(
        highs, lows, closes,
        DEFAULTS["wavetrend_channel"], DEFAULTS["wavetrend_average"],
    )
    wt1_line = _wave_trend_line(
        highs, lows, closes,
        DEFAULTS["wavetrend_channel"], DEFAULTS["wavetrend_average"],
    )
    divergence = _confirmed_divergence(highs, lows, wt1_line)

    cloud = (
        "BULLISH" if cloud_fast is not None and cloud_slow is not None and cloud_fast > cloud_slow
        else (
            "BEARISH"
            if cloud_fast is not None and cloud_slow is not None and cloud_fast < cloud_slow
        )
        else "NEUTRAL"
    )
    ribbon = (
        "BULLISH" if ribbon_fast is not None and ribbon_slow is not None
        and ribbon_fast > ribbon_slow and closes[-1] > ribbon_fast
        else "BEARISH" if ribbon_fast is not None and ribbon_slow is not None
        and ribbon_fast < ribbon_slow and closes[-1] < ribbon_fast
        else "NEUTRAL"
    )
    momentum = (
        "BULLISH" if rsi is not None and rsi >= 50
        else "BEARISH" if rsi is not None and rsi < 50
        else "NEUTRAL"
    )

    lookback = DEFAULTS["volume_lookback"]
    baseline_values = volumes[-(lookback + 1):-1]
    volume_baseline = median(baseline_values) if baseline_values else 0.0
    volume_ratio = volumes[-1] / volume_baseline if volume_baseline > 0 else None
    volume_direction = "BULLISH" if closes[-1] >= opens[-1] else "BEARISH"
    volume_confirmed = volume_ratio is not None and volume_ratio >= volume_multiplier

    bullish_votes = sum((trend == 1, cloud == "BULLISH", momentum == "BULLISH"))
    bearish_votes = sum((trend == -1, cloud == "BEARISH", momentum == "BEARISH"))
    required_votes = DEFAULTS["required_votes"]
    direction = (
        "BULLISH" if bullish_votes >= required_votes and bullish_votes > bearish_votes
        else "BEARISH" if bearish_votes >= required_votes and bearish_votes > bullish_votes
        else "MIXED"
    )

    return {
        "settings": {
            **DEFAULTS,
            "supertrend_atr_period": atr_period,
            "supertrend_multiplier": atr_multiplier,
            "volume_multiplier": volume_multiplier,
            "volume_baseline": "previous_completed_bars_median",
            "wavetrend_source": "HLC3",
            "wavetrend_signal_smoothing": DEFAULTS["wavetrend_signal_smoothing"],
        },
        "supertrend": {
            "direction": "BULLISH" if trend == 1 else "BEARISH",
            "value": round(supertrend_line, 10),
            "atr": round(atr, 10),
            "period": atr_period,
            "multiplier": atr_multiplier,
        },
        "cloud": {
            "direction": cloud,
            "fast_ma": round(cloud_fast, 10) if cloud_fast is not None else None,
            "slow_ma": round(cloud_slow, 10) if cloud_slow is not None else None,
        },
        "ribbon": {
            "direction": ribbon,
            "fast_ema_12": round(ribbon_fast, 10) if ribbon_fast is not None else None,
            "slow_ema_26": round(ribbon_slow, 10) if ribbon_slow is not None else None,
        },
        "momentum": {
            "direction": momentum,
            "rsi_14": round(rsi, 4) if rsi is not None else None,
            "strength": round(abs(rsi - 50) * 2, 2) if rsi is not None else None,
        },
        "divergence": divergence,
        "trailing_stop_reference": {
            "method": "supertrend",
            "price": round(supertrend_line, 10),
            "direction": "LONG" if trend == 1 else "SHORT",
            "status": "DIAGNOSTIC_ONLY_NOT_AN_ACTIVE_EXIT",
        },
        "wavetrend": {
            "wt1": round(wt1, 4) if wt1 is not None else None,
            "wt2": round(wt2, 4) if wt2 is not None else None,
            "bullish_cross": wt_bull_cross,
            "bearish_cross": wt_bear_cross,
            "state": (
                "BULLISH" if wt1 is not None and wt2 is not None and wt1 > wt2
                else "BEARISH" if wt1 is not None and wt2 is not None and wt1 < wt2
                else "NEUTRAL"
            ),
        },
        "volume": {
            "direction": volume_direction,
            "ratio_vs_previous_10_bar_median": (
                round(volume_ratio, 4) if volume_ratio is not None else None
            ),
            # Keep the original public key for backward compatibility.
            "ratio_vs_10_bar_median": (
                round(volume_ratio, 4) if volume_ratio is not None else None
            ),
            "confirmed": volume_confirmed,
        },
        "confluence": {
            "direction": direction,
            "bullish_votes": bullish_votes,
            "bearish_votes": bearish_votes,
            "required_votes": required_votes,
            "components": ["supertrend", "ma_cloud", "rsi_midline"],
        },
        "calibration": "UNVALIDATED_INDICATOR_CONFLUENCE",
    }
