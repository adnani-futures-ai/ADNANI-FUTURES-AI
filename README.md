# ADNANI FUTURES AI

Clean-room, signal-only cryptocurrency futures research platform.

## Exchange scope
- **KuCoin Classic Futures, USDT-margined perpetual contracts only.**
- Public market data only through `https://api-futures.kucoin.com`.
- Contract discovery: `GET /api/v1/contracts/active`.
- Candles: `GET /api/v1/kline/query`, with `symbol`, `granularity`, `from` and `to`.
- Mark price: `GET /api/v1/mark-price/{symbol}/current`.
- Current funding: `GET /api/v1/funding-rate/{symbol}/current`.
- Partial order book: `GET /api/v1/level2/depth20` (REST snapshot).
- Recent public trades: `GET /api/v1/trade/history` (latest 100).
- KuCoin contract symbols use forms such as `XBTUSDTM` and `ETHUSDTM`. Do not use spot-market symbols or symbols from other exchanges.

## Telegram control plane
- Webhook endpoint: `POST /api/v1/telegram/webhook`.
- Verify Telegram's `X-Telegram-Bot-Api-Secret-Token` header using `TELEGRAM_WEBHOOK_SECRET`.
- Only numeric IDs in `ADMIN_TELEGRAM_IDS` are authorized.
- Initial commands: `/start`, `/help`, `/status`, `/scan`, `/signals`, `/settings`.
- The initial menu is read-only. Scan execution and runtime setting changes are intentionally disabled until their services and audit controls are implemented.
- Configure `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET` and comma-separated `ADMIN_TELEGRAM_IDS` as deployment secrets. Never commit real values.

## Market-data interpretation
- Order-book imbalance is calculated from the returned snapshot's visible contract sizes only.
- Recent-trade delta is calculated from the returned sample of up to 100 public trades only.
- Neither a REST snapshot nor this limited trade sample is a live order-flow feed or cumulative CVD.
- The official REST examples show inverse-contract symbols; USDT-M symbol compatibility for the order-book endpoint must be confirmed with a live public API request before this data is relied on.

## Strategy and safety scope
- Multi-timeframe research: 4H, 1H and 15M.
- Price action, market structure, liquidity and Fibonacci are intended analysis inputs.
- Maximum planned risk per trade: 1% of equity. This is a risk policy target, not a guarantee.
- Initial signal presentation exposes TP1 only.
- Signal-only: no order placement, account access, leverage changes, transfers or withdrawals.
- No confidence percentage until statistically calibrated and independently validated.
- Missing, stale, malformed or insufficient market data must fail closed.

## Local development
Python 3.12+:
```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
uvicorn adnani.main:app --reload
```

API docs: http://127.0.0.1:8000/docs

## Validation gates
The current signal evaluator remains a prototype, not a validated strategy. Before deployment, complete live public KuCoin integration tests, historical-data integrity checks, walk-forward backtests with fees/funding/slippage, out-of-sample validation, Telegram administrator authorization, persistence, monitoring, security review and rollback procedures.

Never commit `.env`, bot tokens or credentials.
