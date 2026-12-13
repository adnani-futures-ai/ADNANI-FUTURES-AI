import math


def analyze_structure(
    candles: list[dict],
    *,
    left_bars: int = 2,
    right_bars: int = 2,
) -> dict:
    """Confirm swing points using past bars only and classify HH/HL or LH/LL structure."""
    if left_bars < 1 or right_bars < 1 or len(candles) < 30:
        raise ValueError("Insufficient candles or invalid pivot window")

    highs, lows, closes = [], [], []
    for candle in candles:
        try:
            high = float(candle["high"])
            low = float(candle["low"])
            close = float(candle["close"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Malformed OHLC data for structure analysis") from exc
        if not all(math.isfinite(value) and value > 0 for value in (high, low, close)):
            raise ValueError("Non-finite or non-positive OHLC data")
        if high < low or not low <= close <= high:
            raise ValueError("Invalid OHLC range for structure analysis")
        highs.append(high)
        lows.append(low)
        closes.append(close)

    swing_highs = []
    swing_lows = []
    end = len(candles) - right_bars
    for index in range(left_bars, end):
        left_highs = highs[index - left_bars:index]
        right_highs = highs[index + 1:index + right_bars + 1]
        left_lows = lows[index - left_bars:index]
        right_lows = lows[index + 1:index + right_bars + 1]
        if highs[index] > max(left_highs) and highs[index] >= max(right_highs):
            swing_highs.append({"index": index, "price": highs[index]})
        if lows[index] < min(left_lows) and lows[index] <= min(right_lows):
            swing_lows.append({"index": index, "price": lows[index]})

    last_high = swing_highs[-1] if swing_highs else None
    last_low = swing_lows[-1] if swing_lows else None
    trend = "NEUTRAL"
    if len(swing_highs) >= 2 and len(swing_lows) >= 2:
        previous_high, current_high = swing_highs[-2:]
        previous_low, current_low = swing_lows[-2:]
        if (
            current_high["price"] > previous_high["price"]
            and current_low["price"] > previous_low["price"]
        ):
            trend = "BULLISH"
        elif (
            current_high["price"] < previous_high["price"]
            and current_low["price"] < previous_low["price"]
        ):
            trend = "BEARISH"

    last_close = closes[-1]
    # BOS continues the established swing trend; CHoCH breaks the opposing swing.
    # Keeping these mutually exclusive avoids labeling one break as both events.
    bullish_bos = bool(
        trend == "BULLISH" and last_high and last_close > last_high["price"]
    )
    bearish_bos = bool(
        trend == "BEARISH" and last_low and last_close < last_low["price"]
    )
    bullish_choch = bool(
        trend == "BEARISH" and last_high and last_close > last_high["price"]
    )
    bearish_choch = bool(
        trend == "BULLISH" and last_low and last_close < last_low["price"]
    )
    bullish_sweep = bool(
        last_low and lows[-1] < last_low["price"] and last_close > last_low["price"]
    )
    bearish_sweep = bool(
        last_high and highs[-1] > last_high["price"] and last_close < last_high["price"]
    )

    return {
        "trend": trend,
        "close": last_close,
        "swing_high": last_high["price"] if last_high else None,
        "swing_low": last_low["price"] if last_low else None,
        "swing_high_index": last_high["index"] if last_high else None,
        "swing_low_index": last_low["index"] if last_low else None,
        "bullish_bos": bullish_bos,
        "bearish_bos": bearish_bos,
        "bullish_choch": bullish_choch,
        "bearish_choch": bearish_choch,
        "bullish_liquidity_sweep": bullish_sweep,
        "bearish_liquidity_sweep": bearish_sweep,
        "confirmed_swing_highs": len(swing_highs),
        "confirmed_swing_lows": len(swing_lows),
        "method": f"confirmed {left_bars}/{right_bars} bar pivots; HH/HL and LH/LL",
    }
