export const DEFAULT_FILTER_SETTINGS = Object.freeze({
  min_quality_score: 76,
  ranging_min_score: 80,
  transitional_min_score: 85,
  rsi_period: 14,
  rsi_overbought: 70,
  rsi_oversold: 30,
  supertrend_atr_period: 10,
  supertrend_multiplier: 3,
  relative_volume_confirm_ratio: 1.5,
  min_turnover_usd: 100000,
  max_spread_pct: 0.15,
  enable_independent_vote: true,
  enable_relative_volume: true,
  enable_supertrend: true,
  enable_rsi: true,
});

export const FILTER_TOGGLE_META = Object.freeze({
  enable_independent_vote: { label: "رأی روند مستقل" },
  enable_relative_volume: { label: "حجم نسبی" },
  enable_supertrend: { label: "سوپرترند" },
  enable_rsi: { label: "RSI" },
});

export const FILTER_SETTING_META = Object.freeze({
  min_quality_score: { label: "حداقل امتیاز کیفیت", min: 76, max: 95, step: 1, unit: "از ۱۰۰" },
  ranging_min_score: { label: "آستانه بازار رنج", min: 80, max: 95, step: 1, unit: "از ۱۰۰" },
  transitional_min_score: { label: "آستانه بازار انتقالی", min: 85, max: 98, step: 1, unit: "از ۱۰۰" },
  rsi_period: { label: "دوره RSI", min: 7, max: 21, step: 1, unit: "کندل" },
  rsi_overbought: { label: "مرز اشباع خرید RSI", min: 65, max: 80, step: 1, unit: "" },
  rsi_oversold: { label: "مرز اشباع فروش RSI", min: 20, max: 35, step: 1, unit: "" },
  supertrend_atr_period: { label: "دوره ATR سوپرترند", min: 5, max: 20, step: 1, unit: "کندل" },
  supertrend_multiplier: { label: "ضریب سوپرترند", min: 1.5, max: 4, step: 0.1, unit: "×" },
  relative_volume_confirm_ratio: { label: "نسبت حجم تأییدی", min: 1, max: 3, step: 0.1, unit: "×" },
  min_turnover_usd: { label: "حداقل گردش مالی", min: 100000, max: 5000000, step: 50000, unit: "USDT" },
  max_spread_pct: { label: "حداکثر اسپرد", min: 0.05, max: 0.15, step: 0.01, unit: "%" },
});

export function normalizeFilterSettings(raw) {
  let source = raw;
  if (typeof raw === "string") {
    try { source = JSON.parse(raw); } catch { source = {}; }
  }
  source = source && typeof source === "object" && !Array.isArray(source) ? source : {};
  const result = { ...DEFAULT_FILTER_SETTINGS };
  for (const [key, enabled] of Object.entries(FILTER_TOGGLE_META)) {
    result[key] = typeof source[key] === "boolean" ? source[key] : DEFAULT_FILTER_SETTINGS[key];
  }
  for (const [key, meta] of Object.entries(FILTER_SETTING_META)) {
    const value = Number(source[key]);
    if (Number.isFinite(value) && value >= meta.min && value <= meta.max) {
      result[key] = meta.step < 1 ? Number(value.toFixed(2)) : Math.round(value);
    }
  }
  if (result.rsi_overbought - result.rsi_oversold < 30) {
    result.rsi_overbought = DEFAULT_FILTER_SETTINGS.rsi_overbought;
    result.rsi_oversold = DEFAULT_FILTER_SETTINGS.rsi_oversold;
  }
  if (result.ranging_min_score < result.min_quality_score) result.ranging_min_score = result.min_quality_score;
  if (result.transitional_min_score < result.ranging_min_score) result.transitional_min_score = result.ranging_min_score;
  return result;
}

export function parseFilterSetting(key, rawValue) {
  const meta = FILTER_SETTING_META[key];
  if (!meta) throw new Error("unknown_filter_setting");
  const normalizedText = String(rawValue).trim()
    .replace(/[۰-۹]/g, digit => String("۰۱۲۳۴۵۶۷۸۹".indexOf(digit)))
    .replace(/[٠-٩]/g, digit => String("٠١٢٣٤٥٦٧٨٩".indexOf(digit)))
    .replace(/[٫,]/g, ".")
    .replace(/[٬\s]/g, "");
  const value = Number(normalizedText);
  if (!Number.isFinite(value) || value < meta.min || value > meta.max) {
    throw new Error("value_out_of_range:" + meta.min + ":" + meta.max);
  }
  const normalized = meta.step < 1 ? Number(value.toFixed(2)) : Math.round(value);
  return normalized;
}

export async function readFilterSettings(db) {
  try {
    const row = await db.prepare("SELECT config_json FROM strategy_filter_settings WHERE id=1").first();
    return normalizeFilterSettings(row?.config_json || null);
  } catch {
    // Older staging databases may not have migration 0016 yet. Keep the known-safe defaults.
    return { ...DEFAULT_FILTER_SETTINGS };
  }
}
