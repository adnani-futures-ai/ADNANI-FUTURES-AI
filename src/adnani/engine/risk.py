import math


def validate_levels(entry: float, stop: float, target: float, side: str) -> tuple[bool, str]:
    values = (entry, stop, target)
    if not all(math.isfinite(value) for value in values):
        return False, "non_finite_price"
    if min(values) <= 0:
        return False, "non_positive_price"
    if side == "LONG" and not stop < entry < target:
        return False, "invalid_long_levels"
    if side == "SHORT" and not target < entry < stop:
        return False, "invalid_short_levels"
    if side not in ("LONG", "SHORT"):
        return False, "invalid_side"
    risk = abs(entry - stop)
    reward = abs(target - entry)
    if risk == 0 or reward / risk < 1.5:
        return False, "risk_reward_below_1_5"
    return True, "accepted"


def calculate_position_size(
    *,
    equity: float,
    entry: float,
    stop: float,
    side: str,
    risk_fraction: float = 0.01,
    contract_multiplier: float = 1.0,
    lot_size: float = 1.0,
    max_leverage: float = 1.0,
    max_contracts: float | None = None,
    max_position_notional: float | None = None,
) -> dict:
    """Calculate a risk-capped linear-contract quantity; never places an order.

    The stop-risk budget is equity * risk_fraction. Quantity is rounded down
    to the contract lot step and capped by leverage, notional and contract
    quantity limits. Fees, funding, slippage, gaps and liquidation risk are
    not included, so realized loss can exceed the planned stop-risk budget.
    """
    numeric = {
        "equity": equity,
        "entry": entry,
        "stop": stop,
        "risk_fraction": risk_fraction,
        "contract_multiplier": contract_multiplier,
        "lot_size": lot_size,
        "max_leverage": max_leverage,
    }
    if max_contracts is not None:
        numeric["max_contracts"] = max_contracts
    if max_position_notional is not None:
        numeric["max_position_notional"] = max_position_notional
    if not all(math.isfinite(value) for value in numeric.values()):
        raise ValueError("Position sizing inputs must be finite")
    if equity <= 0 or entry <= 0 or stop <= 0:
        raise ValueError("Equity and prices must be positive")
    if side == "LONG" and not stop < entry:
        raise ValueError("A LONG stop must be below entry")
    if side == "SHORT" and not entry < stop:
        raise ValueError("A SHORT stop must be above entry")
    if side not in ("LONG", "SHORT"):
        raise ValueError("Side must be LONG or SHORT")
    if not 0 < risk_fraction <= 0.01:
        raise ValueError("Risk fraction must be greater than zero and at most 1%")
    if contract_multiplier <= 0 or lot_size <= 0:
        raise ValueError("Contract multiplier and lot size must be positive")
    if not 1 <= max_leverage <= 125:
        raise ValueError("Maximum leverage must be between 1x and 125x")
    if max_contracts is not None and max_contracts <= 0:
        raise ValueError("Maximum contracts must be positive")
    if max_position_notional is not None and max_position_notional <= 0:
        raise ValueError("Maximum position notional must be positive")

    risk_budget = equity * risk_fraction
    risk_per_contract = abs(entry - stop) * contract_multiplier
    if not math.isfinite(risk_per_contract) or risk_per_contract <= 0:
        raise ValueError("Per-contract stop risk must be positive and finite")

    risk_limited = risk_budget / risk_per_contract
    leverage_notional_cap = equity * max_leverage
    notional_cap = min(
        leverage_notional_cap,
        max_position_notional if max_position_notional is not None else math.inf,
    )
    notional_limited = notional_cap / (entry * contract_multiplier)
    quantity_cap = min(
        risk_limited,
        notional_limited,
        max_contracts if max_contracts is not None else math.inf,
    )
    # A small relative epsilon avoids losing a valid lot to binary float noise.
    quantity = math.floor((quantity_cap + lot_size * 1e-12) / lot_size) * lot_size
    quantity = round(quantity, 12)
    if quantity < lot_size:
        return {
            "status": "REJECTED",
            "reason": "below_minimum_lot_after_risk_and_leverage_caps",
            "risk_budget": round(risk_budget, 12),
            "risk_per_contract": round(risk_per_contract, 12),
            "quantity": 0.0,
        }

    notional = quantity * entry * contract_multiplier
    planned_stop_loss = quantity * risk_per_contract
    return {
        "status": "SIZED",
        "quantity": quantity,
        "risk_budget": round(risk_budget, 12),
        "risk_per_contract": round(risk_per_contract, 12),
        "planned_stop_loss": round(planned_stop_loss, 12),
        "planned_risk_fraction": round(planned_stop_loss / equity, 12),
        "notional": round(notional, 12),
        "estimated_initial_margin": round(notional / max_leverage, 12),
        "max_leverage": max_leverage,
        "lot_size": lot_size,
        "note": (
            "Sizing estimate only. Fees, funding, slippage, gaps and liquidation "
            "are excluded; no exchange order is placed."
        ),
    }
