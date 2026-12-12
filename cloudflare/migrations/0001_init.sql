CREATE TABLE IF NOT EXISTS scan_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  completed_at TEXT NOT NULL,
  scanned_count INTEGER NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('COMPLETED','COMPLETED_WITH_GAPS'))
);
CREATE TABLE IF NOT EXISTS scan_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER NOT NULL REFERENCES scan_runs(id) ON DELETE CASCADE,
  symbol TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('WATCH_LONG','WATCH_SHORT','NO_CONFLUENCE','DATA_UNAVAILABLE')),
  trends_json TEXT NOT NULL,
  last_price REAL,
  turnover_24h REAL,
  reason TEXT
);
CREATE INDEX IF NOT EXISTS idx_scan_runs_completed ON scan_runs(completed_at DESC);
CREATE INDEX IF NOT EXISTS idx_scan_items_run ON scan_items(run_id);
CREATE TABLE IF NOT EXISTS latest_watchlist (
  symbol TEXT PRIMARY KEY,
  status TEXT NOT NULL CHECK (status IN ('WATCH_LONG','WATCH_SHORT')),
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bot_admins (
  telegram_user_id TEXT PRIMARY KEY,
  chat_id TEXT NOT NULL,
  claimed_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_bot_admins_single_admin ON bot_admins ((1));
