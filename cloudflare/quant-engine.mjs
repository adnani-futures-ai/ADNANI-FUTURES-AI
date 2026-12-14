import { normalizeFilterSettings } from "./filter-settings.mjs";
const finite = value => Number.isFinite(Number(value));
const clamp = (value, min, max) => Math.min(max, Math.max(min, value));

function validCandles(rows, minimum = 25) {
  if (!Array.isArray(rows) || rows.length < minimum) return null;
  const normalized = rows.map(row => ({
    timestamp: Number(row.timestamp),
    open: Number(row.open ?? row.close),
    high: Number(row.high),
    low: Number(row.low),
    close: Number(row.close),
    volume: Number(row.volume ?? 0),
  }));
  for (let i = 0; i < normalized.length; i += 1) {
    const c = normalized[i];
    if (![c.timestamp,c.open,c.high,c.low,c.close,c.volume].every(Number.isFinite) ||
        c.low <= 0 || c.close <= 0 || c.high < Math.max(c.open,c.close,c.low) ||
        c.low > Math.min(c.open,c.close,c.high) || c.volume < 0 ||
        (i && c.timestamp <= normalized[i - 1].timestamp)) return null;
  }
  return normalized;
}

function linearSlope(values) {
  const n = values.length;
  if (n < 3) return 0;
  const meanX = (n - 1) / 2;
  const meanY = values.reduce((a,b) => a + b, 0) / n;
  let numerator = 0, denominator = 0;
  for (let i = 0; i < n; i += 1) {
    numerator += (i - meanX) * (values[i] - meanY);
    denominator += (i - meanX) ** 2;
  }
  return denominator ? numerator / denominator : 0;
}

export function classifyMarketRegime(rows) {
  const candles = validCandles(rows, 30);
  if (!candles) return { regime: "UNKNOWN", direction: "NEUTRAL", volatilityPct: null, efficiency: null };
  const closes = candles.slice(-30).map(c => c.close);
  const returns = closes.slice(1).map((value, i) => Math.log(value / closes[i]));
  const mean = returns.reduce((a,b) => a+b,0) / returns.length;
  const variance = returns.reduce((a,b) => a + (b-mean)**2,0) / returns.length;
  const volatilityPct = Math.sqrt(variance) * 100;
  const path = closes.slice(1).reduce((sum,value,i) => sum + Math.abs(value-closes[i]),0);
  const efficiency = path ? Math.abs(closes.at(-1)-closes[0]) / path : 0;
  const slopePct = linearSlope(closes) / closes[0] * 100;
  const direction = slopePct > 0.015 ? "BULLISH" : slopePct < -0.015 ? "BEARISH" : "NEUTRAL";
  const regime = volatilityPct >= 1.8 ? "HIGH_VOLATILITY" :
    efficiency < 0.22 ? "RANGING" :
    direction === "NEUTRAL" ? "TRANSITIONAL" : "TRENDING";
  return { regime, direction, volatilityPct, efficiency, slopePct };
}

export function independentTrendVote(rows) {
  const candles = validCandles(rows, 30);
  if (!candles) return { direction: "NEUTRAL", slopePct: null, confidence: 0 };
  const closes = candles.slice(-30).map(c => c.close);
  const slopePct = linearSlope(closes) / closes[0] * 100;
  const direction = slopePct > 0.02 ? "LONG" : slopePct < -0.02 ? "SHORT" : "NEUTRAL";
  const confidence = clamp(Math.abs(slopePct) * 1200, 0, 100);
  return { direction, slopePct, confidence };
}

export function detectFalseBreakout(rows, lookback = 20, tolerancePct = 0.08) {
  const candles = validCandles(rows, Math.max(lookback + 2, 25));
  if (!candles) return { detected: false, side: null, reason: "insufficient_or_invalid_data" };
  const current = candles.at(-1);
  const prior = candles.slice(-(lookback + 1), -1);
  const resistance = Math.max(...prior.map(c => c.high));
  const support = Math.min(...prior.map(c => c.low));
  const upperTolerance = resistance * tolerancePct / 100;
  const lowerTolerance = support * tolerancePct / 100;
  const failedUp = current.high > resistance + upperTolerance && current.close < resistance;
  const failedDown = current.low < support - lowerTolerance && current.close > support;
  if (failedUp) return { detected: true, side: "UP", level: resistance, close: current.close, timestamp: current.timestamp };
  if (failedDown) return { detected: true, side: "DOWN", level: support, close: current.close, timestamp: current.timestamp };
  return { detected: false, side: null, resistance, support, timestamp: current.timestamp };
}

export function relativeVolume(rows, lookback = 20) {
  const candles = validCandles(rows, lookback + 2);
  if (!candles) return { ratio: null, status: "UNKNOWN" };
  const prior = candles.slice(-(lookback + 1), -1).map(c => c.volume).sort((a,b) => a-b);
  const median = prior[Math.floor(prior.length / 2)];
  const current = candles.at(-1).volume;
  if (!(median > 0)) return { ratio: null, status: "UNKNOWN" };
  const ratio = current / median;
  return { ratio, status: ratio >= 1.5 ? "ELEVATED" : ratio <= 0.5 ? "LOW" : "NORMAL" };
}

export function calculateRsi(rows, period = 14) {
  const candles = validCandles(rows, period + 2);
  if (!candles || !Number.isInteger(period) || period < 2) return { value: null, status: "UNKNOWN" };
  let gain = 0, loss = 0;
  for (let i = 1; i <= period; i += 1) {
    const change = candles[i].close - candles[i - 1].close;
    if (change > 0) gain += change;
    else loss -= change;
  }
  gain /= period;
  loss /= period;
  for (let i = period + 1; i < candles.length; i += 1) {
    const change = candles[i].close - candles[i - 1].close;
    gain = (gain * (period - 1) + Math.max(0, change)) / period;
    loss = (loss * (period - 1) + Math.max(0, -change)) / period;
  }
  const value = loss === 0 ? (gain === 0 ? 50 : 100) : 100 - 100 / (1 + gain / loss);
  return { value: Number(value.toFixed(2)), status: value >= 70 ? "OVERBOUGHT" : value <= 30 ? "OVERSOLD" : "NEUTRAL" };
}

export function calculateSupertrend(rows, period = 10, multiplier = 3) {
  const candles = validCandles(rows, period + 3);
  if (!candles || !Number.isInteger(period) || period < 2 || !Number.isFinite(multiplier) || multiplier <= 0) {
    return { direction: "UNKNOWN", value: null };
  }
  const tr = candles.map((c, i) => {
    if (i === 0) return c.high - c.low;
    const previous = candles[i - 1].close;
    return Math.max(c.high - c.low, Math.abs(c.high - previous), Math.abs(c.low - previous));
  });
  const atr = Array(candles.length).fill(null);
  atr[period - 1] = tr.slice(0, period).reduce((a, b) => a + b, 0) / period;
  for (let i = period; i < candles.length; i += 1) {
    atr[i] = (atr[i - 1] * (period - 1) + tr[i]) / period;
  }
  let finalUpper = null, finalLower = null, direction = "UNKNOWN", value = null;
  for (let i = period - 1; i < candles.length; i += 1) {
    const middle = (candles[i].high + candles[i].low) / 2;
    const basicUpper = middle + multiplier * atr[i];
    const basicLower = middle - multiplier * atr[i];
    const previousClose = i ? candles[i - 1].close : candles[i].close;
    const upper = finalUpper === null || basicUpper < finalUpper || previousClose > finalUpper ? basicUpper : finalUpper;
    const lower = finalLower === null || basicLower > finalLower || previousClose < finalLower ? basicLower : finalLower;
    if (value === null) {
      direction = candles[i].close >= middle ? "BULLISH" : "BEARISH";
    } else if (direction === "BEARISH" && candles[i].close > upper) {
      direction = "BULLISH";
    } else if (direction === "BULLISH" && candles[i].close < lower) {
      direction = "BEARISH";
    }
    value = direction === "BULLISH" ? lower : upper;
    finalUpper = upper;
    finalLower = lower;
  }
  return { direction, value: Number.isFinite(value) ? value : null, period, multiplier };
}

function simpleMovingAverage(values, period) {
  if (!Array.isArray(values) || values.length < period) return null;
  const slice = values.slice(-period);
  return slice.reduce((sum, value) => sum + value, 0) / period;
}

export function analyzeTechnicalEvidence(candleSeries = {}, structures = {}, filterSettings = {}) {
  const rsiPeriod = Number(filterSettings.rsi_period) || 14;
  const supertrendPeriod = Number(filterSettings.supertrend_atr_period) || 10;
  const supertrendMultiplier = Number(filterSettings.supertrend_multiplier) || 3;
  const evidence = { supertrend: {}, rsi: {}, maCloud: {}, structureBreak: {} };
  for (const timeframe of ["4h", "1h", "15m"]) {
    const rows = candleSeries[timeframe];
    const structure = structures[timeframe] || {};
    const rsi = calculateRsi(rows, rsiPeriod);
    const supertrend = calculateSupertrend(rows, supertrendPeriod, supertrendMultiplier);
    const closes = Array.isArray(rows) ? rows.map(row => Number(row.close)) : [];
    const fast = simpleMovingAverage(closes, 10);
    const slow = simpleMovingAverage(closes, 40);
    evidence.supertrend[timeframe] = supertrend.direction;
    evidence.rsi[timeframe] = rsi.value;
    evidence.maCloud[timeframe] = fast === null || slow === null
      ? "UNKNOWN" : fast > slow ? "BULLISH" : fast < slow ? "BEARISH" : "NEUTRAL";
    const close = closes.at(-1);
    const swingHigh = structure.swingHigh == null ? NaN : Number(structure.swingHigh);
    const swingLow = structure.swingLow == null ? NaN : Number(structure.swingLow);
    let event = "NONE", direction = null;
    if (Number.isFinite(close) && Number.isFinite(swingHigh) && close > swingHigh) {
      direction = "LONG";
      event = structure.trend === "BEARISH" ? "CHoCH" : "BOS";
    } else if (Number.isFinite(close) && Number.isFinite(swingLow) && close < swingLow) {
      direction = "SHORT";
      event = structure.trend === "BULLISH" ? "CHoCH" : "BOS";
    }
    evidence.structureBreak[timeframe] = { event, direction, close: Number.isFinite(close) ? close : null,
      swingHigh: Number.isFinite(swingHigh) ? swingHigh : null, swingLow: Number.isFinite(swingLow) ? swingLow : null };
  }
  return evidence;
}

export function scoreSignalQuality(input = {}) {
  const reasons = [];
  const missingEvidence = [];
  const hardBlockers = [];
  let score = 0;
  const numberOrMissing = value =>
    value === null || value === undefined || value === "" ? NaN : Number(value);
  const direction = input.direction;
  const trends = input.trends || {};
  const expectedTrend = direction === "LONG" ? "BULLISH" : direction === "SHORT" ? "BEARISH" : null;
  const filterSettings = normalizeFilterSettings(input.filterSettings || {});
  const minTurnover = Math.max(100000, Number(filterSettings.min_turnover_usd) || 100000);
  const maxSpread = clamp(Number(filterSettings.max_spread_pct ?? 0.15), 0.05, 0.15);
  const minRiskReward = 2;
  const volumeConfirmRatio = clamp(Number(filterSettings.relative_volume_confirm_ratio) || 1.5, 1, 3);

  // Primary structure gate: 4H and 1H lead; 15M must also agree before a setup can be published.
  if (!expectedTrend) {
    missingEvidence.push("جهت سیگنال نامعتبر است");
  } else {
    const higherAligned = ["4h", "1h"].every(tf => trends[tf] === expectedTrend);
    const lowerAligned = trends["15m"] === expectedTrend;
    if (!higherAligned || !lowerAligned) {
      hardBlockers.push("TIMEFRAME_MISALIGNMENT");
      reasons.push("ساختار ۴ساعته، ۱ساعته و تأیید ۱۵دقیقه‌ای هم‌جهت نیستند");
    } else score += 20;
  }

  const vote = input.independentVote?.direction;
  if (filterSettings.enable_independent_vote) {
    if (vote === direction) score += 7;
    else if (vote === "LONG" || vote === "SHORT") {
      reasons.push("رأی شیب مستقل با ساختار قیمت هم‌جهت نیست؛ به‌عنوان هشدار کمکی ثبت شد");
    } else reasons.push("رأی شیب مستقل خنثی یا ناموجود است؛ فیلتر اصلی همچنان ساختار قیمت است");
  } else reasons.push("فیلتر رأی روند مستقل توسط مدیر خاموش است");

  const regime = input.regime?.regime;
  let minimumScore = clamp(Number(filterSettings.min_quality_score) || 76, 76, 95);
  if (regime === "TRENDING") score += 7;
  else if (regime === "RANGING") {
    score += 4;
    minimumScore = Math.max(minimumScore, clamp(Number(filterSettings.ranging_min_score) || 80, 80, 95));
    reasons.push("بازار رنج است؛ آستانه کیفیت سخت‌گیرانه‌تر شد");
  } else if (regime === "TRANSITIONAL") {
    score += 2;
    minimumScore = Math.max(minimumScore, clamp(Number(filterSettings.transitional_min_score) || 85, 85, 98));
    reasons.push("بازار در حال گذار است؛ آستانه کیفیت سخت‌گیرانه‌تر شد");
  } else if (regime === "HIGH_VOLATILITY") {
    hardBlockers.push("HIGH_VOLATILITY");
    reasons.push("نوسان بازار بیش از حد بالاست");
  } else missingEvidence.push("رژیم بازار مشخص نیست");

  if (input.falseBreakout?.detected === true) {
    hardBlockers.push("FALSE_BREAKOUT");
    reasons.push("شکست کاذب محتمل است");
  } else if (input.falseBreakout?.detected === false) score += 8;
  else missingEvidence.push("داده تشخیص شکست کاذب موجود نیست");

  // Volume is deliberately auxiliary: low or unavailable volume never blocks a setup by itself.
  const volumeRatio = numberOrMissing(input.relativeVolume?.ratio);
  if (filterSettings.enable_relative_volume) {
    if (Number.isFinite(volumeRatio)) {
      if (volumeRatio >= volumeConfirmRatio) score += 3;
      else if (volumeRatio >= 1) score += 2;
      else if (volumeRatio >= 0.7) score += 1;
      else reasons.push("حجم نسبی ضعیف است؛ به‌عنوان هشدار کمکی ثبت شد");
    } else reasons.push("حجم نسبی در دسترس نیست؛ بدون وتوی سیگنال");
  } else reasons.push("فیلتر حجم نسبی توسط مدیر خاموش است");

  const turnover = numberOrMissing(input.turnover24h);
  if (Number.isFinite(turnover)) {
    if (turnover >= minTurnover * 10) score += 7;
    else if (turnover >= minTurnover * 5) {
      score += 5;
      reasons.push("نقدشوندگی متوسط است");
    } else if (turnover >= minTurnover) {
      score += 2;
      reasons.push("نقدشوندگی پایین‌تر از حد مطلوب است");
    } else {
      hardBlockers.push("LOW_TURNOVER");
      reasons.push("گردش مالی ۲۴ساعته برای ورود کافی نیست");
    }
  } else missingEvidence.push("گردش مالی ۲۴ساعته موجود نیست");

  const spread = numberOrMissing(input.spreadPct);
  if (Number.isFinite(spread)) {
    if (spread <= maxSpread / 3) score += 9;
    else if (spread <= maxSpread * 2 / 3) {
      score += 7;
      reasons.push("اسپرد قابل قبول است اما ایده‌آل نیست");
    } else if (spread <= maxSpread) {
      score += 4;
      reasons.push("اسپرد نسبتاً زیاد است");
    } else {
      hardBlockers.push("WIDE_SPREAD");
      reasons.push("اسپرد بازار بیش از حد مجاز است");
    }
  } else missingEvidence.push("اسپرد معتبر دفتر سفارش موجود نیست");

  const rr = numberOrMissing(input.riskReward);
  if (Number.isFinite(rr)) {
    if (rr >= minRiskReward + 0.5) score += 7;
    else if (rr >= minRiskReward) score += 6;
    else {
      hardBlockers.push("LOW_RISK_REWARD");
      reasons.push("نسبت ریسک به بازده کمتر از حداقل ۲R است");
    }
  } else missingEvidence.push("نسبت ریسک به بازده مشخص نیست");

  const age = numberOrMissing(input.dataAgeSeconds);
  if (Number.isFinite(age)) {
    if (age <= 10) score += 5;
    else if (age <= 30) {
      score += 4;
      reasons.push("داده کمی قدیمی است");
    } else if (age <= 60) {
      score += 2;
      reasons.push("تازگی داده نزدیک به حد مجاز است");
    } else {
      hardBlockers.push("STALE_DATA");
      reasons.push("داده بازار قدیمی است");
    }
  } else missingEvidence.push("زمان آخرین snapshot معتبر موجود نیست");

  const news = input.newsRisk;
  if (news === "LOW" || news === "NONE") score += 5;
  else if (news === "HIGH" || news === "CRITICAL") {
    hardBlockers.push("NEWS_RISK");
    reasons.push("ریسک خبری بالا یا بحرانی است");
  } else missingEvidence.push("وضعیت ریسک خبری نامشخص است");

  const strategyHealth = input.strategyHealth || "WARMUP";
  if (strategyHealth === "DEGRADED") {
    minimumScore = Math.min(95, minimumScore + 10);
    reasons.push("عملکرد ۳۰ نتیجه اخیر ضعیف شده؛ آستانه کیفیت افزایش یافت");
  } else if (strategyHealth === "PAUSED") {
    hardBlockers.push("STRATEGY_CIRCUIT_BREAKER");
    reasons.push("مدار محافظ عملکرد، صدور سیگنال جدید را متوقف کرده است");
  } else if (strategyHealth === "UNKNOWN") {
    missingEvidence.push("وضعیت عملکرد استراتژی قابل ارزیابی نیست");
  } else score += 3;

  const correlationRisk = input.correlationRisk;
  if (correlationRisk === "LOW" || correlationRisk === "NONE") score += 7;
  else if (correlationRisk === "HIGH") {
    hardBlockers.push("HIGH_CORRELATION");
    reasons.push("همبستگی زیاد با موقعیت هم‌جهت فعال شناسایی شد");
  } else missingEvidence.push("ریسک همبستگی قابل ارزیابی نیست");

  // Supertrend is corroborating evidence, never a standalone direction gate.
  if (filterSettings.enable_supertrend) {
    const supertrend = input.technicalEvidence?.supertrend || {};
    const matchingSupertrend = ["4h", "1h", "15m"].filter(tf => supertrend[tf] === expectedTrend).length;
    score += matchingSupertrend * 2;
    if (matchingSupertrend < 3) reasons.push("Supertrend همه تایم‌فریم‌ها هم‌جهت نیست؛ نقش آن صرفاً تأییدی است");
  } else reasons.push("فیلتر سوپرترند توسط مدیر خاموش است");

  // RSI is a momentum-exhaustion warning, not an absolute overbought/oversold veto.
  if (filterSettings.enable_rsi) {
    const rsi15m = numberOrMissing(input.technicalEvidence?.rsi?.["15m"]);
    const rsiOverbought = clamp(Number(filterSettings.rsi_overbought) || 70, 65, 80);
    const rsiOversold = clamp(Number(filterSettings.rsi_oversold) || 30, 20, 35);
    if (Number.isFinite(rsi15m)) {
      const exhausted = direction === "LONG" ? rsi15m >= rsiOverbought : direction === "SHORT" ? rsi15m <= rsiOversold : false;
      if (exhausted) reasons.push("هشدار اشباع مومنتوم در RSI پانزده‌دقیقه؛ امتیاز تأییدی کاهش یافت");
      else if (rsi15m >= 35 && rsi15m <= 65) score += 4;
      else score += 2;
    } else reasons.push("RSI پانزده‌دقیقه در دسترس نیست؛ فقط هشدار تشخیصی");
  } else reasons.push("فیلتر RSI توسط مدیر خاموش است");

  const structureBreak = input.technicalEvidence?.structureBreak?.["15m"];
  if (structureBreak?.event === "CHoCH" && structureBreak.direction && structureBreak.direction !== direction) {
    hardBlockers.push("OPPOSITE_CHOCH");
    reasons.push("تغییر کاراکتر ساختار ۱۵دقیقه خلاف جهت سیگنال ثبت شده است");
  } else if (structureBreak?.event === "BOS" && structureBreak.direction === direction) {
    score += 2;
  } else if (structureBreak?.event === "CHoCH") {
    reasons.push("CHoCH هم‌جهت ثبت شد؛ منتظر تثبیت ساختار");
  } else reasons.push("BOS تأییدشده ۱۵دقیقه هنوز ثبت نشده است");

  const maCloud = input.technicalEvidence?.maCloud;
  if (maCloud && Object.keys(maCloud).length) {
    reasons.push("MA Cloud فقط در گزارش تحلیلی ثبت شده و امتیاز مستقل ندارد");
  }

  return {
    score: clamp(score, 0, 100),
    minimumScore,
    strategyHealth,
    eligible: score >= minimumScore && hardBlockers.length === 0 && missingEvidence.length === 0,
    complete: missingEvidence.length === 0,
    reasons: [...reasons, ...missingEvidence],
    missingEvidence,
    hardBlockers,
    technicalEvidence: input.technicalEvidence || null,
    filterSettings: { ...filterSettings },
  };
}

export function parseEconomicCalendar(payload) {
  const events = payload?.events;
  if (!Array.isArray(events) || events.length > 20 || payload?.stale === true) {
    throw new Error("economic_calendar_payload_incomplete");
  }
  if (payload?.total == null) throw new Error("economic_calendar_total_missing");
  const total = Number(payload.total);
  if (!Number.isFinite(total) || total !== events.length || total > 20) {
    throw new Error("economic_calendar_response_truncated");
  }
  return events.map(event => {
    const impact = String(event?.impact || "").toUpperCase();
    const timestamp = event?.release_at_utc || event?.time_utc;
    if (!timestamp || !Number.isFinite(Date.parse(timestamp))) {
      throw new Error("economic_calendar_event_missing_utc_time");
    }
    if (!["HIGH","CRITICAL"].includes(impact)) {
      throw new Error("economic_calendar_unexpected_impact");
    }
    return {
      timestamp,
      impact,
      name: String(event.name || event.title || "High impact economic event").slice(0, 180),
      country: String(event.country || event.currency || "").slice(0, 8),
      sourceUrl: typeof event.source_url === "string" ? event.source_url.slice(0, 500) : null,
      sourceName: typeof event.source_name === "string" ? event.source_name.slice(0, 100) : "FinanceCalendar",
      sourceLicense: typeof event.source_license === "string" ? event.source_license.slice(0, 200) : null,
      sourceLicenseUrl: typeof event.source_license_url === "string" ? event.source_license_url.slice(0, 500) : null,
      sourceNotice: typeof event.source_notice === "string" ? event.source_notice.slice(0, 300) : null,
    };
  });
}

export function evaluateNewsRisk(events, now = Date.now(), horizonMinutes = 30) {
  if (!Array.isArray(events)) return { risk: "UNKNOWN", blocked: false, reason: "news_feed_unavailable" };
  const relevant = events.filter(event => {
    const at = Date.parse(event?.timestamp);
    const impact = String(event?.impact || "").toUpperCase();
    return Number.isFinite(at) && at >= now - horizonMinutes*60_000 &&
      at <= now + horizonMinutes*60_000 && ["HIGH","CRITICAL"].includes(impact);
  });
  if (relevant.some(event => String(event.impact).toUpperCase() === "CRITICAL"))
    return { risk: "CRITICAL", blocked: true, reason: "critical_news_window", count: relevant.length };
  if (relevant.length) return { risk: "HIGH", blocked: true, reason: "high_impact_news_window", count: relevant.length };
  return { risk: "LOW", blocked: false, reason: "no_high_impact_event_in_supplied_feed", count: 0 };
}

export function evaluateStrategyHealth(realizedRValues) {
  if (!Array.isArray(realizedRValues)) return { state: "UNKNOWN", sampleSize: 0, expectancyR: null, profitFactor: null };
  if (realizedRValues.length < 30) return {
    state: "WARMUP", sampleSize: realizedRValues.length, expectancyR: null, profitFactor: null,
  };
  const values = realizedRValues.slice(0, 30).map(Number);
  if (!values.every(Number.isFinite)) return {
    state: "UNKNOWN", sampleSize: values.length, expectancyR: null, profitFactor: null,
  };
  const grossProfit = values.reduce((sum,value)=>sum+(value>0?value:0),0);
  const grossLoss = values.reduce((sum,value)=>sum+(value<0?-value:0),0);
  const expectancyR = values.reduce((sum,value)=>sum+value,0)/values.length;
  const profitFactor = grossLoss>0?grossProfit/grossLoss:grossProfit>0?Infinity:null;
  const state = profitFactor !== null && profitFactor < 0.8 && expectancyR < -0.1
    ? "PAUSED"
    : expectancyR <= 0 || (profitFactor !== null && profitFactor < 1)
      ? "DEGRADED"
      : "NORMAL";
  return { state, sampleSize: values.length, expectancyR, profitFactor };
}

export function calculatePositionRisk({ equity, riskPct, entry, stop, maxLeverage = 3 } = {}) {
  const values = [equity,riskPct,entry,stop,maxLeverage].map(Number);
  if (!values.every(Number.isFinite) || equity <= 0 || riskPct <= 0 || riskPct > 1 ||
      entry <= 0 || stop <= 0 || entry === stop || maxLeverage < 1 || maxLeverage > 20) {
    return { valid: false, reason: "invalid_risk_inputs" };
  }
  const riskBudget = equity * riskPct / 100;
  const stopDistancePct = Math.abs(entry-stop) / entry;
  const notional = riskBudget / stopDistancePct;
  const marginRequired = notional / maxLeverage;
  return { valid: true, riskBudget, notional, marginRequired, quantity: notional / entry,
    stopDistancePct: stopDistancePct * 100, maxLossAtStop: riskBudget, leverageIsInformational: true };
}


export function calculateOrderBookSpread(snapshot, nowMs = Date.now()) {
  const bids = snapshot?.bids, asks = snapshot?.asks;
  const rawTimestamp = Number(snapshot?.ts);
  const timestampMs = rawTimestamp > 100_000_000_000_000 ? rawTimestamp / 1_000_000 : rawTimestamp;
  if (!Array.isArray(bids) || !Array.isArray(asks) || !bids.length || !asks.length ||
      !Number.isFinite(timestampMs) || timestampMs <= 0 ||
      timestampMs > nowMs + 5_000 || nowMs - timestampMs > 60_000) {
    return { valid: false, spreadPct: null, reason: "stale_or_malformed_order_book" };
  }
  const bid = Number(bids[0]?.[0]), ask = Number(asks[0]?.[0]);
  if (!Number.isFinite(bid) || !Number.isFinite(ask) || bid <= 0 || ask <= bid) {
    return { valid: false, spreadPct: null, reason: "crossed_or_invalid_order_book" };
  }
  const mid = (bid + ask) / 2;
  return { valid: true, bestBid: bid, bestAsk: ask, midPrice: mid,
    spread: ask - bid, spreadPct: (ask - bid) / mid * 100,
    timestampMs, ageSeconds: Math.max(0, (nowMs - timestampMs) / 1000) };
}

export function calculateCorrelation(leftRows, rightRows, lookback = 30) {
  const left = validCandles(leftRows, lookback + 1);
  const right = validCandles(rightRows, lookback + 1);
  if (!left || !right) return { correlation: null, status: "INSUFFICIENT_DATA" };
  const rightByTime = new Map(right.map(c => [c.timestamp, c.close]));
  const aligned = left.filter(c => rightByTime.has(c.timestamp)).slice(-(lookback + 1));
  if (aligned.length < lookback + 1) return { correlation: null, status: "UNALIGNED_DATA" };
  const a = [], b = [];
  for (let i = 1; i < aligned.length; i += 1) {
    const previousLeft = aligned[i - 1].close;
    const previousRight = rightByTime.get(aligned[i - 1].timestamp);
    a.push(Math.log(aligned[i].close / previousLeft));
    b.push(Math.log(rightByTime.get(aligned[i].timestamp) / previousRight));
  }
  const n = a.length;
  const ax=a, bx=b;
  const ma=ax.reduce((s,v)=>s+v,0)/n, mb=bx.reduce((s,v)=>s+v,0)/n;
  let cov=0, va=0, vb=0;
  for(let i=0;i<n;i++){cov+=(ax[i]-ma)*(bx[i]-mb);va+=(ax[i]-ma)**2;vb+=(bx[i]-mb)**2;}
  if (!va || !vb) return { correlation: null, status: "ZERO_VARIANCE" };
  const correlation = cov / Math.sqrt(va*vb);
  return { correlation, status: Math.abs(correlation) >= 0.8 ? "HIGH_CORRELATION" : "NORMAL" };
}
