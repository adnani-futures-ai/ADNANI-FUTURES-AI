-- Deduplicated operational alert state for scan failures, cron delays and stale recovery.
CREATE TABLE IF NOT EXISTS ops_alert_state (
  alert_key TEXT PRIMARY KEY,
  active INTEGER NOT NULL DEFAULT 0 CHECK (active IN (0,1)),
  first_seen_at TEXT,
  last_notified_at TEXT,
  resolved_at TEXT,
  updated_at TEXT NOT NULL
);
