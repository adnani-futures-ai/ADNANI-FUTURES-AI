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

-- Published trade levels and decision evidence are immutable after creation.
CREATE TRIGGER IF NOT EXISTS trg_signal_decision_snapshot_immutable
BEFORE UPDATE OF direction, entry_price, stop_loss, take_profit_1, take_profit_2, take_profit_3, take_profit_4, leverage,
  quality_score, quality_json, market_regime, independent_vote,
  correlation_risk, max_correlation, correlated_symbol, strategy_version
ON signal_events
WHEN NEW.direction IS NOT OLD.direction
  OR NEW.entry_price IS NOT OLD.entry_price
  OR NEW.stop_loss IS NOT OLD.stop_loss
  OR NEW.take_profit_1 IS NOT OLD.take_profit_1
  OR NEW.take_profit_2 IS NOT OLD.take_profit_2
  OR NEW.take_profit_3 IS NOT OLD.take_profit_3
  OR NEW.take_profit_4 IS NOT OLD.take_profit_4
  OR NEW.leverage IS NOT OLD.leverage
  OR NEW.quality_score IS NOT OLD.quality_score
  OR NEW.quality_json IS NOT OLD.quality_json
  OR NEW.market_regime IS NOT OLD.market_regime
  OR NEW.independent_vote IS NOT OLD.independent_vote
  OR NEW.correlation_risk IS NOT OLD.correlation_risk
  OR NEW.max_correlation IS NOT OLD.max_correlation
  OR NEW.correlated_symbol IS NOT OLD.correlated_symbol
  OR NEW.strategy_version IS NOT OLD.strategy_version
BEGIN
  SELECT RAISE(ABORT, 'Published signal decision snapshot is immutable');
END;

-- Lifecycle evidence is append-only and cannot be silently rewritten or erased.
CREATE TRIGGER IF NOT EXISTS trg_signal_event_audit_no_update
BEFORE UPDATE ON signal_event_audit
BEGIN
  SELECT RAISE(ABORT, 'Signal lifecycle audit is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_signal_event_audit_no_delete
BEFORE DELETE ON signal_event_audit
BEGIN
  SELECT RAISE(ABORT, 'Signal lifecycle audit is append-only');
END;
