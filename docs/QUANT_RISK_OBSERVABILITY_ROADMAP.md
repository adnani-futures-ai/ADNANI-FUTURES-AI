# Quantitative Risk and Observability Upgrade

## Release contract

This work is isolated on `feature/quant-risk-observability`, based on the current draft signal-ledger branch. It does not change the active Worker, staging deployment, D1 data, Telegram webhook, credentials, or exchange permissions. It adds pure, independently testable analysis functions and extends CI. It does not submit orders.

## New independent engine

`cloudflare/quant-engine.mjs` provides deterministic, side-effect-free functions:

- Market-regime classification from candle returns, directional slope and path efficiency: TRENDING, RANGING, TRANSITIONAL, HIGH_VOLATILITY or UNKNOWN.
- A second independent trend vote using linear regression over completed closes. This is intentionally a different calculation from the existing swing-pivot structure detector.
- False-breakout detection when a candle trades beyond a prior range boundary but closes back inside.
- Relative-volume comparison against the median of prior observations.
- A signal-quality score with explicit reasons and hard blockers.
- News-risk window evaluation over a supplied event feed. Missing feed is UNKNOWN, never silently treated as safe.
- Position-risk sizing as a calculation only. It reports risk budget, notional, margin estimate and quantity; it cannot place an order.
- Return-series correlation to identify potentially duplicated exposures.\n- A validated top-of-book spread calculator that rejects stale, crossed or malformed snapshots.\n- Timestamp-aligned 1H return correlation against active signals and already-approved same-cycle candidates; highly correlated same-direction exposure is blocked.

The quality gate requires complete evidence. Missing spread, news, freshness or other required evidence cannot be interpreted as a positive score. The staging branch now fetches a depth-20 KuCoin order-book snapshot only for candidates whose three timeframe structures align, validates snapshot freshness and spread, and stores quality/context fields in the scan ledger. Signal issuance is gated on the complete quality result. News risk is deliberately not inferred from price data: it is an administrator-reviewed state with expiry (LOW expires after 30 minutes; HIGH/CRITICAL after 60 minutes; UNKNOWN blocks new signal issuance). The Telegram administrator panel exposes this state and audits changes. This is a safe interim control, not an automated news feed. Correlation is computed from aligned 1H return timestamps against active signals and earlier quality-approved candidates; missing active-symbol history is UNKNOWN and fails closed. A trusted calendar/news provider remains a later integration requirement.

## Next integration phases

1. **Market context:** persist regime, independent vote, false-breakout and relative-volume observations with scan metadata.
2. **Quality gate:** connect score evaluation to signal issuance only after all required inputs are available and freshness-checked. Keep WATCH observations separate from issued signals.
3. **Order-book liquidity:** add a bounded KuCoin order-book request for selected candidates; compute spread and depth with rate-limit and subrequest budgets.
4. **News feed:** select a documented, reliable calendar/news provider, add source attribution and stale-feed handling. No API secret is to be committed to Git.

6. **Backtest laboratory:** add chronological train/validation/test splits, walk-forward windows, fee/slippage assumptions, parameter sensitivity and sample-size confidence intervals. Never tune on the final holdout.
7. **Performance dashboard:** report trade count, win rate, expectancy, realized R, profit factor, drawdown and per-regime/per-symbol breakdown. Clearly distinguish realized ledger results from research simulations.
8. **Operational alerts:** add stale data, API degradation, cron delay, repeated failures, migration mismatch and recovery notifications with deduplication and cooldowns.
9. **Telegram controls:** expose read-only research and system health views first; any setting that affects signal issuance must be audited and have safe bounds.
10. **Release:** run historical tests, synthetic tests, staging health and actual Telegram chat acceptance. Promote only after all checks pass.

## Validation requirements

- Unit tests cover normal and invalid inputs, false breakouts, market regime, independent trend vote, relative volume, news windows, position risk and correlation.
- CI runs the new test file alongside the existing Worker lifecycle tests.
- A passing unit test proves code behavior only. It does not prove that the strategy is profitable.
- No signal win-rate claim is permitted until an adequate out-of-sample and forward sample exists.
- No automatic exchange execution, trade API credentials or copy trading are in scope.
