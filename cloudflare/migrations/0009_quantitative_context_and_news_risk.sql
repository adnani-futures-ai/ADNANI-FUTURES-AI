-- Persist quantitative context and an expiring administrator-reviewed news-risk state.
ALTER TABLE scan_items ADD COLUMN quality_score INTEGER;
ALTER TABLE scan_items ADD COLUMN quality_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE scan_items ADD COLUMN market_regime TEXT NOT NULL DEFAULT 'UNKNOWN';
ALTER TABLE scan_items ADD COLUMN independent_vote TEXT NOT NULL DEFAULT 'NEUTRAL';
ALTER TABLE scan_items ADD COLUMN false_breakout INTEGER NOT NULL DEFAULT 0;
ALTER TABLE scan_items ADD COLUMN spread_pct REAL;

ALTER TABLE signal_events ADD COLUMN quality_score INTEGER;
ALTER TABLE signal_events ADD COLUMN quality_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE signal_events ADD COLUMN market_regime TEXT NOT NULL DEFAULT 'UNKNOWN';
ALTER TABLE signal_events ADD COLUMN independent_vote TEXT NOT NULL DEFAULT 'NEUTRAL';

CREATE TABLE IF NOT EXISTS news_risk_state (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  state TEXT NOT NULL CHECK (state IN ('UNKNOWN','LOW','HIGH','CRITICAL')),
  source TEXT NOT NULL DEFAULT 'UNSET',
  checked_at TEXT,
  expires_at TEXT,
  updated_by TEXT,
  updated_at TEXT NOT NULL
);
INSERT OR IGNORE INTO news_risk_state (id,state,source,checked_at,expires_at,updated_by,updated_at)
VALUES (1,'UNKNOWN','UNSET',NULL,NULL,NULL,datetime('now'));
