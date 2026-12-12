-- Prevent overlapping five-minute scheduled/manual scan cycles.
CREATE TABLE IF NOT EXISTS scan_locks (
  id INTEGER PRIMARY KEY CHECK (id=1),
  locked_until TEXT NOT NULL,
  owner_token TEXT
);
INSERT OR IGNORE INTO scan_locks (id,locked_until,owner_token)
VALUES (1,'1970-01-01T00:00:00.000Z',NULL);
