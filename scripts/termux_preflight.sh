#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

if [ ! -f ".venv/bin/activate" ]; then
  echo "FAIL: create the project virtual environment first."
  exit 1
fi
if [ ! -f ".env" ]; then
  echo "FAIL: .env is missing. Configure the bot token and numeric admin ID locally."
  exit 1
fi

source .venv/bin/activate

echo "[1/5] Verify public KuCoin endpoints"
python scripts/verify_kucoin_public.py

echo "[2/5] Verify Telegram token, webhook state and admin delivery"
python scripts/verify_telegram.py

echo "[3/5] Rolling walk-forward and parameter sensitivity"
set +e
python scripts/walk_forward_validation.py XBTUSDTM
walk_status=$?
set -e
if [ "$walk_status" -eq 2 ]; then
  echo "WARNING: research result is NOT_VALIDATED. Do not treat it as a live strategy."
elif [ "$walk_status" -ne 0 ]; then
  exit "$walk_status"
fi

echo "[4/5] Initialize/check local SQLite database"
python -c "from adnani.database import Database; Database().initialize()"

echo "[5/5] Create and integrity-check a local backup"
python scripts/backup_database.py

echo "Device preflight finished. Start the app with: bash scripts/start_termux.sh"
