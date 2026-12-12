from statistics import mean

from adnani.engine.risk import validate_levels


def build_signal(symbol: str, timeframe: str, candles: list[dict]) -> dict:
    if len(candles) < 60:
        return {"status": "REJECTED", "reason": "insufficient_history", "symbol": symbol}

    closes = [float(item["close"]) for item in candles]
    highs = [float(item["high"]) for item in candles]
    lows = [float(item["low"]) for item in candles]
    if any(value <= 0 for value in closes) or any(
        high < low for high, low in zip(highs, lows)
    ):
        return {"status": "REJECTED", "reason": "invalid_ohlc", "symbol": symbol}

    fast, slow, entry = mean(closes[-8:]), mean(closes[-34:]), closes[-1]
    width = max(highs[-20:]) - min(lows[-20:])
    if width <= 0 or fast == slow:
        return {"status": "NO_SIGNAL", "reason": "no_directional_bias", "symbol": symbol}

    side = "LONG" if fast > slow else "SHORT"
    distance = max(width * 0.35, entry * 0.002)
    if side == "LONG":
        stop, target = entry - distance, entry + distance * 1.8
    else:
        stop, target = entry + distance, entry - distance * 1.8

    valid, reason = validate_levels(entry, stop, target, side)
    if not valid:
        return {"status": "REJECTED", "reason": reason, "symbol": symbol}

    return {
        "status": "CANDIDATE_NOT_LIVE",
        "symbol": symbol,
        "timeframe": timeframe,
        "side": side,
        "entry": round(entry, 10),
        "stop_loss": round(stop, 10),
        "take_profit": round(target, 10),
        "risk_reward": 1.8,
        "confidence": None,
        "note": "Unvalidated prototype. No backtest or forward test has been performed.",
    }
