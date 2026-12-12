# ADNANI FUTURES AI

Signal-only cryptocurrency futures research platform. This branch is restricted to KuCoin Classic Futures USDT-M.

## Exchange and market data
- Public KuCoin Futures API only: `https://api-futures.kucoin.com`.
- Active contracts, candles, mark/index price, current funding, partial order-book snapshots and recent public trades.
- Symbols use KuCoin contract notation such as `XBTUSDTM` and `ETHUSDTM`.
- Legacy Toobit adapter has been removed from this branch.
- Order-book imbalance is based on a single REST snapshot; recent-trade delta covers at most 100 trades. Neither is cumulative CVD or a real-time order-flow stream.
- USDT-M compatibility of the order-book endpoint still requires live verification.

## Multi-timeframe scanner
- Ranks active USDT-M contracts by reported 24-hour turnover.
- Scans a bounded number of contracts (default 15, configurable up to 50).
- Requires 4H, 1H and 15M candle histories for a complete watchlist result.
- Produces only WATCH_LONG / WATCH_SHORT / NO_CONFLUENCE watchlist classifications.
- Does not produce entry, stop-loss, take-profit or win-probability values.

## Prototype backtest
- API: `GET /api/v1/backtest/run?symbol=XBTUSDTM&interval=1h&limit=500`.
- Uses KuCoin contract taker-fee metadata and configurable assumed slippage.
- Reports trade count, win rate, profit factor, expectancy in R, net return and maximum drawdown.
- If stop and target are both touched within one candle, the simulation assumes the stop was hit first.
- Historical funding cashflows are not yet included. The engine is a baseline research harness, not proof of strategy profitability.
- Fewer than 100 trades is marked INSUFFICIENT_SAMPLE. Walk-forward and out-of-sample validation remain outstanding.

## Telegram control plane
- Webhook: `POST /api/v1/telegram/webhook`.
- Telegram secret header is checked against `TELEGRAM_WEBHOOK_SECRET`.
- Administrators are configured by comma-separated numeric IDs in `ADMIN_TELEGRAM_IDS`.
- Commands: `/start`, `/help`, `/status`, `/signals`, `/scan`, `/users`, `/adduser ID`, `/removeuser ID`, `/subscribe ID DAYS`, `/unsubscribe ID`, `/settings`.
- New users are recorded as inactive. Administrators explicitly activate accounts and subscriptions.
- Subscriptions default to 30 days and can be set from 1 to 3650 days; expired subscriptions are denied automatically.
- SQLite stores user records and admin audit events. Admin-only commands and callbacks are checked server-side.

## Docker deployment
1. Copy `.env.example` to `.env` and fill the Telegram token, webhook secret and numeric admin ID.
2. Set `PUBLIC_BASE_URL` to the public HTTPS hostname that will route to this service.
3. Run `docker compose up -d --build`, then check `docker compose ps` and `docker compose logs -f adnani`.
4. Put a TLS reverse proxy or Cloudflare Tunnel in front of the service. Compose binds port 8000 to localhost only.
5. After HTTPS is reachable, run `docker compose exec adnani python scripts/register_webhook.py`.
6. The named Docker volume `adnani_data` stores SQLite data across container replacements. Back it up before upgrades.

Do not expose port 8000 directly to the public internet. Use HTTPS and preserve the Telegram webhook secret header.

## Local setup
Python 3.12+:
```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
uvicorn adnani.main:app --host 0.0.0.0 --port 8000
```

Configure `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, `ADMIN_TELEGRAM_IDS`, `PUBLIC_BASE_URL`, `DATABASE_URL` and optional `SCAN_MAX_SYMBOLS` in deployment secrets or a private local `.env`. Never commit credentials.

## Safety and release gates
- Research timeframes: 4H, 1H and 15M; planned risk is capped at 1%.
- Signal-only: no order placement, account access, leverage changes, transfers or withdrawals.
- No confidence percentage until statistical calibration and independent validation.
- Do not deploy until CI passes, live KuCoin endpoints and USDT-M order-book support are verified, historical funding is included in backtests, walk-forward and out-of-sample tests pass, and monitoring/security/backup/rollback procedures are ready.
