"""Small-sample-aware, deterministic moving-block bootstrap helpers."""

import math
import random
from collections.abc import Sequence


def _quantile(sorted_values: list[float], probability: float) -> float:
    position = (len(sorted_values) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return sorted_values[lower]
    weight = position - lower
    return sorted_values[lower] * (1 - weight) + sorted_values[upper] * weight


def bootstrap_mean_interval(
    values: Sequence[float],
    *,
    iterations: int = 1_000,
    confidence: float = 0.95,
    block_size: int | None = None,
    seed: int = 42,
) -> dict | None:
    """Return a circular moving-block bootstrap CI for a sample mean.

    The interval is withheld below 30 observations. Block resampling preserves
    some local serial dependence; it does not make overlapping market trades
    statistically independent or prove strategy profitability.
    """
    if len(values) < 30:
        return None
    numeric = [float(value) for value in values]
    if not all(math.isfinite(value) for value in numeric):
        raise ValueError("Bootstrap observations must be finite")
    if iterations < 200 or iterations > 20_000:
        raise ValueError("Bootstrap iterations must be between 200 and 20000")
    if not 0.5 < confidence < 1:
        raise ValueError("Confidence level must be between 0.5 and 1")
    size = block_size if block_size is not None else max(2, round(math.sqrt(len(numeric))))
    if not isinstance(size, int) or not 1 <= size <= len(numeric):
        raise ValueError("Bootstrap block size must be within the sample length")

    rng = random.Random(seed)
    n = len(numeric)
    means = []
    for _ in range(iterations):
        sample = []
        while len(sample) < n:
            start = rng.randrange(n)
            sample.extend(numeric[(start + offset) % n] for offset in range(size))
        sample = sample[:n]
        means.append(sum(sample) / n)

    means.sort()
    tail = (1 - confidence) / 2
    return {
        "lower": _quantile(means, tail),
        "upper": _quantile(means, 1 - tail),
        "confidence": confidence,
        "sample_size": n,
        "iterations": iterations,
        "block_size": size,
        "method": "circular_moving_block_bootstrap",
    }
