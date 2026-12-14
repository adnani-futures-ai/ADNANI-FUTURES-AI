# ADNANI FUTURES AI

Signal-only cryptocurrency futures research platform. This branch is restricted to KuCoin Classic Futures USDT-M.

## Exchange and market data
- Public KuCoin Futures API only: `https://api-futures.kucoin.com`.
- Active contracts, candles, mark/index price, current funding, historical funding, partial order-book snapshots and recent public trades.
- Symbols use KuCoin contract notation such as `XBTUSDTM` and `ETHUSDTM`.
- KuCoin Kline request bounds use milliseconds. The adapter normalizes returned candle timestamps whether KuCoin responds in seconds or milliseconds, pages the recent history window and excludes incomplete candles.
- Legacy Toobit adapter has been removed from this branch.
- Order-book imbalance is based on a single REST snapshot; recent-trade delta covers at most 100 trades. Neither is cumulative CVD or a real-time order-flow stream.
- Live public connectivity was verified on 2026-12-12 by GitHub Actions run #339, including the XBTUSDTM USDT-M order-book depth20 response.

## Cloudflare broad-market KuCoin scanner
- The Cloudflare Worker discovers active KuCoin Classic Futures contracts dynamically from the public contracts endpoint; it does not rely on a hard-coded symbol list.
- The selected universe defaults to the top 100 active USDT-settled USDT-M contracts by reported 24-hour turnover. The configurable ceiling is 300, but the hard minimum is 100.
- A contract is eligible only when its symbol and USDT quote/settlement fields are valid, its status is Open, and its reported 24-hour turnover is finite and positive. If fewer than 100 eligible contracts are returned, the scan fails closed and reports the problem instead of filling the list with illiquid or invalid contracts.
- To respect Cloudflare subrequest limits and KuCoin rate limits, the Worker rotates through 8–12 symbols per one-minute cycle, prioritizes up to four active signal contracts, and limits market-data concurrency to four. The complete 100-symbol universe is revisited in approximately 9–13 minutes, depending on active signals.
- Each selected symbol is evaluated with completed 4H, 1H and 15M candles. The cycle ledger records eligible count, selected-universe count, batch size, offset and unavailable symbols.
- A historical staging observation recorded 725 eligible contracts; this is a dated observation, not a guarantee of today's market size.
- The Cloudflare Worker and the separate Python/Termux scanner are distinct execution paths. The Python scanner's local limit remains documented separately below and must not be mistaken for the Cloudflare 100-contract rotating universe.

## Multi-timeframe scanner
- Ranks active USDT-M contracts by reported 24-hour turnover.
- Scans a bounded number of contracts (default 15, configurable up to 50).
- Requires 4H, 1H and 15M candle histories for a complete watchlist result.
- Uses confirmed 2-left/2-right price pivots, HH/HL and LH/LL structure, break-of-structure and liquidity-sweep flags.
- Adds Smart Money diagnostics on 4H/1H/15M: Supertrend ATR(10) × 3, composite MA Cloud(10/40), RSI(14), EMA ribbon(12/26), WaveTrend HLC3(25/50) with SMA(4) signal, and volume against the median of the previous 10 completed candles (1.5× threshold).
- Smart Money votes are diagnostics and a ranking tie-breaker only. Missing indicator data fails soft; it never disables the existing structure scan or silently blocks a candidate.
- Adds confirmed 2-left/2-right CHoCH flags and confirmed-pivot WaveTrend WT1 divergence diagnostics. A Supertrend-based trailing-stop reference is displayed as diagnostic-only and is not connected to paper exits or live order execution.
- The scanner fetches 150 completed candles per timeframe so WaveTrend(25/50) can complete its full warm-up. WT1/WT2 remain unavailable until their valid seed windows exist; missing warm-up data is never replaced with artificial zero values.
- Produces WATCH_LONG / WATCH_SHORT / NO_CONFLUENCE watchlist classifications. When all three price-structure timeframes align and a confirmed 15M structure trigger exists, it may attach a CANDIDATE_NOT_LIVE research setup.
- A scheduled worker runs every 5 minutes by default (60–3600 seconds configurable), persists each scan and alerts admins only when WATCH_LONG/WATCH_SHORT membership changes. Incomplete scans do not trigger watchlist-change alerts.
- No order is placed and no win-probability value is inferred from indicator votes.

## Structure-based signal candidates
- The single-timeframe candidate endpoint uses confirmed swing structure and a break-of-structure or liquidity-sweep trigger.
- Candidate levels are derived from the latest confirmed swing. The original 1.8R primary target is preserved and additional TP1/TP2/TP3 reference levels are shown at 1R/2R/3R. Every result remains CANDIDATE_NOT_LIVE until independent validation gates are complete.
- The current SQLite paper lifecycle continues to evaluate its immutable primary 1.8R `take_profit` and stop-loss only. TP1/TP2/TP3 and the Supertrend trailing-stop reference are display/research diagnostics; they do not trigger partial exits, move stops, or change historical outcomes.
- Administrators can run the full multi-timeframe backtest from Telegram with `/backtest XBTUSDTM` and review stored results with `/backtests`.
- `/verify XBTUSDTM` probes KuCoin public contracts, completed 15M candles, mark price, funding, partial order book and recent trades. Unsupported or stale endpoints are reported explicitly.
- The primary backtest simulates 15M structure triggers filtered by confirmed 1H and 4H trend alignment. Single-timeframe structure and EMA 8/34 are comparison baselines.

## Prototype backtest
- API: `GET /api/v1/backtest/run?symbol=XBTUSDTM&limit=500`.
- Uses each KuCoin contract's taker fee, multiplier, lot size, leverage ceiling, risk limit and market-order quantity cap.
- Uses historical public funding rates. Funding cashflows are estimated from the last fully completed candle close before settlement, not exact historical mark prices.
- Uses configurable slippage and caps planned risk at the configured maximum (1% default).
- Position size is bounded by both risk budget and a maximum 20x leverage cap.
- The 1% setting caps planned stop risk, not guaranteed maximum loss. Gaps, liquidity, execution delays and funding-price approximation can increase realized losses.
- Reports win rate, profit factor, expectancy in R, net return and maximum drawdown.
- If stop and target are both touched within one candle, the simulation assumes the stop was hit first.
- Funding events inside the exit candle are excluded because candle data cannot establish intrabar event ordering.
- Requires at least 300 completed 15M candles and 500 completed 1H/4H candles. Reports a fixed-parameter chronological 70/30 in-sample/out-of-sample holdout for all three strategies. The later segment receives 60 prior 15M candles only for warmup; trades begin after the split.
- Fewer than 100 trades is marked INSUFFICIENT_SAMPLE. The separate rolling walk-forward script runs three recent out-of-sample folds and 12 pivot/reward-risk parameter combinations. On run #339 the data pull succeeded but the baseline produced 0 out-of-sample trades, so the research verdict was NOT_VALIDATED. The available 500 15M / 200 1H / 100 4H candle window is too short for multi-regime or independent validation.

## KuCoin live connectivity check
After installing the project, run:
```bash
python scripts/verify_kucoin_public.py
```
This read-only script checks active contracts, 15M/1H/4H candles, mark price, current and historical funding, order-book depth20 and recent public trades. It needs no exchange credentials. A failure is a release blocker, especially for USDT-M order-book compatibility.

## Telegram control plane
- Webhook mode: `POST /api/v1/telegram/webhook`, protected by `TELEGRAM_WEBHOOK_SECRET`.
- Polling mode: long polling with `getUpdates`; no public HTTPS hostname is required.
- Choose exactly one mode. Telegram does not permit webhook and polling to run simultaneously.
- Numeric admin allowlist is configured in `ADMIN_TELEGRAM_IDS`.
- Commands: `/start`, `/help`, `/status`, `/signals`, `/scan`, `/users`, `/adduser ID`, `/removeuser ID`, `/subscribe ID DAYS`, `/unsubscribe ID`, `/mysub`, `/history`, `/performance`, `/backtest SYMBOL`, `/backtests`, `/verify SYMBOL`, `/setscaninterval SECONDS`, `/setscanlimit COUNT`, `/settings`.
- Unknown users are recorded inactive. Administrators explicitly activate accounts and subscriptions.
- Subscriptions default to 30 days and can be set from 1 to 3650 days; expired subscriptions are denied automatically.
- SQLite stores user records, admin audit events, complete scan-run payloads, notification state, runtime scan settings, backtest summaries and a deduplicated research-candidate ledger. Candidate direction, entry, stop, target, timeframe and trigger are immutable after insertion; candidate events are append-only. `/signals` reads the ledger (latest 10), not a mutable latest-scan snapshot. Each candidate starts as `CANDIDATE_NOT_LIVE`. The SQLite API can record a paper entry touch from a mark-price observation and evaluate subsequent completed 15m OHLC candles: a single target or stop touch is recorded, while a candle touching both is conservatively marked `PAPER_AMBIGUOUS`. When the existing `scanner-worker` Compose profile is running, it invokes the read-only paper monitor once after each scan cycle. Entry checks use the KuCoin mark price; outcome checks use completed candles after the recorded entry observation. The monitor is not active when that worker profile is stopped. Telegram update IDs are deduplicated; failed updates can be retried.
- Administrators can change scan interval (60–3600 seconds) and scan universe size (1–50 symbols) through Telegram. Changes are persistent and the scanner worker reads them on its next cycle.

## Android / Termux setup
This mode uses Telegram long polling, so it does not need a domain or public HTTPS URL. The phone must remain powered and Termux must stay alive; Android battery management can still stop background processes.

1. In Termux:
   ```bash
   pkg update -y
   pkg install -y python git tmux rust clang make pkg-config
   ```
2. Clone the private repository using your own approved GitHub authentication method, or open the already-cloned project folder.
3. From the project folder:
   ```bash
   python -m venv .venv
   source .venv/bin/activate
   pip install -e .
   cp .env.example .env
   nano .env
   ```
4. In `.env`, set `TELEGRAM_BOT_TOKEN`, your numeric `ADMIN_TELEGRAM_IDS`, `SCAN_INTERVAL_SECONDS=300` and optional `MAX_BACKTEST_LEVERAGE=20`. Leave the webhook secret blank when using polling mode.
5. Start the service:
   ```bash
   tmux new -s adnani
   bash scripts/start_termux.sh
   ```
6. To detach from tmux without stopping the bot, press `Ctrl+B`, then `D`. Return with `tmux attach -t adnani`.

Use only one Telegram connection mode. If a webhook was previously configured, remove it through Telegram before starting polling. Do not paste bot tokens or GitHub access tokens into chat.

For reliable 24/7 operation, use an always-on Docker host. Android may suspend Termux even with a wake lock, so phone hosting is best treated as a test or temporary setup.

## Termux one-command preflight
After cloning this branch, installing the project and configuring the private local `.env`, run:
```bash
bash scripts/termux_preflight.sh
```
It verifies live KuCoin data, Telegram authentication and admin-message delivery, runs the rolling research report, initializes SQLite and creates an integrity-checked backup. A `NOT_VALIDATED` research result is deliberately reported as a warning, not a pass. If the checks complete, start the services with `bash scripts/start_termux.sh`. Keep the bot token only in the phone's local `.env`.

## Docker deployment
1. Copy `.env.example` to `.env`, then set the Telegram token, webhook secret (webhook mode only) and numeric admin ID.
2. Build and start the API: `docker compose up -d --build adnani`.
3. Start recurring market scans: `docker compose --profile scanner up -d scanner-worker`.
4. For polling mode, start the Telegram worker: `docker compose --profile polling up -d telegram-poller`. Do not register a webhook while polling.
5. For webhook mode, provide a public HTTPS reverse proxy or Cloudflare Tunnel, set `PUBLIC_BASE_URL`, then run `docker compose exec adnani python scripts/register_webhook.py`.
6. For both background workers, enable both profiles: `docker compose --profile scanner --profile polling up -d scanner-worker telegram-poller`.
7. Check `docker compose ps` and `docker compose logs -f adnani scanner-worker`. Back up the named `adnani_data` volume before upgrades.

Compose binds port 8000 to localhost only. Do not expose it directly to the public internet.

## Local development
Python 3.12+:
```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
bash scripts/validate_local.sh
cp .env.example .env
uvicorn adnani.main:app --host 0.0.0.0 --port 8000
```

Configure `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET` (webhook mode), `ADMIN_TELEGRAM_IDS`, `PUBLIC_BASE_URL`, `DATABASE_URL`, `MAX_BACKTEST_LEVERAGE`, `SCAN_MAX_SYMBOLS` and `SCAN_INTERVAL_SECONDS` in deployment secrets or a private local `.env`. Never commit credentials.

## Live Telegram connection check
On the device or host that contains the private local `.env` file, run:
```bash
python scripts/verify_telegram.py
```
The check authenticates the bot with Telegram, reads webhook status and sends one test message to the first configured numeric admin ID. The admin must open the bot and send `/start` before the first direct message can be delivered. The script never prints the token. Do not upload `.env` or paste the token into chat.

## Walk-forward and parameter sensitivity
Run:
```bash
python scripts/walk_forward_validation.py XBTUSDTM
```
This runs three chronological out-of-sample folds, using 60 earlier candles only as warmup, and compares 12 combinations of symmetric pivot confirmation windows (1–4 bars) and reward/risk targets (1.5R, 1.8R, 2.1R). A result below 100 baseline OOS trades or with fewer than two profitable folds is marked `NOT_VALIDATED`. This is a short recent-data screen, not a multi-year or independent validation. It does not tune parameters on the test folds.

## Paper-monitor fairness and performance
The scanner worker runs the read-only paper monitor after each scan. Open candidates are fairly rotated between batches using an additive SQLite `last_checked_at` field, including candidates whose public market-data request temporarily fails. Telegram `/performance` reports only resolved paper outcomes, win rate, Profit Factor, net/average R and maximum drawdown in R. Ambiguous outcomes are shown separately and excluded from win-rate calculations. R metrics exclude fees, funding and slippage and are not USDT PnL. No exchange orders are submitted.

## SQLite backup and recovery
Create a consistent online SQLite backup:
```bash
python scripts/backup_database.py
```
Restore only after stopping the API and all workers:
```bash
python scripts/restore_database.py /path/to/backup.sqlite3 --confirm
```
Restore validates the source, creates a verified pre-restore safety copy when a live database exists, replaces the database atomically and checks integrity again. Backups are private local files and are excluded from Git and Docker build context. Keep a second encrypted copy outside the device.

## Safety and release gates
- Research timeframes: 4H, 1H and 15M; planned risk is capped at 1%.
- Signal-only: no order placement, account access, leverage changes, transfers or withdrawals.
- No confidence percentage until statistical calibration and independent validation.
- GitHub Actions run #339 passed on commit `b5ebc1a`: 101 tests, Ruff, live KuCoin public endpoints and Docker image/Compose/health smoke checks. The live KuCoin walk-forward data run completed but returned `NOT_VALIDATED` with zero baseline out-of-sample trades. Telegram token delivery and Android Termux execution remain device-local checks. The webhook validates its secret with constant-time comparison and deduplicates Telegram update IDs. No exchange credentials are required or stored. Do not deploy or enable live signals as validated until broader multi-regime data, independent replication, device-local Telegram/Termux checks and restore/rollback drills are complete.

## Telegram-admin signal filter settings
The administrator menu includes **⚙️ فیلترهای سیگنال**. Filter values are stored in D1 and applied to subsequent scans; published signal snapshots and active trade levels are not rewritten. Editable controls cover quality-score thresholds, RSI period/exhaustion levels, Supertrend ATR period/multiplier, relative-volume confirmation, minimum 24h turnover, and maximum spread. The admin can also independently switch the optional RSI, Supertrend, relative-volume, and independent-trend-vote scoring filters on or off from Telegram; the hard safety gates are never switchable. Input ranges enforce conservative safety floors: minimum quality 76, turnover at least 100,000 USDT, and maximum spread no more than 0.15%. Minimum reward/risk remains fixed at 2R and cannot be weakened through the panel. Changes and resets are written to the administrator audit log. Migration 0016 creates the persistent settings row.
