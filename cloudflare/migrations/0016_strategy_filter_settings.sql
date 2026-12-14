-- Administrator-editable signal filter settings. Safety floors are enforced in code.
CREATE TABLE IF NOT EXISTS strategy_filter_settings (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  config_json TEXT NOT NULL,
  updated_by TEXT,
  updated_at TEXT NOT NULL
);

INSERT OR IGNORE INTO strategy_filter_settings (id, config_json, updated_by, updated_at)
VALUES (
  1,
  '{"min_quality_score":76,"ranging_min_score":80,"transitional_min_score":85,"rsi_period":14,"rsi_overbought":70,"rsi_oversold":30,"supertrend_atr_period":10,"supertrend_multiplier":3,"relative_volume_confirm_ratio":1.5,"min_turnover_usd":100000,"max_spread_pct":0.15,"enable_independent_vote":true,"enable_relative_volume":true,"enable_supertrend":true,"enable_rsi":true}',
  NULL,
  CURRENT_TIMESTAMP
);
