#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

if [ ! -f ".venv/bin/activate" ]; then
  echo "Missing .venv. Follow the README setup instructions first." >&2
  exit 1
fi

source .venv/bin/activate

echo "[1/3] Ruff lint"
ruff check --select E,F src tests

echo "[2/3] Python compile check"
python -m compileall -q src scripts tests

echo "[3/3] Pytest"
pytest -q

echo "Local validation completed successfully."
echo "This does not replace live KuCoin, Telegram, Docker or strategy validation."
