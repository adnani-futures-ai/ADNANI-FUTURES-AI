#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

if [ ! -f ".venv/bin/activate" ]; then
  echo "Virtual environment not found. Run the setup commands in README.md first."
  exit 1
fi

if [ ! -f ".env" ]; then
  echo ".env is missing. Copy .env.example to .env and configure the Telegram bot."
  exit 1
fi

source .venv/bin/activate

if command -v termux-wake-lock >/dev/null 2>&1; then
  termux-wake-lock
fi

python -m uvicorn adnani.main:app --host 127.0.0.1 --port 8000 &
API_PID=$!
SCANNER_PID=""

cleanup() {
  if [ -n "$SCANNER_PID" ]; then
    kill "$SCANNER_PID" 2>/dev/null || true
  fi
  kill "$API_PID" 2>/dev/null || true
  if command -v termux-wake-unlock >/dev/null 2>&1; then
    termux-wake-unlock || true
  fi
}
trap cleanup EXIT INT TERM

python - <<'PY'
import time
import urllib.error
import urllib.request

for _ in range(30):
    try:
        with urllib.request.urlopen("http://127.0.0.1:8000/health", timeout=2) as response:
            if response.status == 200:
                print("ADNANI API is ready.")
                break
    except (urllib.error.URLError, TimeoutError):
        time.sleep(1)
else:
    raise SystemExit("ADNANI API did not become healthy.")
PY

python scripts/scanner_worker.py &
SCANNER_PID=$!

echo "API, scheduled scanner and Telegram polling are running."
echo "Keep this Termux session alive."
python scripts/telegram_polling.py
