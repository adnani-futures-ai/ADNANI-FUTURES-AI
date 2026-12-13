# ADNANI FUTURES AI — Release Gates

This document is the release checklist for the KuCoin-only rebuild. A green CI run is necessary but is not sufficient for production readiness.

## Current verified staging state (2026-12-12)

- Cloudflare Worker: `adnani-kucoin-staging`
- Public endpoint: `https://adnani-kucoin-staging.tir140412.workers.dev`
- D1 binding: `DB` → isolated `adnani-kucoin-staging`
- Cron: every five minutes
- D1 history: scheduled scan runs and per-symbol results are being persisted.
- Latest owner-provided Telegram test: `/start`, `/status`, `/scan`, `/watchlist` and `/history` returned responses; scan/history showed ten symbols and completed runs.
- Telegram settings: `TELEGRAM_BOT_TOKEN` Secret, `WEBHOOK_SECRET` Secret, `PUBLIC_BASE_URL` and numeric `ADMIN_TELEGRAM_IDS` are configured on staging. Secret values are not readable and must never be copied into chat or GitHub.
- Current scan outcome: no candidates passed the WATCH filters. This is a valid no-signal result, not evidence of a malfunction.
- Strategy validation: `NOT_VALIDATED`; latest 32-day XBTUSDTM rolling out-of-sample run after higher-timeframe warmup correction produced 13 baseline trades across three folds (6, 4 and 3 trades), with only 1 profitable fold. The validation window has now been expanded to 80 days and eight chronological folds; the updated run is pending. Fold profit factors were 0.90, 1.28 and 0.00; the first and third folds had negative expectancy. The 100-trade minimum is not met; confidence intervals were withheld.
- Live trading: DISABLED; no exchange trading credentials or order execution.

## Mandatory release gates

### A. Source and CI
- [ ] Review the complete PR diff and branch protection settings.
- [ ] Enable protection on `main` and require the CI checks; GitHub currently reports branch protection disabled and no required status checks.
- [ ] Require all CI jobs to pass on the exact merge commit.
- [ ] Confirm dependency and secret scanning; no credentials in repository history.
- [ ] Confirm no legacy Toobit production resource is modified.

### B. Cloudflare staging
- [x] Dedicated Worker deployed.
- [x] Dedicated D1 binding verified.
- [x] Five-minute Cron verified.
- [x] External health probe verifies public endpoint, D1 connectivity, signal-only mode and a recent completed scan.
- [ ] Inspect error logs and resource usage over a sustained observation window.
- [ ] Verify migration replay and backup/restore drill.
- [ ] Confirm rollback procedure and previous known-good deployment.

### C. Telegram
- [x] `TELEGRAM_BOT_TOKEN` installed as a Cloudflare Secret (presence verified; value remains secret).
- [x] Numeric `ADMIN_TELEGRAM_IDS` configured as a plain-text variable.
- [x] `WEBHOOK_SECRET` and `PUBLIC_BASE_URL` configured.
- [x] Owner-provided end-to-end replies verified for `/start`, `/status`, `/scan`, `/watchlist` and `/history`.
- [ ] Verify `/help` explicitly.
- [ ] Confirm unauthorized users cannot access admin commands.
- [ ] Confirm delivery failure handling and duplicate update protection.
- [ ] Confirm the active Telegram bot identity and ensure the legacy Worker is not serving an unintended second bot.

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

## Latest remediation (2026-12-12)

- Fixed manual scan Telegram messages to use real line breaks and added regression coverage.
- Removed the accidental single-admin uniqueness constraint and applied migration `0002_allow_multiple_admins.sql` to staging.
- Deployed the corrected Worker while preserving D1, bindings, observability settings and the five-minute Cron.
- CI external health and unauthenticated webhook rejection checks passed.
- Owner subsequently confirmed Telegram command responses for `/start`, `/status`, `/scan`, `/watchlist` and `/history`.
- Added migration `0013_membership_approval_idempotency.sql` and guarded Telegram membership approval/rejection callbacks against duplicate decisions. CI now exercises duplicate approval attempts and verifies that only one active subscription is created. The clean-migration and application test jobs passed; staging migration deployment is still pending.
- Latest walk-forward research after the higher-timeframe warmup correction completed successfully as a CI job but correctly returned `NOT_VALIDATED`: only 13 baseline out-of-sample trades across three folds, with just one profitable fold. The research window is now expanded to 80 days and eight chronological folds to sample more market regimes; re-validation is pending. CI success does not override the research verdict.
- Walk-forward history coverage was corrected to include 30 completed 4-hour candles before the earliest out-of-sample fold; regression tests were added and passed. Re-validation on commit `dfedb5b7e9fdf86c48c91548e487fd796afa62b4` completed with all CI jobs green, but the research verdict remains `NOT_VALIDATED` at 13 baseline out-of-sample trades and only one profitable fold.

## Current release decision

**NO-GO for production release.** Staging and core Telegram commands are responding, but sustained operations/restore drills, full review/security checks, authorization-negative tests and statistical strategy validation remain blockers.
