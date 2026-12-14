-- Independent paper-trade management state. Original signal decision levels remain immutable.
CREATE TABLE IF NOT EXISTS signal_trade_management (
  signal_id INTEGER PRIMARY KEY REFERENCES signal_events(id) ON DELETE RESTRICT,
  policy_version TEXT NOT NULL DEFAULT 'paper-tp-ladder-v1',
  targets_json TEXT NOT NULL,
  hit_flags_json TEXT NOT NULL DEFAULT '[false,false,false,false]',
  current_stop REAL NOT NULL,
  remaining_fraction REAL NOT NULL DEFAULT 1 CHECK (remaining_fraction >= 0 AND remaining_fraction <= 1),
  realized_r REAL NOT NULL DEFAULT 0,
  last_candle_at INTEGER,
  exit_warning_active INTEGER NOT NULL DEFAULT 0 CHECK (exit_warning_active IN (0,1)),
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS signal_management_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  signal_id INTEGER NOT NULL REFERENCES signal_events(id) ON DELETE RESTRICT,
  event_key TEXT NOT NULL,
  event_type TEXT NOT NULL CHECK (event_type IN ('TP1','TP2','TP3','TP4_EXIT','STOP_EXIT','EXIT_WARNING','HOLD')),
  candle_at INTEGER NOT NULL,
  price REAL,
  current_stop REAL,
  remaining_fraction REAL NOT NULL,
  realized_r REAL NOT NULL,
  reason TEXT NOT NULL DEFAULT '',
  details_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  UNIQUE(signal_id, event_key)
);
CREATE INDEX IF NOT EXISTS idx_signal_management_events_signal_time
ON signal_management_events(signal_id, candle_at, id);

CREATE TRIGGER IF NOT EXISTS trg_signal_management_events_no_update
BEFORE UPDATE ON signal_management_events
BEGIN
  SELECT RAISE(ABORT, 'Signal management events are append-only');
END;
CREATE TRIGGER IF NOT EXISTS trg_signal_management_events_no_delete
BEFORE DELETE ON signal_management_events
BEGIN
  SELECT RAISE(ABORT, 'Signal management events are append-only');
END;
