-- Rotate the top-liquidity universe in small batches to respect Worker subrequest limits.
ALTER TABLE scan_runs ADD COLUMN universe_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE scan_runs ADD COLUMN batch_offset INTEGER NOT NULL DEFAULT 0;
CREATE TABLE IF NOT EXISTS scan_cursor (
  id INTEGER PRIMARY KEY CHECK (id=1),
  next_offset INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);
INSERT OR IGNORE INTO scan_cursor (id,next_offset,updated_at)
VALUES (1,0,'1970-01-01T00:00:00.000Z');
