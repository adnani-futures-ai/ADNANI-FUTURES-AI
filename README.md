# ADNANI FUTURES AI

Signal-only cryptocurrency futures research platform. This branch is restricted to KuCoin Classic Futures USDT-M.

## Exchange and market data
- Public KuCoin Futures API only: `https://api-futures.kucoin.com`.
- Active contracts, candles, mark/index price, current funding, partial order-book snapshots and latest public trades.
- Symbols use KuCoin contract notation such as `XBTUSDTM` and `ETHUSDTM`.
- The legacy Toobit adapter has been removed from this branch.
- Order-book imbalance is based on a single REST snapshot; recent-trade delta covers at most 100 trades. Neither is cumulative CVD or a real-time order-flow stream.
- USDT-M compatibility of the order-book endpoint still requires live verification.

## Telegram control plane
- Webhook: `POST /api/v1/telegram/webhook`.
- Telegram secret header is checked against `TELEGRAM_WEBHOOK_SECRET`.
- Administrators are configured by comma-separated numeric IDs in `ADMIN_TELEGRAM_IDS`.
- Commands: `/start`, `/help`, `/status`, `/signals`, `/scan`, `/users`, `/adduser ID`, `/removeuser ID`, `/subscribe ID`, `/unsubscribe ID`, `/settings`.
- Unknown Telegram users are recorded as inactive. Administrators explicitly activate users and subscriptions.
- User access and admin actions are persisted in SQLite. Admin changes are written to an audit table.
- The scan and signal commands do not fabricate or publish signals while the strategy remains unvalidated.

## Safety and strategy
- Research timeframes: 4H, 1H and 15M.
- Maximum configured planned risk: 1% per trade.
- Signal-only: no order placement, account access, leverage changes, transfers or withdrawals.
- No confidence percentage until statistical calibration and independent validation.
- The current signal evaluator is a prototype, not a validated trading strategy.

## Local setup
Python 3.12+:
```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
uvicorn adnani.main:app --host 0.0.0.0 --port 8000
```

Configure `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, `ADMIN_TELEGRAM_IDS` and `DATABASE_URL` in deployment secrets or a private local `.env`. Never commit credentials.

## Release gates
Do not deploy until CI executes successfully, live KuCoin endpoints are verified, the order-book endpoint is confirmed for USDT-M symbols, strategy backtests include fees/funding/slippage, walk-forward and out-of-sample tests pass, and monitoring/security/backup/rollback procedures are ready.
