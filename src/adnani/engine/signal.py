from adnani.engine.risk import calculate_position_size, validate_levels
from adnani.engine.structure import analyze_structure


def build_signal(
    symbol: str,
    timeframe: str,
    candles: list[dict],
    *,
    account_equity: float | None = None,
    risk_fraction: float = 0.01,
    contract_multiplier: float = 1.0,
    lot_size: float = 1.0,
    max_leverage: float = 20.0,
    max_contracts: float | None = None,
    max_position_notional: float | None = None,
) -> dict:
    if len(candles) < 60:
        return {"status": "REJECTED", "reason": "insufficient_history", "symbol": symbol}

    try:
        structure = analyze_structure(candles)
    except (KeyError, TypeError, ValueError):
        return {"status": "REJECTED", "reason": "invalid_ohlc", "symbol": symbol}

    side = None
    if structure["trend"] == "BULLISH" and (
        structure["bullish_bos"] or structure["bullish_liquidity_sweep"]
    ):
        side = "LONG"
    elif structure["trend"] == "BEARISH" and (
        structure["bearish_bos"] or structure["bearish_liquidity_sweep"]
    ):
        side = "SHORT"
    if side is None:
        return {
            "status": "NO_SIGNAL",
            "reason": "no_confirmed_structure_trigger",
            "symbol": symbol,
            "structure": structure["trend"],
        }

    entry = structure["close"]
    swing_level = structure["swing_low"] if side == "LONG" else structure["swing_high"]
    if swing_level is None:
        return {"status": "NO_SIGNAL", "reason": "missing_confirmed_swing", "symbol": symbol}

    recent_range = (
        max(float(item["high"]) for item in candles[-20:])
        - min(float(item["low"]) for item in candles[-20:])
    )
    buffer = max(entry * 0.001, recent_range * 0.03)
    if side == "LONG":
        stop = swing_level - buffer
        distance = entry - stop
        target = entry + distance * 1.8
    else:
        stop = swing_level + buffer
        distance = stop - entry
        target = entry - distance * 1.8

    valid, reason = validate_levels(entry, stop, target, side)
    if not valid:
        return {"status": "REJECTED", "reason": reason, "symbol": symbol}

    result = {
        "status": "CANDIDATE_NOT_LIVE",
        "symbol": symbol,
        "timeframe": timeframe,
        "side": side,
        "entry": round(entry, 10),
        "stop_loss": round(stop, 10),
        "take_profit": round(target, 10),
        "take_profit_1": round(entry + distance if side == "LONG" else entry - distance, 10),
        "take_profit_2": round(
            entry + distance * 2 if side == "LONG" else entry - distance * 2, 10
        ),
        "take_profit_3": round(
            entry + distance * 3 if side == "LONG" else entry - distance * 3, 10
        ),
        "risk_reward": 1.8,
        "confidence": None,
        "structure": structure["trend"],
        "trigger": (
            "BULLISH_BOS" if structure["bullish_bos"] else
            "BULLISH_LIQUIDITY_SWEEP" if structure["bullish_liquidity_sweep"] else
            "BEARISH_BOS" if structure["bearish_bos"] else
            "BEARISH_LIQUIDITY_SWEEP"
        ),
        "note": (
            "Raw price-structure candidate only. Higher-timeframe confluence, "
            "funding/order-flow filters and out-of-sample validation are still required."
        ),
    }

    # Sizing is opt-in because a caller must supply actual equity and the
    # exchange's current contract specifications. No order is ever submitted.
    if account_equity is not None:
        try:
            sizing = calculate_position_size(
                equity=account_equity,
                entry=entry,
                stop=stop,
                side=side,
                risk_fraction=risk_fraction,
                contract_multiplier=contract_multiplier,
                lot_size=lot_size,
                max_leverage=max_leverage,
                max_contracts=max_contracts,
                max_position_notional=max_position_notional,
            )
        except ValueError as exc:
            return {
                "status": "REJECTED",
                "reason": "invalid_position_sizing_inputs",
                "detail": str(exc),
                "symbol": symbol,
            }
        result["position_sizing"] = sizing
        if sizing["status"] != "SIZED":
            result["status"] = "REJECTED"
            result["reason"] = sizing["reason"]
            return result

    return result
