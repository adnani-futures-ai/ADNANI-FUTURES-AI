"""Deterministic Python port of selected Smart Money Signal Pine v5 logic.

This module is deliberately dependency-free and uses completed OHLCV candles only.
It reports indicator state, not a calibrated win probability or an execution instruction.
"""
from __future__ import annotations

import math
from statistics import median


def _finite_positive(value: object, name: str) -> float:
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
    for i in range(period, len(values)):
        previous = out[i - 1]
        assert previous is not None
        out[i] = alpha * values[i] + (1.0 - alpha) * previous
    return out


def _rma(values: list[float], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    if len(values) < period:
        return out
    out[period - 1] = sum(values[:period]) / period
    for i in range(period, len(values)):
        previous = out[i - 1]
        assert previous is not None
        out[i] = (previous * (period - 1) + values[i]) / period
    return out


def _sma(values: list[float], period: int) -> list[float | None]:
    return [
        None if index + 1 < period else sum(values[index - period + 1:index + 1]) / period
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
                value * volume for value, volume in zip(values[start:index + 1], window_volume)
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
    components = [
        _sma(closes, period),
        _ema(closes, period),
        _wma(closes, period),
        _vwma(closes, volumes, period),
        _hma(closes, period),
        _rma(closes, period),
    ]
    out: list[float | None] = [None] * len(closes)
    for index in range(len(closes)):
        values = [component[index] for component in components]
        if all(value is not None for value in values):
            out[index] = sum(float(value) for value in values) / len(values)
    return out


def _rsi(closes: list[float], period: int = 14) -> float | None:
    if len(closes) <= period:
        return None
    gains, losses = [], []
    for previous, current in zip(closes, closes[1:]):
        change = current - previous
        gains.append(max(change, 0.0))
        losses.append(max(-change, 0.0))
    avg_gain = _rma(gains, period)[-1]
    avg_loss = _rma(losses, period)[-1]
    if avg_gain is None or avg_loss is None:
        return None
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    return 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)


def _true_ranges(highs: list[float], lows: list[float], closes: list[float]) -> list[float]:
    result = []
    for i, (high, low) in enumerate(zip(highs, lows)):
        previous_close = closes[i - 1] if i else closes[i]
        result.append(max(high - low, abs(high - previous_close), abs(low - previous_close)))
    return result


def _wave_trend(closes: list[float], channel: int = 25, average: int = 50) -> tuple[float | None, float | None]:
    typical = closes
    esa = _ema(typical, channel)
    deviation = [abs(value - base) if base is not None else 0.0
                 for value, base in zip(typical, esa)]
    d = _ema(deviation, channel)
    ci = []
    for value, base, spread in zip(typical, esa, d):
        if base is None or spread is None or spread == 0:
            ci.append(0.0)
        else:
            ci.append((value - base) / (0.015 * spread))
    wt1_series = _ema(ci, average)
    wt1 = wt1_series[-1]
    valid = [value for value in wt1_series[-3:] if value is not None]
    wt2 = sum(valid) / len(valid) if len(valid) == 3 else None
    return wt1, wt2


def analyze_smart_money(candles: list[dict], *, atr_period: int = 10,
                        atr_multiplier: float = 3.0) -> dict:
    """Calculate Supertrend, MA cloud, RSI, WaveTrend and volume confirmation."""
    if len(candles) < 60:
        raise ValueError("insufficient_history_for_smart_money")
    if atr_period < 2 or not math.isfinite(atr_multiplier) or atr_multiplier <= 0:
        raise ValueError("invalid_supertrend_parameters")

    opens, highs, lows, closes, volumes = [], [], [], [], []
    for row in candles:
        op = _finite_positive(row.get("open", row.get("close")), "open")
        hi = _finite_positive(row.get("high"), "high")
        lo = _finite_positive(row.get("low"), "low")
        cl = _finite_positive(row.get("close"), "close")
        vol = float(row.get("volume", 0) or 0)
        if not math.isfinite(vol) or vol < 0 or hi < max(op, cl, lo) or lo > min(op, cl, hi):
            raise ValueError("invalid_ohlcv")
        opens.append(op)
        highs.append(hi)
        lows.append(lo)
        closes.append(cl)
        volumes.append(vol)

    atr_series = _rma(_true_ranges(highs, lows, closes), atr_period)
    atr = atr_series[-1]
    if atr is None or atr <= 0:
        raise ValueError("atr_unavailable")

    # Standard Supertrend state machine. Only completed candles are supplied by KuCoin adapter.
    final_upper = final_lower = None
    trend = 1
    supertrend_value = None
    for i, current_atr in enumerate(atr_series):
        if current_atr is None:
            continue
        midpoint = (highs[i] + lows[i]) / 2.0
        basic_upper = midpoint + atr_multiplier * current_atr
        basic_lower = midpoint - atr_multiplier * current_atr
        if final_upper is None:
            final_upper, final_lower = basic_upper, basic_lower
            supertrend_value = final_lower
            continue
        previous_close = closes[i - 1]
        final_upper = (basic_upper if basic_upper < final_upper or previous_close > final_upper
                       else final_upper)
        final_lower = (basic_lower if basic_lower > final_lower or previous_close < final_lower
                       else final_lower)
        if trend == -1 and closes[i] > final_upper:
            trend = 1
        elif trend == 1 and closes[i] < final_lower:
            trend = -1
        supertrend_value = final_lower if trend == 1 else final_upper

    cloud_fast = _composite_ma(closes, volumes, 10)[-1]
    cloud_slow = _composite_ma(closes, volumes, 40)[-1]
    ribbon_fast = _ema(closes, 12)[-1]
    ribbon_slow = _ema(closes, 26)[-1]
    rsi = _rsi(closes, 14)
    wt1, wt2 = _wave_trend(closes)
    cloud = ("BULLISH" if cloud_fast is not None and cloud_slow is not None and cloud_fast > cloud_slow
             else "BEARISH" if cloud_fast is not None and cloud_slow is not None and cloud_fast < cloud_slow
             else "NEUTRAL")
    ribbon = (
        "BULLISH" if ribbon_fast is not None and ribbon_slow is not None
        and ribbon_fast > ribbon_slow and closes[-1] > ribbon_fast
        else "BEARISH" if ribbon_fast is not None and ribbon_slow is not None
        and ribbon_fast < ribbon_slow and closes[-1] < ribbon_fast
        else "NEUTRAL"
    )
    momentum = ("BULLISH" if rsi is not None and rsi >= 50
                else "BEARISH" if rsi is not None and rsi < 50 else "NEUTRAL")

    recent_volume = volumes[-10:]
    volume_baseline = median(recent_volume) if recent_volume else 0.0
    volume_ratio = volumes[-1] / volume_baseline if volume_baseline > 0 else None
    volume_direction = ("BULLISH" if closes[-1] >= opens[-1] else "BEARISH")
    volume_confirmed = volume_ratio is not None and volume_ratio >= 1.5

    bullish_votes = sum((trend == 1, cloud == "BULLISH", momentum == "BULLISH"))
    bearish_votes = sum((trend == -1, cloud == "BEARISH", momentum == "BEARISH"))
    direction = ("BULLISH" if bullish_votes >= 2 and bullish_votes > bearish_votes
                 else "BEARISH" if bearish_votes >= 2 and bearish_votes > bullish_votes
                 else "MIXED")

    return {
        "supertrend": {
            "direction": "BULLISH" if trend == 1 else "BEARISH",
            "value": round(float(supertrend_value), 10),
            "atr": round(float(atr), 10),
            "period": atr_period,
            "multiplier": atr_multiplier,
        },
        "cloud": {"direction": cloud, "fast_ma": cloud_fast, "slow_ma": cloud_slow},
        "ribbon": {
            "direction": ribbon,
            "fast_ema_12": ribbon_fast,
            "slow_ema_26": ribbon_slow,
        },
        "momentum": {
            "direction": momentum,
            "rsi_14": round(rsi, 4) if rsi is not None else None,
            "strength": round(abs(rsi - 50) * 2, 2) if rsi is not None else None,
        },
        "wavetrend": {
            "wt1": round(wt1, 4) if wt1 is not None else None,
            "wt2": round(wt2, 4) if wt2 is not None else None,
            "bullish_cross": bool(wt1 is not None and wt2 is not None and wt1 > wt2),
            "bearish_cross": bool(wt1 is not None and wt2 is not None and wt1 < wt2),
        },
        "volume": {
            "direction": volume_direction,
            "ratio_vs_10_bar_median": round(volume_ratio, 4) if volume_ratio is not None else None,
            "confirmed": volume_confirmed,
        },
        "confluence": {
            "direction": direction,
            "bullish_votes": bullish_votes,
            "bearish_votes": bearish_votes,
            "required_votes": 2,
        },
        "calibration": "UNVALIDATED_INDICATOR_CONFLUENCE",
    }
