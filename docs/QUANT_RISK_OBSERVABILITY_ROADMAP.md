# Quantitative Risk and Observability Upgrade

## Release contract

This work is isolated on `feature/quant-risk-observability`, stacked on the current draft signal-ledger branch. It does not change the active Worker, staging deployment, D1 data, Telegram webhook, credentials, or exchange permissions. It does not submit orders.

## Implemented on this branch

`cloudflare/quant-engine.mjs` provides deterministic, side-effect-free functions for:

- Market-regime classification from candle returns, directional slope and path efficiency: TRENDING, RANGING, TRANSITIONAL, HIGH_VOLATILITY or UNKNOWN.
- A second independent trend vote using linear regression over completed closes.
- False-breakout detection when a candle trades beyond a prior range boundary but closes back inside.
- Relative-volume comparison against the median of prior observations.
- A graded, regime-adaptive signal-quality score with explicit soft reasons, missing-evidence flags and hard blockers. Ranging and transitional markets require higher scores. Once 30 closed outcomes exist for the new strategy version, a rolling performance circuit breaker raises the quality threshold when expectancy/Profit Factor deteriorate and pauses new issuance on severe deterioration; existing signals continue to be monitored.
- News-risk window evaluation over a supplied event feed. Missing feed is UNKNOWN, never silently treated as safe.
- Position-risk sizing as a calculation only. It reports risk budget, notional, margin estimate and quantity; it cannot place an order.
- Return-series correlation using matching candle timestamps.
- Top-of-book spread calculation that rejects stale, crossed or malformed snapshots.

The staging branch now fetches a depth-20 KuCoin order-book snapshot only for candidates whose three timeframe structures align. It validates snapshot freshness and spread, stores market-context and quality fields in the scan ledger, and gates new signal issuance on complete evidence. Existing PENDING and STARTED signals continue through their existing lifecycle checks.

Correlation is computed from aligned 1H returns against active signals and earlier quality-approved same-cycle candidates. Highly correlated same-direction exposure is blocked. Missing active-symbol history is UNKNOWN and fails closed.

News risk is not inferred from price data. An optional FinanceCalendar economic-calendar adapter is implemented: it requests high-impact US macro events, validates the complete response and UTC timestamps, caches events in D1, and re-evaluates the 30-minute pre/post-event window on every scan. Cache refresh is every 8 hours (three requests/day) to reduce provider load; this cadence does not grant permission to use a restricted tier for a subscriber-facing service. The provider covers scheduled macro/central-bank releases, not unplanned crypto-specific incidents. Its API key is read only from the Cloudflare Secret `FINANCE_CALENDAR_API_KEY`; no key has been created or configured in this repository. Until that secret is configured, the system falls back to the audited administrator-reviewed state: LOW expires after 30 minutes, HIGH/CRITICAL after 60 minutes, and UNKNOWN blocks new signal issuance. The provider's event source fields are retained for attribution.

### Configure the optional economic calendar secret

1. Review the provider's [API reference](https://www.financecalendar.com/api/reference/) and [service terms](https://www.financecalendar.com/api/terms/).
2. Because ADNANI serves external subscribers and paid plans, use only a provider plan whose current licence explicitly permits customer-facing applications/services. The provider documents Free Developer as personal/internal/private-development use; do **not** use that tier for the live subscriber bot.
3. In Cloudflare, open Workers & Pages → `adnani-kucoin-staging` → Settings → Variables and Secrets.
4. Add a **Secret** named `FINANCE_CALENDAR_API_KEY` and paste the licensed key directly into Cloudflare. Do not send it in Telegram/ChatGPT and do not commit it to Git.
5. The Worker reads the secret at runtime. If it is absent, invalid, stale or not licensed for the intended use, leave the integration disabled and use the audited manual override; missing evidence remains UNKNOWN and never silently becomes LOW.
6. The eight-hour cache is deliberately conservative and makes at most three scheduled refreshes per day. Confirm the selected plan's quota, licence and attribution requirements before enabling. The API requires visible FinanceCalendar attribution and preserves publisher/source licensing information.


The backtest walk-forward report now includes deterministic circular moving-block bootstrap confidence intervals for expectancy and win rate when at least 30 trades are available; smaller samples deliberately return no interval. The signal dashboard includes win rate (excluding neutral outcomes), expectancy, realized R, Profit Factor, maximum drawdown in R, average recorded quality score, regime breakdown and the latest batch's top quality-rejection reasons. Separate read-only reports group closed outcomes by symbol and strategy; rate/Profit Factor are labelled insufficient below 30 closed outcomes. It clearly states that R results exclude fees, funding and slippage.

The WATCH notification helper now counts successful deliveries separately from attempts, fixing the previous overcount when Telegram delivery failed. A persisted operational-alert ledger now deduplicates scheduled-scan failures, cron delays, stale-scan warnings and strategy-performance degradation with a 15-minute repeat-notification cooldown and recovery notices. The health endpoint reports scan age, freshness and active operational-alert count.

## Remaining integration phases

1. **Automated news calendar:** configure and verify the FinanceCalendar API key in Cloudflare Secret `FINANCE_CALENDAR_API_KEY`, confirm the account's Free Developer allowance and terms, and verify live event freshness/attribution. For unplanned crypto-specific incidents, retain the manual admin blackout until a suitable licensed feed is selected.
2. **Backtest laboratory:** expand the current 500-candle research sample to a longer historical window with chronological train/validation/test splits, walk-forward windows, fee/slippage/funding assumptions and parameter sensitivity. Bootstrap intervals are implemented, but the current sample is still short and has not validated profitability. Never tune on the final holdout.
3. **Per-symbol/per-strategy performance:** add stable strategy identifiers and breakdowns with adequate sample counts and uncertainty ranges.
4. **Operational alerting:** add deduplicated alerts for missed cron cycles, stale market data, API degradation, repeated failures, migration mismatch and recovery.
5. **Telegram research views:** expose read-only regime, quality rejection reasons, liquidity and correlation explanations without giving members access to admin controls.
6. **Release:** apply the new migrations only to staging after CI passes; then use the administrator-only `🔔 تست اعلان` button to verify a real chat-level send, verify member `/start` and subscription callbacks, inspect scan behavior and database writes before any promotion.

## Validation requirements

- Unit tests cover normal and invalid inputs, false breakouts, market regime, independent trend vote, relative volume, news windows, position risk, spread freshness and correlation timestamp alignment.
- CI runs the new test file alongside existing Worker lifecycle tests and replays all migrations against a clean SQLite database.
- A passing unit test proves code behavior only. It does not prove that the strategy is profitable.
- No signal win-rate claim is permitted until an adequate out-of-sample and forward sample exists.
- No automatic exchange execution, trade API credentials or copy trading are in scope. Migrations 0009-0011 are branch-only until a separately verified staging rollout.

## Official ten-stage delivery plan: evidence before expansion

This plan implements the owner's decision that ADNANI must explain and prove every signal and simulated trade before expanding signal volume or adding presentation-only features. Existing behavior is audited before any overlapping component is introduced.

1. **Baseline inventory and non-regression:** map current Worker routes, Telegram commands/callbacks, D1 schema and migrations, scheduled jobs, signal lifecycle, dashboard views, secrets/bindings, tests and deployment versions. Record current behavior as the comparison baseline.
2. **Market-data provenance and quality:** persist source, symbol, interval, candle open/close timestamps, fetch time, completion status and validation outcome. Detect stale data, gaps, duplicates, malformed OHLCV, rate limits and partial responses. Never synthesize missing market candles for research.
3. **Signal decision ledger:** for each candidate, store the exact input snapshot or immutable evidence reference, strategy/version identifier, timeframe alignment, market regime, quality components, hard blockers, rejection reasons and decision timestamp.
4. **Signal publication audit:** persist why a candidate was accepted, which gates passed, the frozen entry/stop/target, risk assumptions and message-delivery result. Repeated scans must not silently rewrite a published signal's original levels.
5. **Paper-trade lifecycle:** define deterministic entry-trigger, expiry, stop, target and same-candle conflict rules. Record every state transition with timestamp, observed market evidence and exit reason; preserve the original signal snapshot.
6. **Execution realism:** calculate net results with contract multiplier, lot size, taker/maker fee assumptions, spread, slippage and funding. Label any unavailable historical execution input and avoid presenting gross R as net profitability.
7. **Independent research validation:** use chronological out-of-sample folds, warmup-only history, no look-ahead, no parameter fitting on test folds, adequate sample size, confidence intervals and parameter sensitivity. Insufficient or discontinuous history produces an explicit NOT_VALIDATED report, not a fabricated backtest.
8. **Performance and uncertainty:** report trade count, win rate, expectancy, Profit Factor, net return, drawdown, exposure, fees/funding, per-symbol and per-regime results, confidence intervals where sample size permits, and the exact reporting window. Keep small-sample metrics visibly provisional.
9. **Operational and security verification:** test Telegram authorization, idempotency, duplicate updates, notification delivery, Worker/D1 consistency, migration replay, backup/restore, rate limits, alert recovery, rollback and resource limits. Keep exchange order placement and trading credentials out of scope.
10. **Staged release and ongoing forward test:** deploy only after review to isolated staging, run a monitored signal-only forward test, compare expected versus observed lifecycle behavior, publish a reproducible evidence report, and require explicit release approval before any production promotion.

### Acceptance contract

- Every published signal must have an auditable decision record and immutable entry/stop/target snapshot.
- Every paper trade must have a complete event trail and a machine-readable exit reason.
- Every performance report must identify its data window, trade count, fee/funding/slippage assumptions and validation status.
- NOT_VALIDATED remains the only permitted strategy verdict until all predefined research gates pass. A green CI run, a passing API health check or a large number of WATCH candidates is not evidence of profitability.
- No stage may remove or weaken an existing safety gate merely to increase signal count. Changes must be additive, covered by regression tests and reviewed against the baseline.
- No production Worker, active D1 database, Telegram webhook, secret, exchange permission or real order path is changed as part of this research branch.
