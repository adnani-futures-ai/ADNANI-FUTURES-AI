import { handleTelegramUpdate, notifyWatchSubscribers, notifySignalSubscribers } from "./telegram-ui.mjs";
import { createTradeManagementState, evaluateTradeManagement } from "./trade-management.mjs";
import { calculateCorrelation, calculateOrderBookSpread, classifyMarketRegime, detectFalseBreakout, evaluateNewsRisk, evaluateStrategyHealth, independentTrendVote, parseEconomicCalendar, relativeVolume, scoreSignalQuality } from "./quant-engine.mjs";

const KUCOIN = "https://api-futures.kucoin.com";
const TIMEFRAMES = [
  { key: "4h", minutes: 240, granularity: 240 },
  { key: "1h", minutes: 60, granularity: 60 },
  { key: "15m", minutes: 15, granularity: 15 },
];

export function shouldNotifyOperationalAlert(row, nowMs = Date.now(), cooldownMs = 15 * 60_000) {
  if (!row || Number(row.active) !== 1) return true;
  const last = Date.parse(row.last_notified_at || "");
  return !Number.isFinite(last) || nowMs - last >= cooldownMs;
}

export function formatSignalNotification(change) {
  const signal = change?.signal || {};
  const direction = signal.direction === "LONG" ? "🟢 ▲ LONG" : "🔴 ▼ SHORT";
  let quality = {};
  if (signal.quality && typeof signal.quality === "object") quality = signal.quality;
  else if (typeof signal.quality_json === "string") {
    try { quality = JSON.parse(signal.quality_json); } catch { quality = {}; }
  }
  const reasons = Array.isArray(quality.reasons) ? quality.reasons.filter(Boolean).slice(0, 3) : [];
  const regimes = { TRENDING: "رونددار", RANGING: "رنج", TRANSITIONAL: "در حال گذار", HIGH_VOLATILITY: "نوسان بالا", UNKNOWN: "نامشخص" };
  const correlations = { NONE: "ناچیز", LOW: "کم", HIGH: "زیاد", UNKNOWN: "نامشخص" };
  const score = signal.quality_score == null ? null : Number(signal.quality_score);
  const setup = [
    direction,
    String(signal.symbol || "نماد نامشخص"),
    "Enter: " + (signal.entry_price ?? "—"),
    "Stop: " + (signal.stop_loss ?? "—"),
    "Take: " + (signal.take_profit_1 ?? "—"),
    "Leverage: " + (signal.leverage ?? 3) + "x",
    "امتیاز کیفیت: " + (Number.isFinite(score) ? score + "/100" : "—") + " (احتمال برد نیست)",
    "رژیم بازار: " + (regimes[signal.market_regime] || signal.market_regime || "نامشخص"),
    "رأی موتور مستقل: " + (signal.independent_vote || "نامشخص"),
    "ریسک همبستگی: " + (correlations[signal.correlation_risk] || signal.correlation_risk || "نامشخص"),
  ].join("\n");
  const evidence = reasons.length
    ? "\nملاحظات کیفیت: " + reasons.join("؛ ")
    : "\nکنترل‌های الزامی کیفیت و داده برای این سیگنال عبور کرده‌اند.";
  const reasonLabels = {
    invalidated_before_entry: "شرایط ورود پیش از فعال‌شدن از بین رفت",
    market_reversal_after_entry: "پس از ورود، بازگشت تأییدشده ساختار بازار",
    market_structure_invalidated_after_entry: "ساختار بازار پس از ورود بی‌اعتبار شد",
    stop_loss_hit: "حد ضرر فعال شد",
    take_profit_1_hit: "حد سود فعال شد",
    stop_and_target_same_candle_stop_assumed: "حد سود و ضرر در یک کندل لمس شدند؛ طبق قاعده محافظه‌کارانه حد ضرر ثبت شد",
    entry_stop_and_target_same_candle_stop_assumed: "ورود، حد سود و حد ضرر در یک کندل؛ حد ضرر مبنا قرار گرفت",
    entry_and_stop_same_candle: "ورود و حد ضرر در یک کندل لمس شدند",
    entry_and_target_same_candle: "ورود و حد سود در یک کندل لمس شدند",
    entry_trigger_crossed_before_signal_issue: "قیمت پیش از صدور سیگنال از نقطه ورود عبور کرده بود",
    confluence_lost_before_issue: "هم‌جهتی تایم‌فریم‌ها پیش از صدور از بین رفت",
  };
  if (change?.kind === "ISSUED") {
    return "📣 سیگنال جدید ADNANI FUTURES | KuCoin\n" + setup + evidence +
      "\nوضعیت: 🟡 منتظر ورود\nتا زمان لمس Enter، معامله فرضی آغاز نشده است. هیچ سفارش واقعی یا خودکاری اجرا نمی‌شود.";
  }
  if (change?.kind === "STARTED") {
    return "🟢 ورود فرضی فعال شد | KuCoin\n" + setup +
      "\nوضعیت: در حال پایش معامله فرضی. سطوح اولیه سیگنال ثابت می‌مانند.";
  }
  if (/^TP[1-4]$/.test(change?.kind || "")) {
    return "💰 " + signal.symbol + " | هدف " + change.kind.slice(2) + " محقق شد (Paper Trade)\\n" +
      direction + "\\nبرداشت فرضی: ۲۵٪ از حجم اولیه\\nباقی‌مانده: " +
      Math.round((change.result?.remainingFraction ?? 0) * 100) + "%\\nحد محافظتی فعلی: " +
      (change.result?.currentStop ?? "—") + "\\nسود تحقق‌یافته: " +
      (change.result?.realizedR ?? 0) + "R\\nاقدام: بخشی از سود ثبت شد؛ ادامه معامله با حد محافظتی پایش می‌شود.";
  }
  if (change?.kind === "EXIT_WARNING") {
    return "⚠️ هشدار مدیریت معامله " + signal.symbol + " | Paper Trade\\n" + direction +
      "\\nعلت: " + (change.result?.reason || "تغییر شرایط بازار") +
      "\\nباقی‌مانده: " + Math.round((change.result?.remainingFraction ?? 0) * 100) +
      "%\\nحد محافظتی: " + (change.result?.currentStop ?? "—") +
      "\\nپیشنهاد سامانه: بررسی خروج یا محافظت از باقیمانده؛ سفارش واقعی اجرا نشده است.";
  }
  if (change?.kind === "TP4_EXIT" || change?.kind === "STOP_EXIT") {
    return "🏁 پایان معامله فرضی " + signal.symbol + "\\n" + direction +
      "\\nعلت: " + (change.result?.reason || change.kind) +
      "\\nسود/زیان تحقق‌یافته: " + (change.result?.realizedR ?? "—") +
      "R\\nحجم باقی‌مانده: 0%\\nهیچ سفارش واقعی ارسال نشده است.";
  }
  if (change?.kind === "INVALIDATED") {
    return "⚠️ سیگنال " + (signal.symbol || "") + " بی‌اعتبار شد\n" + direction +
      "\nعلت: " + (reasonLabels[change.result?.reason] || change.result?.reason || "تغییر شرایط بازار") +
      "\nاین سیگنال وارد معامله فرضی نشد.";
  }
  const outcome = change?.kind === "SUCCESS" ? "🎯 حد سود، +2R" :
    change?.kind === "FAILED" ? "🛑 حد ضرر، -1R" : "⚠️ بی‌اعتبار/خنثی";
  return "🏁 پایان سیگنال " + (signal.symbol || "") + "\n" + direction +
    "\nEnter: " + (signal.entry_price ?? "—") +
    "\nStop: " + (signal.stop_loss ?? "—") +
    "\nTake: " + (signal.take_profit_1 ?? "—") +
    "\nنتیجه: " + outcome +
    "\nعلت: " + (reasonLabels[change.result?.reason] || change.result?.reason || "پایان چرخه");
}

function finitePositive(value) {
  const number = Number(value);
  return Number.isFinite(number) && number > 0 ? number : null;
}

export function analyzeStructure(candles, intervalMinutes = 15) {
  if (!Array.isArray(candles) || candles.length < 30) {
    throw new Error("At least 30 completed candles are required");
  }
  const rows = candles.map((c) => ({
    timestamp: Number(c.timestamp),
    high: finitePositive(c.high),
    low: finitePositive(c.low),
    close: finitePositive(c.close),
  }));
  for (let i = 0; i < rows.length; i += 1) {
    const row = rows[i];
    if (!Number.isFinite(row.timestamp) || !row.high || !row.low || !row.close ||
        row.high < Math.max(row.low, row.close) || row.low > Math.min(row.high, row.close)) {
      throw new Error("Malformed candle data");
    }
    if (i && (row.timestamp <= rows[i - 1].timestamp ||
        row.timestamp - rows[i - 1].timestamp > 1.5 * intervalMinutes * 60_000)) {
      throw new Error("Unordered or discontinuous candle history");
    }
  }

  const highs = [];
  const lows = [];
  for (let i = 2; i < rows.length - 2; i += 1) {
    const high = rows[i].high;
    const low = rows[i].low;
    if ([rows[i - 2], rows[i - 1], rows[i + 1], rows[i + 2]].every((r) => high > r.high)) {
      highs.push({ index: i, price: high });
    }
    if ([rows[i - 2], rows[i - 1], rows[i + 1], rows[i + 2]].every((r) => low < r.low)) {
      lows.push({ index: i, price: low });
    }
  }
  const lastTwoHighs = highs.slice(-2);
  const lastTwoLows = lows.slice(-2);
  if (lastTwoHighs.length < 2 || lastTwoLows.length < 2) {
    return { trend: "MIXED", close: rows.at(-1).close, swingHigh: null, swingLow: null };
  }
  const bullish = lastTwoHighs[1].price > lastTwoHighs[0].price &&
    lastTwoLows[1].price > lastTwoLows[0].price;
  const bearish = lastTwoHighs[1].price < lastTwoHighs[0].price &&
    lastTwoLows[1].price < lastTwoLows[0].price;
  return {
    trend: bullish ? "BULLISH" : bearish ? "BEARISH" : "MIXED",
    close: rows.at(-1).close,
    lastHigh: rows.at(-1).high,
    lastLow: rows.at(-1).low,
    swingHigh: lastTwoHighs[1].price,
    swingLow: lastTwoLows[1].price,
  };
}

async function kucoin(path, params = {}) {
  const url = new URL(KUCOIN + path);
  for (const [key, value] of Object.entries(params)) url.searchParams.set(key, String(value));
  const delays = [1_000, 2_000, 4_000];
  for (let attempt = 0; attempt <= delays.length; attempt += 1) {
    const response = await fetch(url, { signal: AbortSignal.timeout(12000) });
    if (!response.ok) {
      const bodyText = await response.text();
      let details = {};
      try { details = JSON.parse(bodyText); } catch { details = {}; }
      const retryable = response.status === 429 || response.status >= 500;
      if (retryable && attempt < delays.length) {
        const resetMs = Number(response.headers.get("gw-ratelimit-reset"));
        const retryAfter = Number(response.headers.get("retry-after"));
        const serverDelay = Number.isFinite(retryAfter) && retryAfter > 0
          ? retryAfter * 1000
          : Number.isFinite(resetMs) && resetMs > 0 ? resetMs + 250 : 0;
        const delay = Math.min(15_000, Math.max(delays[attempt], serverDelay));
        await new Promise((resolve) => setTimeout(resolve, delay));
        continue;
      }
      throw new Error(`KuCoin HTTP ${response.status} at ${path} (code ${details.code || "unknown"}): ${String(details.msg || details.message || bodyText).slice(0, 180)}`);
    }
    const payload = await response.json();
    if (payload?.code !== "200000") {
      throw new Error(`KuCoin API ${path} returned code ${payload?.code || "unknown"}`);
    }
    return payload.data;
  }
  throw new Error(`KuCoin request exhausted retries at ${path}`);
}

async function candles(symbol, timeframe) {
  const now = Date.now();
  const intervalMs = timeframe.minutes * 60_000;
  const end = Math.floor(now / intervalMs) * intervalMs;
  const start = end - intervalMs * 90;
  const data = await kucoin("/api/v1/kline/query", {
    symbol,
    granularity: timeframe.granularity,
    from: start,
    to: end - 1,
  });
  if (!Array.isArray(data) || data.length < 30) throw new Error("Insufficient candle history");
  const parsed = data.map((r) => {
    if (!Array.isArray(r) || r.length < 6) throw new Error("Malformed candle row");
    let timestamp = Number(r[0]);
    if (timestamp < 100_000_000_000) timestamp *= 1000;
    const row = { timestamp, open: Number(r[1]), high: Number(r[2]), low: Number(r[3]), close: Number(r[4]), volume: Number(r[5]) };
    if (!Number.isFinite(row.timestamp) || ![row.open, row.high, row.low, row.close].every((v) => Number.isFinite(v) && v > 0) ||
        row.high < Math.max(row.open, row.close, row.low) || row.low > Math.min(row.open, row.close, row.high) ||
        !Number.isFinite(row.volume) || row.volume < 0) {
      throw new Error("Invalid KuCoin candle values");
    }
    return row;
  }).filter((r) => r.timestamp + intervalMs <= now)
    .sort((a, b) => a.timestamp - b.timestamp);
  const unique = [];
  for (const row of parsed) {
    if (unique.length && row.timestamp === unique.at(-1).timestamp) {
      if (JSON.stringify(row) !== JSON.stringify(unique.at(-1))) throw new Error("Conflicting duplicate candles");
      continue;
    }
    unique.push(row);
  }
  if (unique.length < 30) throw new Error("Insufficient completed candles");
  validateCandleFreshness(unique, timeframe.minutes, now);
  for (let i = 1; i < unique.length; i += 1) {
    if (unique[i].timestamp - unique[i - 1].timestamp > intervalMs * 1.5) {
      throw new Error("Candle history contains gaps");
    }
  }
  return unique.slice(-80);
}

export function buildSignalSetup(item, leverage = 3) {
  if (!item || !["WATCH_LONG","WATCH_SHORT"].includes(item.status)) return null;
  const entry = item.status === "WATCH_LONG"
    ? Number(item.swingHigh) * 1.001
    : Number(item.swingLow) * 0.999;
  const stop = item.status === "WATCH_LONG" ? Number(item.swingLow) : Number(item.swingHigh);
  const risk = Math.abs(entry - stop);
  const riskPct = risk / entry * 100;
  if (![entry,stop,risk,riskPct].every(Number.isFinite) || entry <= 0 || stop <= 0 ||
      risk <= 0 || riskPct < 0.15 || riskPct > 4) return null;
  const direction = item.status === "WATCH_LONG" ? "LONG" : "SHORT";
  const target = direction === "LONG" ? entry + 2 * risk : entry - 2 * risk;
  if (target <= 0) return null;
  const safeLeverage = Math.min(20, Math.max(1, Number.isFinite(Number(leverage)) ? Number(leverage) : 3));
  return { direction, entry, stop, target, risk, riskPct, leverage: safeLeverage };
}

export function evaluateSignalTransition(signal, candle, market = {}) {
  const high = Number(candle?.high), low = Number(candle?.low);
  if (!Number.isFinite(high) || !Number.isFinite(low) || high < low) return { status: signal.status };
  const long = signal.direction === "LONG";
  if (signal.status === "PENDING") {
    const entered = long ? high >= signal.entry_price : low <= signal.entry_price;
    if (!entered) {
      const expected = long ? "WATCH_LONG" : "WATCH_SHORT";
      if (market.status && market.status !== expected) {
        return { status: "FINISHED", outcome: "NEUTRAL", realizedR: null, exitPrice: null, reason: "invalidated_before_entry" };
      }
      return { status: "PENDING" };
    }
    const stopHit = long ? low <= signal.stop_loss : high >= signal.stop_loss;
    const targetHit = long ? high >= signal.take_profit_1 : low <= signal.take_profit_1;
    if (stopHit) return { status: "FINISHED", outcome: "FAILED", realizedR: -1, exitPrice: signal.stop_loss, reason: targetHit ? "entry_stop_and_target_same_candle_stop_assumed" : "entry_and_stop_same_candle" };
    if (targetHit) return { status: "FINISHED", outcome: "SUCCESS", realizedR: 2, exitPrice: signal.take_profit_1, reason: "entry_and_target_same_candle" };
    return { status: "STARTED", started: true };
  }
  if (signal.status === "STARTED") {
    const stopHit = long ? low <= signal.stop_loss : high >= signal.stop_loss;
    const targetHit = long ? high >= signal.take_profit_1 : low <= signal.take_profit_1;
    if (stopHit) return { status: "FINISHED", outcome: "FAILED", realizedR: -1, exitPrice: signal.stop_loss, reason: targetHit ? "stop_and_target_same_candle_stop_assumed" : "stop_loss_hit" };
    if (targetHit) return { status: "FINISHED", outcome: "SUCCESS", realizedR: 2, exitPrice: signal.take_profit_1, reason: "take_profit_1_hit" };
    const opposite = long ? "WATCH_SHORT" : "WATCH_LONG";
    const trends = market.trends || {};
    const confirmedReversal = trends["1h"] === (long ? "BEARISH" : "BULLISH") &&
      trends["15m"] === (long ? "BEARISH" : "BULLISH");
    if (market.status === opposite || confirmedReversal) {
      return { status: "FINISHED", outcome: "NEUTRAL", realizedR: null, exitPrice: Number(candle?.close) || null, reason: "market_reversal_after_entry" };
    }
    if (market.status && market.status !== (long ? "WATCH_LONG" : "WATCH_SHORT") && market.status !== "NO_CONFLUENCE") {
      return { status: "FINISHED", outcome: "NEUTRAL", realizedR: null, exitPrice: Number(candle?.close) || null, reason: "market_structure_invalidated_after_entry" };
    }
  }
  return { status: signal.status };
}

export function validateCandleFreshness(rows, intervalMinutes, now = Date.now()) {
  if (!Array.isArray(rows) || !rows.length) throw new Error("Empty candle history");
  const latest = Number(rows.at(-1)?.timestamp);
  if (!Number.isFinite(latest) || latest > now + 5_000 ||
      now - latest > intervalMinutes * 60_000 * 2) {
    throw new Error("Stale or future candle history");
  }
  return rows;
}

function isEligibleContract(contract) {
  const turnover = Number(contract?.turnoverOf24h);
  return Boolean(
    contract && typeof contract.symbol === "string" &&
    /^[A-Z0-9]+USDTM$/.test(contract.symbol) &&
    contract.quoteCurrency === "USDT" &&
    contract.settleCurrency === "USDT" &&
    (contract.status ?? "Open") === "Open" &&
    Number.isFinite(turnover) && turnover > 0
  );
}

export function selectContracts(contracts, limit = 100) {
  if (!Array.isArray(contracts)) throw new Error("Malformed active-contract response");
  const eligible = contracts.filter(isEligibleContract).sort((a, b) =>
    Number(b.turnoverOf24h) - Number(a.turnoverOf24h) ||
    a.symbol.localeCompare(b.symbol)
  );
  if (eligible.length < 100) {
    throw new Error(`KuCoin returned ${eligible.length} eligible liquid USDT-M contracts; minimum is 100`);
  }
  const requested = Number(limit);
  const safeLimit = Math.min(300, Math.max(100, Number.isInteger(requested) ? requested : 100));
  return eligible.slice(0, safeLimit);
}

export function selectContractBatch(universe, offset = 0, batchSize = 12, skipSymbols = []) {
  if (!Array.isArray(universe) || universe.length === 0) return { items: [], offset: 0, nextOffset: 0, examined: 0 };
  const requested=Number(batchSize);
  const size=Math.min(12,Math.max(0,Number.isFinite(requested)?Math.floor(requested):12),universe.length);
  const start=((Math.floor(Number(offset)||0)%universe.length)+universe.length)%universe.length;
  const skip=new Set(Array.from(skipSymbols,String));
  const items=[];
  let examined=0;
  while(examined<universe.length&&items.length<size){
    const item=universe[(start+examined)%universe.length];
    examined++;
    const symbol=typeof item==="string"?item:item?.symbol;
    if(!skip.has(String(symbol)))items.push(item);
  }
  return {items,offset:start,nextOffset:(start+examined)%universe.length,examined};
}

const NEWS_CALENDAR_URL = "https://www.financecalendar.com/wp-json/fc/v1/calendar?country=US&impact=high&limit=20";
const NEWS_CALENDAR_CACHE_MS = 8 * 60 * 60 * 1000;

async function getNewsRiskState(env) {
  const nowMs=Date.now();
  const nowIso=new Date(nowMs).toISOString();
  const manual=await env.DB.prepare("SELECT state,source,expires_at FROM news_risk_state WHERE id=1").first();
  const manualExpiry=Date.parse(manual?.expires_at||"");
  const manualActive=manual?.source==="ADMIN_MANUAL"&&Number.isFinite(manualExpiry)&&manualExpiry>nowMs;
  if(manualActive&&["HIGH","CRITICAL","UNKNOWN"].includes(manual.state))return manual.state;

  let cache=await env.DB.prepare("SELECT events_json,status,fetched_at,expires_at FROM news_risk_cache WHERE id=1").first();
  let events=null;
  const cacheFresh=!!cache&&Date.parse(cache.expires_at||"")>nowMs;
  if(cacheFresh&&cache.status==="ERROR"){
    const stateRow=await env.DB.prepare("SELECT state,source,expires_at FROM news_risk_state WHERE id=1").first();
    if(stateRow?.state!=="UNKNOWN"||stateRow?.source!=="FINANCE_CALENDAR_ERROR"||stateRow?.expires_at!==cache.expires_at){
      await env.DB.prepare("INSERT INTO news_risk_state (id,state,source,checked_at,expires_at,updated_by,updated_at) VALUES (1,'UNKNOWN','FINANCE_CALENDAR_ERROR',?,?,NULL,?) ON CONFLICT(id) DO UPDATE SET state='UNKNOWN',source='FINANCE_CALENDAR_ERROR',checked_at=excluded.checked_at,expires_at=excluded.expires_at,updated_by=NULL,updated_at=excluded.updated_at")
        .bind(cache.fetched_at,cache.expires_at,nowIso).run();
    }
    return "UNKNOWN";
  }
  if(cacheFresh&&cache.status==="OK"){
    try{events=JSON.parse(cache.events_json||"[]");if(!Array.isArray(events))events=null;}
    catch{events=null;}
  }
  if(!cacheFresh){
    if(!env.FINANCE_CALENDAR_API_KEY)return manualActive&&manual.state==="LOW"?"LOW":"UNKNOWN";
    const expiresAt=new Date(nowMs+NEWS_CALENDAR_CACHE_MS).toISOString();
    try{
      const response=await fetch(NEWS_CALENDAR_URL,{
        headers:{"X-API-Key":env.FINANCE_CALENDAR_API_KEY},
        signal:AbortSignal.timeout(8_000),
      });
      if(!response.ok)throw new Error("calendar_http_"+response.status);
      const payload=await response.json();
      events=parseEconomicCalendar(payload);
      await env.DB.prepare("INSERT INTO news_risk_cache (id,events_json,status,fetched_at,expires_at,last_error,updated_at) VALUES (1,?,'OK',?,?,NULL,?) ON CONFLICT(id) DO UPDATE SET events_json=excluded.events_json,status='OK',fetched_at=excluded.fetched_at,expires_at=excluded.expires_at,last_error=NULL,updated_at=excluded.updated_at")
        .bind(JSON.stringify(events),nowIso,expiresAt,nowIso).run();
      cache={events_json:JSON.stringify(events),status:"OK",fetched_at:nowIso,expires_at:expiresAt};
    }catch(error){
      await env.DB.prepare("INSERT INTO news_risk_cache (id,events_json,status,fetched_at,expires_at,last_error,updated_at) VALUES (1,'[]','ERROR',?,?,?,?) ON CONFLICT(id) DO UPDATE SET events_json='[]',status='ERROR',fetched_at=excluded.fetched_at,expires_at=excluded.expires_at,last_error=excluded.last_error,updated_at=excluded.updated_at")
        .bind(nowIso,expiresAt,String(error?.message||"calendar_fetch_failed").slice(0,160),nowIso).run();
      await env.DB.prepare("INSERT INTO news_risk_state (id,state,source,checked_at,expires_at,updated_by,updated_at) VALUES (1,'UNKNOWN','FINANCE_CALENDAR_ERROR',?,?,NULL,?) ON CONFLICT(id) DO UPDATE SET state='UNKNOWN',source='FINANCE_CALENDAR_ERROR',checked_at=excluded.checked_at,expires_at=excluded.expires_at,updated_by=NULL,updated_at=excluded.updated_at")
        .bind(nowIso,expiresAt,nowIso).run();
      console.error("Economic calendar refresh failed");
      return "UNKNOWN";
    }
  }
  const risk=evaluateNewsRisk(events,nowMs,30);
  const stateRow=await env.DB.prepare("SELECT state,source FROM news_risk_state WHERE id=1").first();
  const manualExpired=manual?.source==="ADMIN_MANUAL"&&(!Number.isFinite(manualExpiry)||manualExpiry<=nowMs);
  const automaticRiskOverridesManualLow=manualActive&&manual.state==="LOW"&&risk.risk!=="LOW";
  if((stateRow?.source!=="ADMIN_MANUAL"||manualExpired||automaticRiskOverridesManualLow)&&(stateRow?.state!==risk.risk||stateRow?.source!=="FINANCE_CALENDAR")){
    await env.DB.prepare("INSERT INTO news_risk_state (id,state,source,checked_at,expires_at,updated_by,updated_at) VALUES (1,?,'FINANCE_CALENDAR',?,?,NULL,?) ON CONFLICT(id) DO UPDATE SET state=excluded.state,source='FINANCE_CALENDAR',checked_at=excluded.checked_at,expires_at=excluded.expires_at,updated_by=NULL,updated_at=excluded.updated_at")
      .bind(risk.risk,cache.fetched_at,cache.expires_at,nowIso).run();
  }
  return risk.risk;
}

async function scanMarket(env = {}, offset = 0) {
  const contracts = await kucoin("/api/v1/contracts/active");
  const eligibleCount = contracts.filter(isEligibleContract).length;
  const configuredLimit = Number(env.SCAN_UNIVERSE_LIMIT || 100);
  const universe = selectContracts(contracts, Number.isFinite(configuredLimit) ? configuredLimit : 100);
  if (universe.length < 100) throw new Error("KuCoin returned fewer than 100 eligible liquid USDT-M contracts");
  const newsRisk = await getNewsRiskState(env);
  const recentStrategyTrades = await env.DB.prepare(
    "SELECT realized_r FROM signal_events WHERE status='FINISHED' AND realized_r IS NOT NULL AND strategy_version='quant-structure-breakout-2R-v3' ORDER BY finished_at DESC,id DESC LIMIT 30"
  ).all();
  const strategyHealth = evaluateStrategyHealth((recentStrategyTrades.results||[]).map(row=>row.realized_r));
  if(strategyHealth.state==="PAUSED"||strategyHealth.state==="DEGRADED"){
    await setOperationalAlert(env,"strategy_health",true,
      strategyHealth.state==="PAUSED"
        ? "🚨 مدار محافظ ADNANI: عملکرد ۳۰ نتیجه اخیر استراتژی ضعیف شده و صدور سیگنال جدید متوقف است. سیگنال‌های فعال همچنان پایش می‌شوند."
        : "⚠️ هشدار عملکرد ADNANI: عملکرد ۳۰ نتیجه اخیر افت کرده و آستانه کیفیت سیگنال‌ها افزایش یافته است.");
  }else{
    await setOperationalAlert(env,"strategy_health",false,"✅ وضعیت عملکرد استراتژی از حالت هشدار خارج شد.");
  }
  const activeRows=await env.DB.prepare(
    "SELECT DISTINCT symbol,direction FROM signal_events WHERE status IN ('MONITORING','PENDING','STARTED') ORDER BY symbol ASC LIMIT 4"
  ).all();
  const activeSymbols=(activeRows.results||[]).map(row=>String(row.symbol));
  const activeSet=new Set(activeSymbols);
  const activeContracts=activeSymbols.map(symbol=>contracts.find(c=>c.symbol===symbol)).filter(Boolean);
  const configuredBatch=Number(env.SCAN_BATCH_SIZE||12);
  const batchSize=Math.min(12,Math.max(8,Number.isFinite(configuredBatch)?Math.floor(configuredBatch):12));
  const batch=selectContractBatch(universe,offset,Math.max(0,batchSize-activeContracts.length),activeSet);
  const selected=[...activeContracts,...batch.items];
  const results = new Array(selected.length);
  let cursor = 0;
  const configuredConcurrency = Number(env.SCAN_CONCURRENCY || 4);
  const concurrency = Math.min(4, Math.max(1, Number.isFinite(configuredConcurrency) ? Math.floor(configuredConcurrency) : 4));
  const seriesBySymbol = new Map();
  let orderBookBudget = 0;
  const workers = Array.from({ length: Math.min(concurrency, selected.length) }, async () => {
    while (true) {
      const index = cursor++;
      if (index >= selected.length) return;
      const contract = selected[index];
      try {
        const candleSeries = {};
        const structures = [];
        for (const tf of TIMEFRAMES) {
          candleSeries[tf.key] = await candles(contract.symbol, tf);
          structures.push(analyzeStructure(candleSeries[tf.key], tf.minutes));
        }
        seriesBySymbol.set(contract.symbol, candleSeries["1h"]);
        const trends = structures.map((s) => s.trend);
        const aligned = trends.every((v) => v === "BULLISH") ? "WATCH_LONG" :
          trends.every((v) => v === "BEARISH") ? "WATCH_SHORT" : "NO_CONFLUENCE";
        const regime = classifyMarketRegime(candleSeries["15m"]);
        const independentVote = independentTrendVote(candleSeries["1h"]);
        const falseBreakout = detectFalseBreakout(candleSeries["15m"]);
        const volume = relativeVolume(candleSeries["15m"]);
        let orderBook = { valid: false, spreadPct: null, reason: "not_requested_by_candidate_budget" };
        if (aligned !== "NO_CONFLUENCE" && !activeSet.has(contract.symbol) &&
            independentVote.direction === (aligned === "WATCH_LONG" ? "LONG" : "SHORT") &&
            regime.regime !== "HIGH_VOLATILITY" && !falseBreakout.detected &&
            orderBookBudget < 4) {
          orderBookBudget += 1;
          try {
            const snapshot = await kucoin("/api/v1/level2/depth20", { symbol: contract.symbol });
            orderBook = calculateOrderBookSpread(snapshot);
          } catch (error) {
            orderBook = { valid: false, spreadPct: null, reason: "order_book_unavailable" };
          }
        }
        const direction = aligned === "WATCH_LONG" ? "LONG" : aligned === "WATCH_SHORT" ? "SHORT" : null;
        const quality = scoreSignalQuality({
          direction,
          trends: Object.fromEntries(TIMEFRAMES.map((tf, i) => [tf.key, trends[i]])),
          independentVote,
          regime,
          falseBreakout,
          relativeVolume: volume,
          turnover24h: Number(contract.turnoverOf24h),
          spreadPct: orderBook.valid ? orderBook.spreadPct : null,
          riskReward: 2,
          dataAgeSeconds: orderBook.valid ? orderBook.ageSeconds : null,
          newsRisk,
          strategyHealth: strategyHealth.state,
        });
        results[index] = {
          symbol: contract.symbol,
          status: aligned,
          trends: Object.fromEntries(TIMEFRAMES.map((tf, i) => [tf.key, trends[i]])),
          lastPrice: structures[2].close,
          swingHigh: structures[2].swingHigh,
          swingLow: structures[2].swingLow,
          lastHigh: structures[2].lastHigh,
          lastLow: structures[2].lastLow,
          turnover24h: Number(contract.turnoverOf24h),
          marketContext: { regime, independentVote, falseBreakout, relativeVolume: volume, orderBook, newsRisk },
          quality,
        };
      } catch (error) {
        results[index] = { symbol: contract.symbol, status: "DATA_UNAVAILABLE", reason: error.message };
      }
    }
  });
  await Promise.all(workers);
  const acceptedCandidates = [];
  for (const item of results) {
    if (!item || item.status === "DATA_UNAVAILABLE" || !item.marketContext) continue;
    const direction = item.status === "WATCH_LONG" ? "LONG" : item.status === "WATCH_SHORT" ? "SHORT" : null;
    if (!direction) continue;
    let correlationRisk = (activeRows.results || []).length ? "LOW" : "NONE";
    let maxCorrelation = null;
    let correlatedSymbol = null;
    let correlationUnknown = false;
    for (const active of activeRows.results || []) {
      if (active.symbol === item.symbol) continue;
      const activeSeries = seriesBySymbol.get(active.symbol);
      const candidateSeries = seriesBySymbol.get(item.symbol);
      if (!activeSeries || !candidateSeries) { correlationUnknown = true; continue; }
      const comparison = calculateCorrelation(candidateSeries, activeSeries, 30);
      if (!Number.isFinite(comparison.correlation)) { correlationUnknown = true; continue; }
      if (maxCorrelation === null || Math.abs(comparison.correlation) > Math.abs(maxCorrelation)) {
        maxCorrelation = comparison.correlation;
      }
      if (Math.abs(comparison.correlation) >= 0.8 && active.direction === direction) {
        correlationRisk = "HIGH";
        correlatedSymbol = active.symbol;
      }
    }
    for (const accepted of acceptedCandidates) {
      const comparison = calculateCorrelation(seriesBySymbol.get(item.symbol), seriesBySymbol.get(accepted.symbol), 30);
      if (!Number.isFinite(comparison.correlation)) { correlationUnknown = true; continue; }
      if (maxCorrelation === null || Math.abs(comparison.correlation) > Math.abs(maxCorrelation)) {
        maxCorrelation = comparison.correlation;
      }
      if (Math.abs(comparison.correlation) >= 0.8 && accepted.direction === direction) {
        correlationRisk = "HIGH";
        correlatedSymbol = accepted.symbol;
      }
    }
    if (correlationRisk !== "HIGH" && correlationUnknown) correlationRisk = "UNKNOWN";
    item.marketContext.correlation = { risk: correlationRisk, maxCorrelation, correlatedSymbol };
    item.quality = scoreSignalQuality({
      direction,
      trends: item.trends,
      independentVote: item.marketContext.independentVote,
      regime: item.marketContext.regime,
      falseBreakout: item.marketContext.falseBreakout,
      relativeVolume: item.marketContext.relativeVolume,
      turnover24h: item.turnover24h,
      spreadPct: item.marketContext.orderBook?.valid ? item.marketContext.orderBook.spreadPct : null,
      riskReward: 2,
      dataAgeSeconds: item.marketContext.orderBook?.valid ? item.marketContext.orderBook.ageSeconds : null,
      newsRisk: item.marketContext.newsRisk,
      correlationRisk,
      strategyHealth: strategyHealth.state,
    });
    if (item.quality.eligible) acceptedCandidates.push({ symbol: item.symbol, direction });
  }
  return { scanned: selected.length, eligibleCount, universeCount: universe.length, batchOffset: batch.offset,
    nextOffset: batch.nextOffset, rotatingCount: batch.items.length, activeSignalCount: activeContracts.length,
    items: results, completedAt: new Date().toISOString() };
}

function adminIds(env) {
  return new Set(String(env.ADMIN_TELEGRAM_IDS || "").split(",").map((v) => v.trim()).filter(Boolean));
}

async function telegram(env, method, payload = {}) {
  if (!env.TELEGRAM_BOT_TOKEN) throw new Error("Telegram bot token is not configured");
  const response = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/${method}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload),
    signal: AbortSignal.timeout(12000),
  });
  const result = await response.json();
  if (!response.ok || !result.ok) throw new Error("Telegram API request failed");
  return result.result;
}

async function sendAdmin(env, message) {
  if (!env.TELEGRAM_BOT_TOKEN) return;
  const admins = await env.DB.prepare(
    "SELECT chat_id FROM bot_admins ORDER BY claimed_at"
  ).all();
  const chats = new Set((admins.results || []).map((row) => String(row.chat_id)));
  if (env.TELEGRAM_CHAT_ID) chats.add(String(env.TELEGRAM_CHAT_ID));
  for (const chatId of chats) {
    await telegram(env, "sendMessage", {
      chat_id: chatId,
      text: message,
      disable_web_page_preview: true,
    });
  }
}

async function setOperationalAlert(env,key,active,message) {
  const row=await env.DB.prepare("SELECT active,first_seen_at,last_notified_at FROM ops_alert_state WHERE alert_key=?").bind(key).first();
  const t=new Date().toISOString();
  if(active){
    let notified=false;
    if(shouldNotifyOperationalAlert(row,Date.now())){
      try{await sendAdmin(env,message);notified=true;}catch(error){console.error("Operational alert delivery failed",key);}
    }
    await env.DB.prepare("INSERT INTO ops_alert_state (alert_key,active,first_seen_at,last_notified_at,resolved_at,updated_at) VALUES (?,1,?,?,NULL,?) ON CONFLICT(alert_key) DO UPDATE SET active=1,first_seen_at=COALESCE(ops_alert_state.first_seen_at,excluded.first_seen_at),last_notified_at=CASE WHEN ?=1 THEN excluded.last_notified_at ELSE ops_alert_state.last_notified_at END,resolved_at=NULL,updated_at=excluded.updated_at")
      .bind(key,row?.first_seen_at||t,notified?t:(row?.last_notified_at||null),t,notified?1:0).run();
    return;
  }
  if(row?.active){
    try{
      await sendAdmin(env,message);
      await env.DB.prepare("UPDATE ops_alert_state SET active=0,resolved_at=?,updated_at=? WHERE alert_key=? AND active=1").bind(t,t,key).run();
    }catch(error){console.error("Operational recovery notification failed",key);}
  }
}

async function ensureTelegramWebhook(env) {
  if (!env.TELEGRAM_BOT_TOKEN || !env.WEBHOOK_SECRET || !env.PUBLIC_BASE_URL) return;
  const base = String(env.PUBLIC_BASE_URL);
  const url = `${base.endsWith("/") ? base.slice(0, -1) : base}/telegram`;
  const info = await telegram(env, "getWebhookInfo");
  if (info.url !== url || !(info.allowed_updates || []).includes("callback_query")) {
    await telegram(env, "setWebhook", {
      url,
      secret_token: env.WEBHOOK_SECRET,
      allowed_updates: ["message", "callback_query"],
      drop_pending_updates: false,
    });
  }
}

async function registeredAdmin(env, senderId) {
  if (adminIds(env).has(senderId)) return true;
  const row = await env.DB.prepare(
    "SELECT 1 AS allowed FROM bot_admins WHERE telegram_user_id = ? LIMIT 1"
  ).bind(senderId).first();
  return Boolean(row);
}

async function persistScan(env, report, status) {
  const insert = await env.DB.prepare(
    "INSERT INTO scan_runs (completed_at, scanned_count, status, eligible_count, universe_count, batch_offset) VALUES (?, ?, ?, ?, ?, ?)"
  ).bind(report.completedAt, report.scanned, status, report.eligibleCount ?? report.scanned, report.universeCount ?? report.scanned, report.batchOffset ?? 0).run();
  const runId = insert.meta.last_row_id;
  if (report.items.length) {
    await env.DB.batch(report.items.map((item) => env.DB.prepare(
      "INSERT INTO scan_items (run_id, symbol, status, trends_json, last_price, turnover_24h, reason, quality_score, quality_json, market_regime, independent_vote, false_breakout, spread_pct, correlation_risk, max_correlation, correlated_symbol) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
    ).bind(runId, item.symbol, item.status, JSON.stringify(item.trends || {}),
      item.lastPrice ?? null, item.turnover24h ?? null, item.reason ?? null,
      item.quality?.score ?? null, JSON.stringify(item.quality || {}),
      item.marketContext?.regime?.regime || "UNKNOWN",
      item.marketContext?.independentVote?.direction || "NEUTRAL",
      item.marketContext?.falseBreakout?.detected ? 1 : 0,
      item.marketContext?.orderBook?.spreadPct ?? null,
      item.marketContext?.correlation?.risk || "UNKNOWN",
      item.marketContext?.correlation?.maxCorrelation ?? null,
      item.marketContext?.correlation?.correlatedSymbol ?? null)));
  }
  await env.DB.prepare(
    "DELETE FROM scan_runs WHERE completed_at < ?"
  ).bind(new Date(Date.now() - 90 * 24 * 60 * 60 * 1000).toISOString()).run();
  return runId;
}

async function updateSignalLedger(env, report, runId) {
  const changes=[];
  if(!report.items.length)return changes;
  const symbols=report.items.map(item=>item.symbol);
  const placeholders=symbols.map(()=>"?").join(",");
  const cooldownSince=new Date(Date.now()-4*60*60_000).toISOString();
  const [activeCountRow,history]=await Promise.all([
    env.DB.prepare("SELECT COUNT(*) AS n FROM signal_events WHERE status IN ('MONITORING','PENDING','STARTED')").first(),
    env.DB.prepare("SELECT * FROM signal_events WHERE symbol IN ("+placeholders+") AND (status IN ('MONITORING','PENDING','STARTED') OR created_at>?) ORDER BY id DESC")
      .bind(...symbols,cooldownSince).all()
  ]);
  let activeCount=Number(activeCountRow?.n||0);
  const activeBySymbol=new Map(),recentBySymbol=new Map();
  for(const row of history.results||[]){
    if(["MONITORING","PENDING","STARTED"].includes(row.status)&&!activeBySymbol.has(row.symbol))activeBySymbol.set(row.symbol,row);
    if(row.created_at>cooldownSince&&!recentBySymbol.has(row.symbol))recentBySymbol.set(row.symbol,row);
  }
  const statements=[];
  for(const item of report.items){
    if(item.status==="DATA_UNAVAILABLE")continue;
    const active=activeBySymbol.get(item.symbol);
    const candle={high:item.lastHigh,low:item.lastLow};
    if(active){
      if(active.status==="MONITORING"){
        if(item.status===(active.direction==="LONG"?"WATCH_LONG":"WATCH_SHORT")){
          const crossedBeforeIssue=active.direction==="LONG"
            ? Number(item.lastHigh)>=Number(active.entry_price)
            : Number(item.lastLow)<=Number(active.entry_price);
          if(crossedBeforeIssue){
            statements.push(env.DB.prepare("UPDATE signal_events SET status='FINISHED',outcome='NEUTRAL',reason='entry_trigger_crossed_before_signal_issue',finished_at=?,updated_at=? WHERE id=? AND status='MONITORING'")
              .bind(report.completedAt,report.completedAt,active.id));
            statements.push(env.DB.prepare(
              "INSERT INTO signal_event_audit (signal_id,event_type,status_before,status_after,occurred_at,source_scan_id,observed_high,observed_low,entry_price_snapshot,stop_loss_snapshot,take_profit_snapshot,outcome,reason,evidence_json) SELECT id,'INVALIDATED_BEFORE_ISSUE','MONITORING',status,?,?,?,?,?,?,?,?,?,? FROM signal_events WHERE id=? AND status='FINISHED'"
            ).bind(report.completedAt,runId,candle.high,candle.low,active.entry_price,active.stop_loss,active.take_profit_1,"NEUTRAL","entry_trigger_crossed_before_signal_issue",JSON.stringify({symbol:item.symbol}),active.id));
            activeCount=Math.max(0,activeCount-1);
          }else{
            statements.push(env.DB.prepare("UPDATE signal_events SET status='PENDING',source_scan_id=?,updated_at=? WHERE id=? AND status='MONITORING'")
              .bind(runId,report.completedAt,active.id));
            statements.push(env.DB.prepare(
              "INSERT INTO signal_event_audit (signal_id,event_type,status_before,status_after,occurred_at,source_scan_id,observed_high,observed_low,entry_price_snapshot,stop_loss_snapshot,take_profit_snapshot,reason,evidence_json) SELECT id,'SIGNAL_PUBLISHED','MONITORING',status,?,?,?,?,?,?,?,?,? FROM signal_events WHERE id=? AND status='PENDING'"
            ).bind(report.completedAt,runId,candle.high,candle.low,active.entry_price,active.stop_loss,active.take_profit_1,active.reason,JSON.stringify({symbol:item.symbol}),active.id));
            changes.push({kind:"ISSUED",signal:{...active,status:"PENDING"}});
          }
        }else{
          statements.push(env.DB.prepare("UPDATE signal_events SET status='FINISHED',outcome='NEUTRAL',reason='confluence_lost_before_issue',finished_at=?,updated_at=? WHERE id=? AND status='MONITORING'")
            .bind(report.completedAt,report.completedAt,active.id));
          statements.push(env.DB.prepare(
            "INSERT INTO signal_event_audit (signal_id,event_type,status_before,status_after,occurred_at,source_scan_id,observed_high,observed_low,entry_price_snapshot,stop_loss_snapshot,take_profit_snapshot,outcome,reason,evidence_json) SELECT id,'INVALIDATED_BEFORE_ISSUE','MONITORING',status,?,?,?,?,?,?,?,?,?,? FROM signal_events WHERE id=? AND status='FINISHED'"
          ).bind(report.completedAt,runId,candle.high,candle.low,active.entry_price,active.stop_loss,active.take_profit_1,"NEUTRAL","confluence_lost_before_issue",JSON.stringify({symbol:item.symbol}),active.id));
          activeCount=Math.max(0,activeCount-1);
        }
      }else if(active.status==="PENDING"||active.status==="STARTED"){
        if(active.status==="PENDING"){
          const transition=evaluateSignalTransition(active,candle,item);
          if(transition.status==="STARTED"){
            const state=createTradeManagementState(active);
            state.lastCandleAt=Date.parse(report.completedAt);
            statements.push(env.DB.prepare("UPDATE signal_events SET status='STARTED',started_at=?,source_scan_id=?,updated_at=? WHERE id=? AND status='PENDING'")
              .bind(report.completedAt,runId,report.completedAt,active.id));
            statements.push(env.DB.prepare(
              "INSERT INTO signal_event_audit (signal_id,event_type,status_before,status_after,occurred_at,source_scan_id,observed_high,observed_low,entry_price_snapshot,stop_loss_snapshot,take_profit_snapshot,reason,evidence_json) SELECT id,'ENTRY_TRIGGERED','PENDING',status,?,?,?,?,?,?,?,?,? FROM signal_events WHERE id=? AND status='STARTED'"
            ).bind(report.completedAt,runId,candle.high,candle.low,active.entry_price,active.stop_loss,active.take_profit_1,"entry_trigger_touched",JSON.stringify({symbol:item.symbol,managementPolicy:state.version}),active.id));
            statements.push(env.DB.prepare(
              "INSERT OR IGNORE INTO signal_trade_management (signal_id,policy_version,targets_json,hit_flags_json,current_stop,remaining_fraction,realized_r,last_candle_at,exit_warning_active,updated_at) VALUES (?,?,?,?,?,1,0,?,0,?)"
            ).bind(active.id,state.version,JSON.stringify(state.targets),JSON.stringify(state.hit),state.currentStop,state.lastCandleAt,report.completedAt));
            changes.push({kind:"STARTED",signal:active});
          }else if(transition.status==="FINISHED"){
            statements.push(env.DB.prepare("UPDATE signal_events SET status='FINISHED',outcome=?,exit_price=?,realized_r=?,reason=?,finished_at=?,updated_at=? WHERE id=? AND status='PENDING'")
              .bind(transition.outcome,transition.exitPrice,transition.realizedR,transition.reason,report.completedAt,report.completedAt,active.id));
            statements.push(env.DB.prepare(
              "INSERT INTO signal_event_audit (signal_id,event_type,status_before,status_after,occurred_at,source_scan_id,observed_high,observed_low,entry_price_snapshot,stop_loss_snapshot,take_profit_snapshot,exit_price,realized_r,outcome,reason,evidence_json) SELECT id,'EXITED','PENDING',status,?,?,?,?,?,?,?,?,?,?,?,? FROM signal_events WHERE id=? AND status='FINISHED'"
            ).bind(report.completedAt,runId,candle.high,candle.low,active.entry_price,active.stop_loss,active.take_profit_1,transition.exitPrice,transition.realizedR,transition.outcome,transition.reason,JSON.stringify({symbol:item.symbol}),active.id));
            activeCount=Math.max(0,activeCount-1);
            changes.push({kind:transition.outcome==="NEUTRAL"?"INVALIDATED":transition.outcome,signal:active,result:transition});
          }
        }else{
          let stored=await env.DB.prepare("SELECT * FROM signal_trade_management WHERE signal_id=?").bind(active.id).first();
          if(!stored){
            const initial=createTradeManagementState(active);
            initial.lastCandleAt=Date.parse(report.completedAt);
            await env.DB.prepare(
              "INSERT OR IGNORE INTO signal_trade_management (signal_id,policy_version,targets_json,hit_flags_json,current_stop,remaining_fraction,realized_r,last_candle_at,exit_warning_active,updated_at) VALUES (?,?,?,?,?,1,0,?,0,?)"
            ).bind(active.id,initial.version,JSON.stringify(initial.targets),JSON.stringify(initial.hit),initial.currentStop,initial.lastCandleAt,report.completedAt).run();
            continue;
          }
          const state={
            version:stored.policy_version,direction:active.direction,entry:Number(active.entry_price),
            initialStop:Number(active.stop_loss),currentStop:Number(stored.current_stop),
            risk:Math.abs(Number(active.entry_price)-Number(active.stop_loss)),
            targets:JSON.parse(stored.targets_json),hit:JSON.parse(stored.hit_flags_json),
            remainingFraction:Number(stored.remaining_fraction),realizedR:Number(stored.realized_r),
            lastCandleAt:stored.last_candle_at===null?null:Number(stored.last_candle_at),
            exitWarningActive:Number(stored.exit_warning_active)===1
          };
          const management=evaluateTradeManagement(state,{
            high:candle.high,low:candle.low,close:item.lastPrice,timestamp:Date.parse(report.completedAt)
          },{trends:item.trends||{},structuralStop:item.structuralStop});
          if(management.action==="NOOP")continue;
          const next=management.state;
          await env.DB.prepare(
            "UPDATE signal_trade_management SET targets_json=?,hit_flags_json=?,current_stop=?,remaining_fraction=?,realized_r=?,last_candle_at=?,exit_warning_active=?,updated_at=? WHERE signal_id=?"
          ).bind(JSON.stringify(next.targets),JSON.stringify(next.hit),next.currentStop,next.remainingFraction,next.realizedR,next.lastCandleAt,next.exitWarningActive?1:0,report.completedAt,active.id).run();
          const shouldNotify=["TP1","TP2","TP3","TP4_EXIT","STOP_EXIT"].includes(management.action) ||
            (management.action==="EXIT_WARNING" && !state.exitWarningActive);
          if(shouldNotify){
            const eventKey=management.action+":"+String(Date.parse(report.completedAt));
            const inserted=await env.DB.prepare(
              "INSERT OR IGNORE INTO signal_management_events (signal_id,event_key,event_type,candle_at,price,current_stop,remaining_fraction,realized_r,reason,details_json,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)"
            ).bind(active.id,eventKey,management.action,Date.parse(report.completedAt),item.lastPrice??null,next.currentStop,next.remainingFraction,next.realizedR,management.reason||management.action,JSON.stringify({recommendation:management.recommendation,target:management.target,partialFraction:management.partialFraction}),report.completedAt).run();
            if(Number(inserted.meta?.changes||0)>0){
              changes.push({kind:management.action==="TP4_EXIT"?"TP4_EXIT":management.action,signal:active,result:management});
            }
          }
          if(management.action==="TP4_EXIT"||management.action==="STOP_EXIT"){
            const outcome=next.realizedR>0?"SUCCESS":next.realizedR<0?"FAILED":"NEUTRAL";
            statements.push(env.DB.prepare(
              "UPDATE signal_events SET status='FINISHED',outcome=?,exit_price=?,realized_r=?,reason=?,finished_at=?,updated_at=? WHERE id=? AND status='STARTED'"
            ).bind(outcome,management.exitPrice??item.lastPrice??null,next.realizedR,management.reason||management.action,report.completedAt,report.completedAt,active.id));
            statements.push(env.DB.prepare(
              "INSERT INTO signal_event_audit (signal_id,event_type,status_before,status_after,occurred_at,source_scan_id,observed_high,observed_low,entry_price_snapshot,stop_loss_snapshot,take_profit_snapshot,exit_price,realized_r,outcome,reason,evidence_json) SELECT id,'EXITED','STARTED',status,?,?,?,?,?,?,?,?,?,?,?,? FROM signal_events WHERE id=? AND status='FINISHED'"
            ).bind(report.completedAt,runId,candle.high,candle.low,active.entry_price,active.stop_loss,active.take_profit_1,management.exitPrice??item.lastPrice??null,next.realizedR,outcome,management.reason||management.action,JSON.stringify({managementPolicy:next.version}),active.id));
            activeCount=Math.max(0,activeCount-1);
          }
          if(statements.length)await env.DB.batch(statements.splice(0));
        }
      }

        const transition=evaluateSignalTransition(active,candle,item);
        if(active.status==="PENDING"&&transition.status==="STARTED"){
          statements.push(env.DB.prepare("UPDATE signal_events SET status='STARTED',started_at=?,source_scan_id=?,updated_at=? WHERE id=? AND status='PENDING'")
            .bind(report.completedAt,runId,report.completedAt,active.id));
          statements.push(env.DB.prepare(
            "INSERT INTO signal_event_audit (signal_id,event_type,status_before,status_after,occurred_at,source_scan_id,observed_high,observed_low,entry_price_snapshot,stop_loss_snapshot,take_profit_snapshot,reason,evidence_json) SELECT id,'ENTRY_TRIGGERED','PENDING',status,?,?,?,?,?,?,?,?,? FROM signal_events WHERE id=? AND status='STARTED'"
          ).bind(report.completedAt,runId,candle.high,candle.low,active.entry_price,active.stop_loss,active.take_profit_1,"entry_trigger_touched",JSON.stringify({symbol:item.symbol}),active.id));
          changes.push({kind:"STARTED",signal:active});
        }else if(transition.status==="FINISHED"){
          statements.push(env.DB.prepare("UPDATE signal_events SET status='FINISHED',outcome=?,exit_price=?,realized_r=?,reason=?,finished_at=?,updated_at=? WHERE id=? AND status IN ('PENDING','STARTED')")
            .bind(transition.outcome,transition.exitPrice,transition.realizedR,transition.reason,report.completedAt,report.completedAt,active.id));
          statements.push(env.DB.prepare(
            "INSERT INTO signal_event_audit (signal_id,event_type,status_before,status_after,occurred_at,source_scan_id,observed_high,observed_low,entry_price_snapshot,stop_loss_snapshot,take_profit_snapshot,exit_price,realized_r,outcome,reason,evidence_json) SELECT id,'EXITED',?,status,?,?,?,?,?,?,?,?,?,?,?,? FROM signal_events WHERE id=? AND status='FINISHED'"
          ).bind(active.status,report.completedAt,runId,candle.high,candle.low,active.entry_price,active.stop_loss,active.take_profit_1,transition.exitPrice,transition.realizedR,transition.outcome,transition.reason,JSON.stringify({symbol:item.symbol}),active.id));
          activeCount=Math.max(0,activeCount-1);
          changes.push({kind:transition.outcome==="NEUTRAL"?"INVALIDATED":transition.outcome,signal:active,result:transition});
        }else{
          statements.push(env.DB.prepare("UPDATE signal_events SET source_scan_id=?,updated_at=? WHERE id=? AND status=?")
            .bind(runId,report.completedAt,active.id,active.status));
        }
      }
      continue;
    }
    if(activeCount>=4||recentBySymbol.has(item.symbol))continue;
    if(!item.quality?.eligible)continue;
    const configuredLeverage=Number(env.SIGNAL_LEVERAGE||3);
    const setup=buildSignalSetup(item,configuredLeverage);
    if(!setup)continue;
    statements.push(env.DB.prepare(
      "INSERT INTO signal_events (symbol,direction,status,entry_price,stop_loss,take_profit_1,leverage,quality_score,quality_json,market_regime,independent_vote,correlation_risk,max_correlation,correlated_symbol,reason,strategy_version,source_scan_id,created_at,updated_at) VALUES (?,?,'PENDING',?,?,?,?,?,?,?,?,?,?,?,?, 'quant-structure-breakout-2R-v3',?,?,?)"
    ).bind(item.symbol,setup.direction,setup.entry,setup.stop,setup.target,setup.leverage,
      item.quality.score,JSON.stringify(item.quality),item.marketContext.regime.regime,
      item.marketContext.independentVote.direction,item.marketContext.correlation.risk,
      item.marketContext.correlation.maxCorrelation,item.marketContext.correlation.correlatedSymbol,
      "ساختار سه‌تایم‌فریمی + موتور مستقل + کنترل کیفیت و همبستگی؛ در انتظار لمس نقطه ورود",
      runId,report.completedAt,report.completedAt));
    statements.push(env.DB.prepare(
      "INSERT INTO signal_event_audit (signal_id,event_type,status_before,status_after,occurred_at,source_scan_id,entry_price_snapshot,stop_loss_snapshot,take_profit_snapshot,reason,evidence_json) SELECT id,'SIGNAL_PUBLISHED',NULL,status,?,?,?,?,?,?,? FROM signal_events WHERE symbol=? AND direction=? AND status='PENDING' AND created_at=? ORDER BY id DESC LIMIT 1"
    ).bind(report.completedAt,runId,setup.entry,setup.stop,setup.target,
      "quality_gate_passed_and_signal_published",JSON.stringify({quality:item.quality,marketContext:item.marketContext,strategyVersion:"quant-structure-breakout-2R-v3"}),
      item.symbol,setup.direction,report.completedAt));
    changes.push({kind:"ISSUED",signal:{symbol:item.symbol,direction:setup.direction,status:"PENDING",entry_price:setup.entry,stop_loss:setup.stop,take_profit_1:setup.target,leverage:setup.leverage,quality_score:item.quality.score,quality_json:JSON.stringify(item.quality),market_regime:item.marketContext.regime.regime,independent_vote:item.marketContext.independentVote.direction,correlation_risk:item.marketContext.correlation.risk,max_correlation:item.marketContext.correlation.maxCorrelation,correlated_symbol:item.marketContext.correlation.correlatedSymbol}});
    activeCount++;
  }
  if(statements.length)await env.DB.batch(statements);
  return changes;
}
async function scheduledScan(env) {
  const startedAt = new Date().toISOString();
  const leaseUntil = new Date(Date.now()+20*60_000).toISOString();
  const ownerToken=crypto.randomUUID();
  const lock = await env.DB.prepare("UPDATE scan_locks SET locked_until=?,owner_token=? WHERE id=1 AND locked_until<?")
    .bind(leaseUntil,ownerToken,startedAt).run();
  if (Number(lock.meta?.changes||0)===0) {
    return {scanned:0,eligibleCount:0,items:[],completedAt:startedAt,skipped:true};
  }
  try {
  try { await ensureTelegramWebhook(env); } catch (error) { console.error('Telegram webhook setup failed:', error.message); }
  const previousCompleted = await env.DB.prepare("SELECT completed_at FROM scan_runs ORDER BY id DESC LIMIT 1").first();
  if(previousCompleted?.completed_at && Date.now()-Date.parse(previousCompleted.completed_at)>180_000){
    await setOperationalAlert(env,"stale_market_scan",true,"🚨 هشدار رصد: آخرین بسته اسکن بیش از ۳ دقیقه قدیمی شده است؛ اتصال KuCoin و زمان‌بندی Worker بررسی شود.");
  }
  const cursorRow = await env.DB.prepare("SELECT next_offset FROM scan_cursor WHERE id=1").first();
  const report = await scanMarket(env,Number(cursorRow?.next_offset||0));
  const incomplete = report.items.some((i) => i.status === "DATA_UNAVAILABLE");
  const previousRun = await env.DB.prepare("SELECT status FROM scan_runs ORDER BY id DESC LIMIT 1").first();
  const runId = await persistScan(env, report, incomplete ? "COMPLETED_WITH_GAPS" : "COMPLETED");
  await env.DB.prepare("UPDATE scan_cursor SET next_offset=?,updated_at=? WHERE id=1")
    .bind(report.nextOffset,report.completedAt).run();
  if (incomplete && previousRun?.status !== "COMPLETED_WITH_GAPS") {
    try { await sendAdmin(env, "⚠️ ADNANI FUTURES: در بخشی از بسته فعلی خطای دریافت داده رخ داد؛ نمادهای سالم همچنان پردازش شدند."); } catch {}
  }
  if (!incomplete && previousRun?.status === "COMPLETED_WITH_GAPS") {
    try { await sendAdmin(env, "✅ بسته جدید اسکن بدون نقص داده تکمیل شد."); } catch {}
  }
  const validItems=report.items.filter(i=>i.status!=="DATA_UNAVAILABLE");
  const signalChanges = await updateSignalLedger(env,{...report,items:validItems},runId);
  for (const change of signalChanges) {
    const s=change.signal;
    const text=formatSignalNotification(change);
    try { await sendAdmin(env,text); } catch {}
    try { await notifySignalSubscribers(env,text); } catch {}
  }
  const symbols=validItems.map(item=>item.symbol);
  const placeholders=symbols.map(()=>"?").join(",");
  const previous=await env.DB.prepare("SELECT symbol,status FROM latest_watchlist WHERE symbol IN ("+placeholders+")").bind(...symbols).all();
  const oldBySymbol=new Map((previous.results||[]).map(row=>[row.symbol,row.status]));
  const changes=[];
  const watchStatements=validItems.map(item=>{
    if(item.status==="WATCH_LONG"||item.status==="WATCH_SHORT"){
      if(oldBySymbol.get(item.symbol)!==item.status)changes.push(item);
      return env.DB.prepare("INSERT INTO latest_watchlist (symbol,status,updated_at) VALUES (?,?,?) ON CONFLICT(symbol) DO UPDATE SET status=excluded.status,updated_at=excluded.updated_at")
        .bind(item.symbol,item.status,report.completedAt);
    }
    if(item.status==="NO_CONFLUENCE")return env.DB.prepare("DELETE FROM latest_watchlist WHERE symbol=?").bind(item.symbol);
    return null;
  }).filter(Boolean);
  if(watchStatements.length)await env.DB.batch(watchStatements);
  if (changes.length) {
    const lines = changes.map((i) => `${i.symbol}: ${i.status}`).join("\n");
    const alertText = "ADNANI FUTURES | KuCoin\nتغییر فهرست پایش\n" + lines + "\n\nصرفاً WATCH، بدون ورود یا اجرای معامله.";
    try { await sendAdmin(env, alertText); } catch {}
    try { await notifyWatchSubscribers(env, alertText); } catch {}
  }
  await setOperationalAlert(env,"scheduled_scan_failure",false,"✅ بازیابی سامانه: اجرای اسکن زمان‌بندی‌شده دوباره موفق شد.");
  await setOperationalAlert(env,"stale_market_scan",false,"✅ بازیابی رصد: بسته جدید بازار با موفقیت تکمیل شد و داده‌ها تازه هستند.");
  return report;
  } finally {
    await env.DB.prepare("UPDATE scan_locks SET locked_until='1970-01-01T00:00:00.000Z',owner_token=NULL WHERE id=1 AND owner_token=?").bind(ownerToken).run();
  }
}

export function enqueueManualScan(env, chatId, ctx, scan = scheduledScan, send = telegram) {
  ctx.waitUntil((async () => {
    try {
      const report = await scan(env);
      if (report.skipped) {
        await send(env,"sendMessage",{chat_id:chatId,text:"یک چرخه اسکن دیگر در حال اجراست؛ برای جلوگیری از هم‌پوشانی، درخواست شما در صف اجرا قرار نگرفت."});
        return;
      }
      if (report.items.some((item) => item.status === "DATA_UNAVAILABLE")) {
        await send(env, "sendMessage", {
          chat_id: chatId,
          text: "اسکن ناقص بود؛ برای جلوگیری از هشدار اشتباه، نتیجه WATCH منتشر نشد. پس از رفع خطای داده دوباره تلاش کنید.",
        });
        return;
      }
      const lines = report.items
        .filter((item) => item.status.startsWith("WATCH_"))
        .map((item) => `${item.symbol}: ${item.status}`);
      await send(env, "sendMessage", {
        chat_id: chatId,
        text: lines.length
          ? lines.join("\n") + "\n\nصرفاً پایش، نه سیگنال ورود."
          : "مورد واجد شرایطی برای WATCH پیدا نشد.",
      });
    } catch (error) {
      console.error("Manual KuCoin scan failed:", error?.message || String(error));
      try {
        await send(env, "sendMessage", {
          chat_id: chatId,
          text: "اسکن به‌دلیل خطای موقت تکمیل نشد. فرمان /scan را دوباره اجرا کنید.",
        });
      } catch (sendError) {
        console.error("Manual scan error notification failed:", sendError?.message || String(sendError));
      }
    }
  })());
}

async function command(update, env, ctx) {
  return handleTelegramUpdate(update, env, ctx, enqueueManualScan);
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (request.method === "GET" && url.pathname === "/telegram-health") {
      try {
        const [me,webhook]=await Promise.all([telegram(env,"getMe"),telegram(env,"getWebhookInfo")]);
        const base=String(env.PUBLIC_BASE_URL||"").replace(/\/$/,"");
        const expected=base+"/telegram";
        const allowed=Array.isArray(webhook.allowed_updates)?webhook.allowed_updates:[];
        return Response.json({
          ok:true,
          botUsername:me.username||null,
          botName:me.first_name||null,
          webhookConfigured:webhook.url===expected&&allowed.includes("callback_query"),
          pendingUpdates:Number(webhook.pending_update_count||0),
          lastWebhookError:Boolean(webhook.last_error_message)
        });
      } catch {
        return Response.json({ok:false,telegramApi:"unavailable"},{status:503});
      }
    }
    if (request.method === "GET" && (url.pathname === "/" || url.pathname === "/health")) {
      const latest = await env.DB.prepare(
        "SELECT completed_at, scanned_count, status, eligible_count, universe_count, batch_offset FROM scan_runs ORDER BY id DESC LIMIT 1"
      ).first();
      const watch = await env.DB.prepare(
        "SELECT COUNT(*) AS count FROM latest_watchlist"
      ).first();
      const ops = await env.DB.prepare("SELECT COUNT(*) AS count FROM ops_alert_state WHERE active=1").first();
      const scanAgeSeconds = latest?.completed_at ? Math.max(0,Math.floor((Date.now()-Date.parse(latest.completed_at))/1000)) : null;
      return Response.json({
        ok: true,
        service: "adnani-kucoin-staging",
        exchange: "kucoin-classic-futures-usdtm",
        mode: "signal-only",
        database: "connected",
        lastScan: latest || null,
        watchlistCount: Number(watch?.count || 0),
        scanAgeSeconds,
        scanFresh: scanAgeSeconds !== null && scanAgeSeconds <= 180,
        activeOperationalAlerts: Number(ops?.count || 0),
      });
    }
    if (request.method === "POST" && url.pathname === "/telegram") {
      if (!env.WEBHOOK_SECRET || request.headers.get("X-Telegram-Bot-Api-Secret-Token") !== env.WEBHOOK_SECRET) {
        return new Response("Unauthorized", { status: 401 });
      }
      try {
        await command(await request.json(), env, ctx);
        return Response.json({ ok: true });
      } catch {
        return Response.json({ ok: false }, { status: 500 });
      }
    }
    return new Response("Not found", { status: 404 });
  },
  async scheduled(event, env, ctx) {
    ctx.waitUntil((async () => {
      console.log("ADNANI_KUCOIN_CRON_STARTED", event.cron, event.scheduledTime);
      const scheduledDelayMs=Date.now()-Number(event.scheduledTime||Date.now());
      if(scheduledDelayMs>90_000){
        try{await setOperationalAlert(env,"cron_delay",true,"⚠️ تأخیر زمان‌بندی: اجرای Cron بیش از ۹۰ ثانیه دیرتر از زمان برنامه‌ریزی آغاز شد.");}catch{}
      }
      try {
        const report = await scheduledScan(env);
        if(!report.skipped && scheduledDelayMs<=90_000){
          await setOperationalAlert(env,"cron_delay",false,"✅ بازیابی زمان‌بندی: اجرای Cron دوباره در محدوده زمانی مجاز آغاز شد.");
        }
        console.log("ADNANI_KUCOIN_CRON_COMPLETED", JSON.stringify({
          scanned: report.scanned,
          universeCount: report.universeCount,
          rotatingCount: report.rotatingCount,
          activeSignalCount: report.activeSignalCount,
          skipped: Boolean(report.skipped),
          incomplete: report.items.some((item) => item.status === "DATA_UNAVAILABLE"),
          watchCount: report.items.filter((item) => item.status.startsWith("WATCH_")).length,
          completedAt: report.completedAt,
        }));
      } catch (error) {
        console.error("ADNANI_KUCOIN_CRON_FAILED", error?.message || String(error));
        try { await setOperationalAlert(env,"scheduled_scan_failure",true,"🚨 ADNANI FUTURES: اجرای اسکن زمان‌بندی‌شده ناموفق بود. وضعیت رصد و اتصال KuCoin را بررسی کنید."); } catch {}
      }
    })());
  },
};
