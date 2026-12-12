-- Append-only audit trail for every material signal/paper-trade lifecycle transition.
CREATE TABLE IF NOT EXISTS signal_event_audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  signal_id INTEGER NOT NULL REFERENCES signal_events(id) ON DELETE RESTRICT,
  event_type TEXT NOT NULL CHECK (event_type IN (
    'SIGNAL_PUBLISHED',
    'ENTRY_TRIGGERED',
    'EXITED',
    'INVALIDATED_BEFORE_ISSUE'
  )),
  status_before TEXT,
  status_after TEXT NOT NULL CHECK (status_after IN ('MONITORING','PENDING','STARTED','FINISHED')),
  occurred_at TEXT NOT NULL,
  source_scan_id INTEGER,
  observed_high REAL,
  observed_low REAL,
  entry_price_snapshot REAL,
  stop_loss_snapshot REAL,
  take_profit_snapshot REAL,
  exit_price REAL,
  realized_r REAL,
  outcome TEXT CHECK (outcome IN ('SUCCESS','FAILED','NEUTRAL')),
  reason TEXT NOT NULL DEFAULT '',
  evidence_json TEXT NOT NULL DEFAULT '{}',
  UNIQUE(signal_id, event_type, occurred_at)
);

CREATE INDEX IF NOT EXISTS idx_signal_event_audit_signal_time
ON signal_event_audit(signal_id, occurred_at, id);

CREATE INDEX IF NOT EXISTS idx_signal_event_audit_type_time
ON signal_event_audit(event_type, occurred_at DESC);
