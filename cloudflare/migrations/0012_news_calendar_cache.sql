-- Cache authenticated high-impact economic-calendar events to respect provider quotas.
CREATE TABLE IF NOT EXISTS news_risk_cache (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  events_json TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL CHECK (status IN ('OK','ERROR')),
  fetched_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  last_error TEXT,
  updated_at TEXT NOT NULL
);
