import test from "node:test";
import assert from "node:assert/strict";
import { DEFAULT_FILTER_SETTINGS, normalizeFilterSettings, parseFilterSetting } from "./filter-settings.mjs";

test("filter settings expose safe defaults", () => {
  assert.equal(normalizeFilterSettings(null).min_quality_score, 76);
  assert.equal(normalizeFilterSettings(null).min_turnover_usd, 100000);
  assert.equal(normalizeFilterSettings(null).max_spread_pct, 0.15);
  assert.equal(normalizeFilterSettings(null).enable_rsi, true);
  assert.equal(normalizeFilterSettings({ enable_rsi: false }).enable_rsi, false);
  assert.equal(normalizeFilterSettings({ enable_supertrend: "false" }).enable_supertrend, true);
  assert.deepEqual(normalizeFilterSettings({}), { ...DEFAULT_FILTER_SETTINGS });
});

test("filter setting parser enforces per-field bounds", () => {
  assert.equal(parseFilterSetting("rsi_period", "18"), 18);
  assert.equal(parseFilterSetting("rsi_period", "۱۸"), 18);
  assert.equal(parseFilterSetting("supertrend_multiplier", "۲٫۷"), 2.7);
  assert.equal(parseFilterSetting("supertrend_multiplier", "2.7"), 2.7);
  assert.throws(() => parseFilterSetting("min_quality_score", "60"), /value_out_of_range/);
  assert.throws(() => parseFilterSetting("min_turnover_usd", "50000"), /value_out_of_range/);
  assert.throws(() => parseFilterSetting("max_spread_pct", "0.5"), /value_out_of_range/);
  assert.throws(() => parseFilterSetting("unknown", "1"), /unknown_filter_setting/);
});

test("normalization repairs unsafe or inconsistent stored values", () => {
  const settings = normalizeFilterSettings({
    min_quality_score: 90,
    ranging_min_score: 80,
    transitional_min_score: 85,
    rsi_overbought: 65,
    rsi_oversold: 35,
    max_spread_pct: 0.9,
    min_turnover_usd: 1,
  });
  assert.equal(settings.min_quality_score, 90);
  assert.equal(settings.ranging_min_score, 90);
  assert.equal(settings.transitional_min_score, 90);
  assert.equal(settings.rsi_overbought, 70);
  assert.equal(settings.rsi_oversold, 30);
  assert.equal(settings.max_spread_pct, 0.15);
  assert.equal(settings.min_turnover_usd, 100000);
});
