# Cloudflare staging deployment

## Isolated resources

- Worker: `adnani-kucoin-staging`
- Public health endpoint: `https://adnani-kucoin-staging.tir140412.workers.dev/health`
- D1 database: `adnani-kucoin-staging`
- Schedule: every five minutes (UTC)
- Exchange: KuCoin Classic Futures USDT-M public market data only
- Trading execution: disabled; no exchange credentials, order placement, leverage changes or withdrawals

The existing Toobit Workers and legacy KV namespaces are separate and must not be modified as part of this staging deployment.

## Telegram activation

The market scanner and D1 history work without Telegram credentials. Telegram is optional and is not yet considered active until both required settings are installed and an end-to-end message test succeeds.

1. Open Cloudflare Dashboard → Workers & Pages → `adnani-kucoin-staging` → Settings → Variables and Secrets.
2. Add `TELEGRAM_BOT_TOKEN` as a **Secret**. Obtain it from BotFather. Never commit it to GitHub or paste it into a chat.
3. Add `ADMIN_TELEGRAM_IDS` as a **plain-text variable** containing the numeric Telegram user ID of the owner. For multiple administrators, separate numeric IDs with commas. Do not put a bot token or other secret in this variable.
4. Save the Worker settings. The Cron handler will call Telegram `getWebhookInfo` and register the `/telegram` webhook when the token, `WEBHOOK_SECRET` and `PUBLIC_BASE_URL` are all present.
5. Open the bot in Telegram and send `/start`. The sender's numeric ID must match `ADMIN_TELEGRAM_IDS`. The private chat ID is then saved in the dedicated D1 `bot_admins` table.
6. Send `/help`, then test `/status` and `/scan`. Verify that the bot replies before treating Telegram as operational.

The webhook checks Telegram's `X-Telegram-Bot-Api-Secret-Token` header against the Cloudflare Secret `WEBHOOK_SECRET`. Do not expose this secret. The bot does not support the old `/claim` setup flow. The legacy `ADMIN_SETUP_CODE` secret is not used by the current Worker code and must not be treated as an activation credential.

## Commands

- `/start` and `/help`: help and command list
- `/status`: latest scan status
- `/scan`: request an on-demand scan
- `/watchlist`: current WATCH candidates
- `/history`: recent scan history

All commands are restricted to numeric IDs configured in `ADMIN_TELEGRAM_IDS` or already registered in the isolated D1 administrator table. Alerts are informational WATCH updates only. No order execution is implemented.

## Cost and safety notes

No Cloudflare plan upgrade, billing change or paid add-on is part of this deployment. The exact account billing plan has not been independently verified through the connected API identity. Check the account's own Billing page before assuming the account is on a Free plan.

The scanner is rate-limited with bounded retries and concurrency. Monitor Worker CPU, subrequests, D1 reads/writes and KuCoin HTTP 429 responses in Cloudflare Observability. Do not increase scan frequency or symbol count without checking current service limits and measured usage.

## Operational validation

A successful GitHub Actions run validates Python tests/lint, Worker Node tests, public KuCoin API checks and Docker build/health smoke test. The Cloudflare staging Worker has a dedicated D1 binding and a five-minute Cron trigger. D1 has recorded completed scheduled scans for ten contracts.

This proves scheduled data collection and persistence, not profitability. The current multi-timeframe structure strategy remains `NOT_VALIDATED` because the available rolling out-of-sample test produced zero trades. Do not promote this system to live-trading recommendations until it has adequate historical coverage, sufficient out-of-sample trades and independently reviewed risk metrics.

## Safe deployment checklist

- Confirm the GitHub branch CI is green.
- Confirm the active Worker deployment and D1 binding.
- Confirm recent `scan_runs` rows are `COMPLETED` and inspect `scan_items` for data gaps.
- Add Telegram credentials only through Cloudflare's secure settings, then verify webhook and bot replies.
- Keep the pull request unmerged and staging isolated until all release gates are met.
