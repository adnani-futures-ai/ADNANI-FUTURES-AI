# Cloudflare staging deployment

## Isolated resources

- Worker: `adnani-kucoin-staging`
- Public health endpoint: `https://adnani-kucoin-staging.tir140412.workers.dev/health`
- D1 database: `adnani-kucoin-staging`
- Schedule: every five minutes (UTC)
- Exchange: KuCoin Classic Futures USDT-M public market data only
- Trading execution: disabled; no exchange credentials, order placement, leverage changes or withdrawals

The existing Toobit Workers and legacy KV namespaces are separate and must not be modified as part of this staging deployment.

## Telegram activation and configuration

The staging Worker has `TELEGRAM_BOT_TOKEN` configured as a Cloudflare Secret, plus the required `WEBHOOK_SECRET`, `PUBLIC_BASE_URL` and numeric `ADMIN_TELEGRAM_IDS` variable. Secret values must never be copied into chat, logs or GitHub.

If rotating the bot token, update the Cloudflare Secret directly in the dashboard. Do not paste it into ChatGPT or commit it to the repository.

The webhook validates Telegram's `X-Telegram-Bot-Api-Secret-Token` header against `WEBHOOK_SECRET`. The old `/claim` setup flow and obsolete `ADMIN_SETUP_CODE` are not used and must not be recreated.

## Commands

- `/start`: help and command list
- `/help`: help and command list (explicit end-to-end retest pending)
- `/status`: latest scan status
- `/scan`: request an on-demand scan
- `/watchlist`: current WATCH candidates
- `/history`: recent scan history

Owner-provided end-to-end test evidence confirms replies for `/start`, `/status`, `/scan`, `/watchlist` and `/history`. The manual scan checked ten symbols and returned no eligible WATCH candidates; history showed completed scans. This is a legitimate no-signal outcome. Do not lower filters merely to force signals.

The implementation restricts admin commands to configured numeric IDs or administrators registered in the isolated D1 table. A negative test using an unauthorized Telegram account is still required before release.

## Cost and safety notes

No Cloudflare plan upgrade, billing change or paid add-on is part of this deployment. The exact account billing plan has not been independently verified through the connected API identity. Check the account's own Billing page before assuming the account is on a Free plan.

The scanner is rate-limited with bounded retries and concurrency. Monitor Worker CPU, subrequests, D1 reads/writes and KuCoin HTTP 429 responses in Cloudflare Observability. Do not increase scan frequency or symbol count without checking current service limits and measured usage.

## Operational validation

CI validates Python tests/lint, Worker Node tests, public KuCoin API checks and Docker build/health smoke test. The staging Worker has a dedicated D1 binding and a five-minute Cron trigger. External CI health checks have passed.

Telegram command responses have been confirmed by the owner for the commands listed above. This validates the tested command path, not every authorization or delivery-failure case.

Successful scheduled collection and Telegram responses do not prove profitability. The current multi-timeframe structure strategy remains `NOT_VALIDATED` because the available rolling out-of-sample test produced zero trades. Do not promote this system to live-trading recommendations until it has adequate historical coverage, sufficient out-of-sample trades and independently reviewed risk metrics.

## Safe deployment checklist

- Confirm the GitHub branch CI is green.
- Confirm the active Worker deployment and D1 binding.
- Confirm recent `scan_runs` rows are `COMPLETED` and inspect `scan_items` for data gaps.
- Verify Telegram webhook identity, owner access and unauthorized-user rejection.
- Complete sustained observation, migration replay, backup/restore and rollback drills.
- Keep the pull request unmerged and staging isolated until all release gates are met.
