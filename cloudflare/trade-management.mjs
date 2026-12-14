const TARGET_R = [1, 1.5, 2, 3];
const PARTIAL_FRACTION = 0.25;

function finite(value) {
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

function favorable(direction, a, b) {
  return direction === "LONG" ? a > b : a < b;
}

function crossed(direction, high, low, level, kind) {
  if (kind === "target") return direction === "LONG" ? high >= level : low <= level;
  return direction === "LONG" ? low <= level : high >= level;
}

export function createTradeManagementState(signal) {
  const entry = finite(signal?.entry_price);
  const stop = finite(signal?.stop_loss);
  const direction = signal?.direction;
  if (!entry || !stop || !["LONG", "SHORT"].includes(direction)) {
    throw new Error("A valid direction, entry and stop are required");
  }
  const risk = direction === "LONG" ? entry - stop : stop - entry;
  if (!(risk > 0)) throw new Error("Initial stop must define positive risk");
  const targets = TARGET_R.map((r) => entry + (direction === "LONG" ? 1 : -1) * risk * r);
  if (targets.some((price) => price <= 0)) throw new Error("Invalid target ladder");
  return {
    version: "paper-tp-ladder-v1",
    direction,
    entry,
    initialStop: stop,
    currentStop: stop,
    risk,
    targets,
    hit: [false, false, false, false],
    remainingFraction: 1,
    realizedR: 0,
    lastCandleAt: null,
    exitWarningActive: false,
  };
}

/**
 * Pure, idempotent-per-candle paper manager. It never submits exchange orders.
 * If a stop and target are both inside one OHLC candle, stop wins conservatively.
 * At most one target is booked per candle because OHLC cannot reveal intrabar order.
 */
export function evaluateTradeManagement(state, candle, market = {}) {
  if (!state || state.version !== "paper-tp-ladder-v1") throw new Error("Unsupported management state");
  const high = finite(candle?.high), low = finite(candle?.low), close = finite(candle?.close);
  const timestamp = finite(candle?.timestamp);
  if (high === null || low === null || high < low || close === null || timestamp === null) {
    return { state, action: "NOOP", reason: "invalid_candle" };
  }
  if (state.lastCandleAt !== null && timestamp <= state.lastCandleAt) {
    return { state, action: "NOOP", reason: "duplicate_or_old_candle" };
  }
  const next = { ...state, hit: [...state.hit], lastCandleAt: timestamp, exitWarningActive: false };
  const stopHit = crossed(state.direction, high, low, state.currentStop, "stop");
  const nextIndex = next.hit.findIndex((hit) => !hit);
  const targetHit = nextIndex >= 0 && crossed(state.direction, high, low, state.targets[nextIndex], "target");

  if (stopHit) {
    const reason = targetHit ? "stop_and_target_same_candle_stop_assumed" : "protective_stop_hit";
    const stopR = (state.direction === "LONG" ? state.currentStop - state.entry : state.entry - state.currentStop) / state.risk;
    next.realizedR = Number((state.realizedR + state.remainingFraction * stopR).toFixed(8));
    next.remainingFraction = 0;
    return { state: next, action: "STOP_EXIT", exitPrice: state.currentStop, realizedR: next.realizedR, reason };
  }

  if (targetHit) {
    next.hit[nextIndex] = true;
    next.remainingFraction = Number(Math.max(0, state.remainingFraction - PARTIAL_FRACTION).toFixed(8));
    next.realizedR = Number((state.realizedR + PARTIAL_FRACTION * TARGET_R[nextIndex]).toFixed(8));
    if (nextIndex === 0) next.currentStop = state.entry;
    else if (nextIndex === 1) next.currentStop = state.targets[0];
    else if (nextIndex === 2) {
      const structuralStop = finite(market.structuralStop);
      if (structuralStop !== null && favorable(state.direction, structuralStop, next.currentStop) &&
          (state.direction === "LONG" ? structuralStop < close : structuralStop > close)) {
        next.currentStop = structuralStop;
      } else {
        next.currentStop = state.targets[1];
      }
    }
    return {
      state: next,
      action: nextIndex === 3 ? "TP4_EXIT" : "TP" + (nextIndex + 1),
      target: state.targets[nextIndex],
      partialFraction: PARTIAL_FRACTION,
      remainingFraction: next.remainingFraction,
      currentStop: next.currentStop,
      realizedR: next.realizedR,
      recommendation: nextIndex === 3 ? "EXIT_ALL" : "SECURE_PARTIAL_AND_REASSESS",
    };
  }

  const trends = market.trends || {};
  const opposite = state.direction === "LONG" ? "BEARISH" : "BULLISH";
  const confirmedReversal = trends["1h"] === opposite && trends["15m"] === opposite;
  const nearStop = state.direction === "LONG"
    ? low >= state.currentStop && (low - state.currentStop) / state.risk <= 0.2
    : high <= state.currentStop && (state.currentStop - high) / state.risk <= 0.2;
  if (state.hit.some(Boolean) && (confirmedReversal || nearStop)) {
    next.exitWarningActive = true;
    return {
      state: next,
      action: "EXIT_WARNING",
      reason: confirmedReversal ? "confirmed_1h_15m_reversal" : "price_near_protective_stop",
      recommendation: "CONSIDER_EXIT_OR_PROTECT_REMAINDER",
      currentStop: next.currentStop,
      remainingFraction: next.remainingFraction,
      realizedR: next.realizedR,
    };
  }
  return { state: next, action: "HOLD", currentStop: next.currentStop, remainingFraction: next.remainingFraction, realizedR: next.realizedR };
}
