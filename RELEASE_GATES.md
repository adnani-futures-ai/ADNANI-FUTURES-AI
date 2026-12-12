# ADNANI FUTURES AI — Release Gates

This document is the release checklist for the KuCoin-only rebuild. A green CI run is necessary but is not sufficient for production readiness.

## Current verified staging state (2026-12-12)

- Cloudflare Worker: `adnani-kucoin-staging`
- Worker deployment: active, 100% traffic on the deployed version
- Public endpoint: `https://adnani-kucoin-staging.tir140412.workers.dev`
- D1 binding: `DB` → isolated `adnani-kucoin-staging`
- Cron: every five minutes
- D1 history: scheduled scan runs and per-symbol results are being persisted
- Latest observed sample: ten contracts scanned; no DATA_UNAVAILABLE rows
- Telegram: NOT ACTIVATED; credentials and end-to-end owner test are pending
- Strategy validation: NOT_VALIDATED; current rolling out-of-sample sample produced zero baseline trades
- Live trading: DISABLED; no exchange trading credentials or order execution

## Mandatory release gates

### A. Source and CI
- [ ] Review the complete PR diff and branch protection settings.
- [ ] Require all CI jobs to pass on the exact merge commit.
- [ ] Confirm dependency and secret scanning; no credentials in repository history.
- [ ] Confirm no legacy Toobit production resource is modified.

### B. Cloudflare staging
- [x] Dedicated Worker deployed.
- [x] Dedicated D1 binding verified.
- [x] Five-minute Cron verified.
- [ ] Verify health endpoint from an external client.
- [ ] Inspect error logs and resource usage over a sustained observation window.
- [ ] Verify migration replay and backup/restore drill.
- [ ] Confirm rollback procedure and previous known-good deployment.

### C. Telegram
- [ ] Owner adds TELEGRAM_BOT_TOKEN as a Cloudflare Secret.
- [ ] Owner adds numeric ADMIN_TELEGRAM_IDS as a plain-text variable.
- [ ] Owner adds WEBHOOK_SECRET as a Cloudflare Secret and PUBLIC_BASE_URL as a variable.
- [ ] Confirm webhook registration and secret-header rejection.
- [ ] Confirm /start, /help, /status, /scan, /watchlist and /history end-to-end.
- [ ] Confirm unauthorized users cannot access admin commands.
- [ ] Confirm delivery failure handling and duplicate update protection.

Never request or store bot tokens in chat or GitHub.

### D. Market data and strategy research
- [ ] Validate candle continuity, timestamps, contract status, symbol mapping and funding history.
- [ ] Test stale data, rate limits, partial endpoint failures and retry limits.
- [ ] Obtain substantially broader multi-regime historical coverage.
- [ ] Produce enough out-of-sample trades for meaningful statistics (minimum 100 baseline OOS trades under current research rule).
- [ ] Review profit factor, expectancy, drawdown, fees, slippage and funding assumptions.
- [ ] Run parameter sensitivity and independent replication without tuning on test folds.
- [ ] Keep strategy verdict NOT_VALIDATED until all research gates pass.

Do not weaken signal filters to force trades or present an unvalidated strategy as profitable.

### E. Final release
- [ ] All mandatory gates above are satisfied.
- [ ] User receives deployment URL, Telegram command guide, backup/restore guide and operational runbook.
- [ ] Merge and production promotion occur only after gates pass.
- [ ] Trading execution remains disabled unless separately designed, audited and explicitly authorized.

## Current release decision

**NO-GO for production release.** Staging data collection is active, but Telegram owner activation and strategy validation remain blockers.