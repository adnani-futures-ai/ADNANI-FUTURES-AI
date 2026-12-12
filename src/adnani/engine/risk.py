def validate_levels(entry: float, stop: float, target: float, side: str) -> tuple[bool, str]:
    if min(entry, stop, target) <= 0:
        return False, "non_positive_price"
    if side == "LONG" and not stop < entry < target:
        return False, "invalid_long_levels"
    if side == "SHORT" and not target < entry < stop:
        return False, "invalid_short_levels"
    risk = abs(entry - stop)
    reward = abs(target - entry)
    if risk == 0 or reward / risk < 1.5:
        return False, "risk_reward_below_1_5"
    return True, "accepted"
