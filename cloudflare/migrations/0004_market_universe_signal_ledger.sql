-- Broad-market scan metadata and auditable signal lifecycle ledger.
ALTER TABLE scan_runs ADD COLUMN eligible_count INTEGER NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS signal_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  symbol TEXT NOT NULL,
  direction TEXT NOT NULL CHECK (direction IN ('LONG','SHORT')),
  status TEXT NOT NULL CHECK (status IN ('MONITORING','PENDING','STARTED','FINISHED')),
  outcome TEXT CHECK (outcome IN ('SUCCESS','FAILED','NEUTRAL')),
  entry_price REAL,
  stop_loss REAL,
  take_profit_1 REAL,
  take_profit_2 REAL,
  take_profit_3 REAL,
  take_profit_4 REAL,
  exit_price REAL,
  realized_r REAL,
  reason TEXT NOT NULL DEFAULT '',
  strategy_version TEXT NOT NULL DEFAULT 'v1',
  source_scan_id INTEGER,
  created_at TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT,
  updated_at TEXT NOT NULL,
  CHECK (entry_price IS NULL OR entry_price > 0),
  CHECK (stop_loss IS NULL OR stop_loss > 0),
  CHECK (exit_price IS NULL OR exit_price > 0)
);
CREATE INDEX IF NOT EXISTS idx_signal_events_status_created ON signal_events(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_signal_events_outcome_created ON signal_events(outcome, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_signal_events_symbol_status ON signal_events(symbol, status);

UPDATE subscription_plans
SET features_json = CASE
  WHEN EXISTS (SELECT 1 FROM json_each(subscription_plans.features_json) WHERE value = 'signals')
  THEN features_json
  ELSE json_insert(features_json, '$[#]', 'signals')
END,
updated_at = datetime('now')
WHERE code IN ('PRO','VIP');
