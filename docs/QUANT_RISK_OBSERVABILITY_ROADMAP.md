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
