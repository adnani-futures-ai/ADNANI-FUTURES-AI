# Cloudflare staging deployment

## Isolated resources

- Worker: `adnani-kucoin-staging`
- Public health endpoint: `https://adnani-kucoin-staging.tir140412.workers.dev/health`
- D1 database: `adnani-kucoin-staging`
- Schedule: every five minutes
- Exchange: KuCoin Classic Futures USDT-M public market data only
- Trading execution: disabled; no exchange credentials or order endpoints are used

The existing Toobit Workers and legacy KV namespaces are not modified by this staging deployment.

## Telegram activation

The scanner can run without Telegram credentials. To enable the Telegram command center:

1. Open Cloudflare Dashboard → Workers & Pages → `adnani-kucoin-staging` → Settings → Variables and Secrets.
2. Add `TELEGRAM_BOT_TOKEN` as a **Secret**. Use the bot token from BotFather. Never commit it to GitHub or paste it into a chat.
3. Save and deploy the Worker. The scheduled task will automatically register the Telegram webhook using the already provisioned `WEBHOOK_SECRET` and `PUBLIC_BASE_URL`.
4. Send the bot this one-time command: `/claim YOUR_ONE_TIME_SETUP_CODE`. The first successful claim is stored in the isolated D1 database and becomes the administrator. No Telegram user ID needs to be shared in chat.
5. Send `/help` to view the supported commands.

Only the configured numeric Telegram user ID is authorized. The bot token remains a Cloudflare Secret and must never be committed or pasted into a chat.

## Commands

- `/start` and `/help`: help
- `/status`: latest scan status
- `/scan`: request a scan
- `/history`: recent scan history
- `/claim CODE`: one-time first-admin registration

## Cost and safety notes

The Worker was deployed without upgrading the Cloudflare plan or changing billing settings. The documented Workers Free allowance is 100,000 requests/day, 10 ms CPU per invocation, 50 subrequests per invocation and five Cron Triggers per account. D1 Free includes 5 million rows read/day, 100,000 rows written/day and 5 GB total storage. The staging scan is capped at eight contracts and uses bounded concurrency and batched D1 writes to stay comfortably below the request/query allowances under normal responses. CPU use must still be monitored in Cloudflare because the Free CPU allowance is strict.

Cloudflare's connected API identity cannot read the account's billing-plan endpoint, so the exact current account plan is not independently confirmed. This deployment did not subscribe to or enable a paid product. If the account is already on Workers Paid, its existing minimum subscription remains an account-level charge; no plan change was made here.

## Operational validation

A successful GitHub CI run validates unit tests, lint, Python application checks, Docker smoke test and public KuCoin API checks. Cloudflare's Worker architecture has also been checked for the expected D1 binding, Cron schedule and workers.dev endpoint. The first scheduled scan must be confirmed by checking `scan_runs` and `scan_items` in the new D1 database. Telegram delivery remains unverified until the owner adds the bot token and completes the one-time claim.
