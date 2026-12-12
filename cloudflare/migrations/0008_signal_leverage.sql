-- Store the leverage shown with each signal. This is informational only; no orders are executed.
ALTER TABLE signal_events ADD COLUMN leverage REAL NOT NULL DEFAULT 3 CHECK (leverage >= 1 AND leverage <= 20);
