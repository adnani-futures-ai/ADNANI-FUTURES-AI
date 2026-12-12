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
- Telegram: NOT ACTIVATED; obsolete `ADMIN_SETUP_CODE` removed; only `WEBHOOK_SECRET` retained; bot token/admin allow-list and end-to-end owner test are pending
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
- [x] Verify health endpoint from an external GitHub Actions runner; the deployed Worker, D1 connection, signal-only mode and recent completed scan passed.
- [ ] Inspect error logs and resource usage over a sustained observation window.
- [ ] Verify migration replay and backup/restore drill.
- [ ] Confirm rollback procedure and previous known-good deployment.

### C. Telegram
- [x] Remove obsolete `ADMIN_SETUP_CODE` secret; retain only the webhook secret required by the current implementation.
- [ ] Owner adds TELEGRAM_BOT_TOKEN as a Cloudflare Secret.
- [ ] Owner adds numeric ADMIN_TELEGRAM_IDS as a plain-text variable.
- [x] WEBHOOK_SECRET is installed in the staging Worker.
- [x] PUBLIC_BASE_URL is configured in the staging Worker.
- [ ] Register the Telegram webhook after the owner adds the bot token.
- [x] External CI test confirms an unauthenticated POST to /telegram is rejected with HTTP 401.
- [x] Remove the single-admin database constraint; migration `0002_allow_multiple_admins.sql` applied to staging and verified.
- [x] Fix manual `/scan` response line breaks and add a regression test.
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

## Latest remediation (2026-12-12)

- Fixed manual scan Telegram messages to use real line breaks rather than literal `\\n` text.
- Added regression coverage for message formatting.
- Removed the accidental single-admin uniqueness constraint from fresh installs and added migration `0002_allow_multiple_admins.sql` for existing databases.
- Applied the D1 migration to staging; verified the obsolete index is absent and existing admin count is zero.
- Deployed the corrected Worker while preserving existing D1, text and secret bindings, observability settings and the five-minute Cron.
- CI run `48989960688` and PR run `48989963281` passed all five jobs on commit `453aecf17a06597fd0f655e2fdc47dcc5c976a80`.

## Automated checks added

- GitHub Actions job `External Cloudflare staging health` checks the public `/health` endpoint, exact KuCoin-only/signal-only identity, D1 connectivity and a completed scan no older than 20 minutes.
- The same job sends an unauthenticated POST to `/telegram` and requires HTTP 401.
- Both checks passed on commit `0716a65727d62028e52c7b32449bb004eb72c732` in CI run `48987271644` (all five jobs successful).

## Current release decision

**NO-GO for production release.** External staging health and unauthenticated webhook rejection are now verified. Telegram owner activation, sustained operations/restore drills, full review/security checks and statistical strategy validation remain blockers.