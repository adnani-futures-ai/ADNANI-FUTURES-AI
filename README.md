# ADNANI FUTURES AI

Clean-room, signal-only cryptocurrency futures research platform.

## Safety boundary
- Public market data only.
- No exchange order placement, leverage changes, withdrawals, or account-trading credentials.
- Signals are research outputs, not guarantees.
- Missing, stale, malformed, or insufficient market data must fail closed.

## Architecture
- FastAPI service
- Read-only market-data adapter (Toobit target; endpoint/schema verification required)
- Deterministic signal prototype and mandatory risk gate
- PostgreSQL-ready configuration; SQLite local-development default
- Telegram control plane is a later milestone and must enforce administrator allowlists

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

## Important
This initial foundation is not production-ready and is not a validated trading strategy.
Before deployment: verify Toobit public API responses, add persistence and migrations, implement Telegram authorization,
backtests including fees/funding/slippage, forward testing, monitoring, security review, and rollback procedures.
Never commit .env files, bot tokens, or credentials.
