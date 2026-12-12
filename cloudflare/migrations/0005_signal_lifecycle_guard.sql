-- Enforce one active lifecycle record per contract and direction.
CREATE UNIQUE INDEX IF NOT EXISTS idx_signal_events_one_active_per_symbol
ON signal_events(symbol)
WHERE status IN ('MONITORING','PENDING','STARTED');
