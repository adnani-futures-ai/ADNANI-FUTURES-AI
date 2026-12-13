-- Persist correlation controls for candidate and issued signal review.
ALTER TABLE scan_items ADD COLUMN correlation_risk TEXT NOT NULL DEFAULT 'UNKNOWN';
ALTER TABLE scan_items ADD COLUMN max_correlation REAL;
ALTER TABLE scan_items ADD COLUMN correlated_symbol TEXT;

ALTER TABLE signal_events ADD COLUMN correlation_risk TEXT NOT NULL DEFAULT 'UNKNOWN';
ALTER TABLE signal_events ADD COLUMN max_correlation REAL;
ALTER TABLE signal_events ADD COLUMN correlated_symbol TEXT;
