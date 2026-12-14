const KUCOIN = "https://api-futures.kucoin.com";
const TIMEFRAMES = [
  { key: "4h", minutes: 240, granularity: 240 },
  { key: "1h", minutes: 60, granularity: 60 },
  { key: "15m", minutes: 15, granularity: 15 },
];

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

const PREFERRED_SYMBOLS = [
  "XBTUSDTM", "ETHUSDTM", "SOLUSDTM", "BNBUSDTM", "XRPUSDTM",
  "ADAUSDTM", "DOGEUSDTM", "AVAXUSDTM", "LINKUSDTM", "DOTUSDTM",
];

export function validateCandleFreshness(rows, intervalMinutes, now = Date.now()) {
  if (!Array.isArray(rows) || !rows.length) throw new Error("Empty candle history");
  const latest = Number(rows.at(-1)?.timestamp);
  if (!Number.isFinite(latest) || latest > now + 5_000 ||
      now - latest > intervalMinutes * 60_000 * 2) {
    throw new Error("Stale or future candle history");
  }
  return rows;
}

export function selectContracts(contracts) {
  if (!Array.isArray(contracts)) throw new Error("Malformed active-contract response");
  const rank = new Map(PREFERRED_SYMBOLS.map((symbol, index) => [symbol, index]));
  return contracts.filter((c) =>
    c && typeof c.symbol === "string" && /^[A-Z0-9]+USDTM$/.test(c.symbol) &&
    c.quoteCurrency === "USDT" && c.settleCurrency === "USDT" && (c.status ?? "Open") === "Open"
  ).sort((a, b) => {
    const ar = rank.get(a.symbol) ?? 999;
    const br = rank.get(b.symbol) ?? 999;
    if (ar !== br) return ar - br;
    return Number(b.turnoverOf24h || 0) - Number(a.turnoverOf24h || 0) ||
      a.symbol.localeCompare(b.symbol);
  }).slice(0, 10);
}

async function scanMarket() {
  const contracts = await kucoin("/api/v1/contracts/active");
  const universe = selectContracts(contracts);
  if (!universe.length) throw new Error("KuCoin returned no eligible USDT-M contracts");
  const results = new Array(universe.length);
  let cursor = 0;
  const workers = Array.from({ length: Math.min(2, universe.length) }, async () => {
    while (true) {
      const index = cursor++;
      if (index >= universe.length) return;
      const contract = universe[index];
      try {
        const structures = [];
        for (const tf of TIMEFRAMES) {
          structures.push(analyzeStructure(await candles(contract.symbol, tf), tf.minutes));
        }
        const trends = structures.map((s) => s.trend);
        const aligned = trends.every((v) => v === "BULLISH") ? "WATCH_LONG" :
          trends.every((v) => v === "BEARISH") ? "WATCH_SHORT" : "NO_CONFLUENCE";
        results[index] = {
          symbol: contract.symbol,
          status: aligned,
          trends: Object.fromEntries(TIMEFRAMES.map((tf, i) => [tf.key, trends[i]])),
          lastPrice: structures[2].close,
          turnover24h: Number(contract.turnoverOf24h),
        };
      } catch (error) {
        results[index] = { symbol: contract.symbol, status: "DATA_UNAVAILABLE", reason: error.message };
      }
    }
  });
  await Promise.all(workers);
  return { scanned: universe.length, items: results, completedAt: new Date().toISOString() };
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

async function ensureTelegramWebhook(env) {
  if (!env.TELEGRAM_BOT_TOKEN || !env.WEBHOOK_SECRET || !env.PUBLIC_BASE_URL) return;
  const base = String(env.PUBLIC_BASE_URL);
  const url = `${base.endsWith("/") ? base.slice(0, -1) : base}/telegram`;
  const info = await telegram(env, "getWebhookInfo");
  if (info.url !== url) {
    await telegram(env, "setWebhook", {
      url,
      secret_token: env.WEBHOOK_SECRET,
      allowed_updates: ["message"],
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
    "INSERT INTO scan_runs (completed_at, scanned_count, status) VALUES (?, ?, ?)"
  ).bind(report.completedAt, report.scanned, status).run();
  const runId = insert.meta.last_row_id;
  if (report.items.length) {
    await env.DB.batch(report.items.map((item) => env.DB.prepare(
      "INSERT INTO scan_items (run_id, symbol, status, trends_json, last_price, turnover_24h, reason) VALUES (?, ?, ?, ?, ?, ?, ?)"
    ).bind(runId, item.symbol, item.status, JSON.stringify(item.trends || {}),
      item.lastPrice ?? null, item.turnover24h ?? null, item.reason ?? null)));
  }
  await env.DB.prepare(
    "DELETE FROM scan_runs WHERE completed_at < ?"
  ).bind(new Date(Date.now() - 90 * 24 * 60 * 60 * 1000).toISOString()).run();
  return runId;
}

async function scheduledScan(env) {
  try { await ensureTelegramWebhook(env); } catch (error) { console.error('Telegram webhook setup failed:', error.message); }
  const report = await scanMarket();
  const incomplete = report.items.some((i) => i.status === "DATA_UNAVAILABLE");
  await persistScan(env, report, incomplete ? "COMPLETED_WITH_GAPS" : "COMPLETED");
  if (incomplete) return report;
  const watch = report.items.filter((i) => i.status === "WATCH_LONG" || i.status === "WATCH_SHORT");
  const previous = await env.DB.prepare(
    "SELECT symbol, status FROM latest_watchlist ORDER BY symbol"
  ).all();
  const oldSet = new Set((previous.results || []).map((r) => `${r.symbol}:${r.status}`));
  const newSet = new Set(watch.map((r) => `${r.symbol}:${r.status}`));
  const changes = [...newSet].filter((x) => !oldSet.has(x));
  const watchlistStatements = [
    env.DB.prepare("DELETE FROM latest_watchlist"),
    ...watch.map((item) => env.DB.prepare(
      "INSERT INTO latest_watchlist (symbol, status, updated_at) VALUES (?, ?, ?)"
    ).bind(item.symbol, item.status, report.completedAt)),
  ];
  await env.DB.batch(watchlistStatements);
  if (changes.length) {
    const lines = watch.filter((i) => changes.includes(`${i.symbol}:${i.status}`))
      .map((i) => `${i.symbol}: ${i.status}`).join("\n");
    await sendAdmin(env, `ADNANI FUTURES | KuCoin\nتغییر فهرست پایش\n${lines}\n\nصرفاً WATCH، بدون ورود یا اجرای معامله.`);
  }
  return report;
}

export function enqueueManualScan(env, chatId, ctx, scan = scheduledScan, send = telegram) {
  ctx.waitUntil((async () => {
    try {
      const report = await scan(env);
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
  const message = update?.message;
  if (!message?.text || !message.from?.id) return;
  const chatId = String(message.chat?.id ?? "");
  const senderId = String(message.from.id);
  const parts = message.text.trim().split(/\s+/);
  const cmd = parts[0].split("@")[0].toLowerCase();

  if (!(await registeredAdmin(env, senderId))) {
    await telegram(env, "sendMessage", { chat_id: chatId, text: "دسترسی مجاز نیست. شناسه عددی مدیر باید در تنظیمات Worker ثبت شود." });
    return;
  }
  if (adminIds(env).has(senderId)) {
    await env.DB.prepare(
      "INSERT OR IGNORE INTO bot_admins (telegram_user_id, chat_id, claimed_at) VALUES (?, ?, ?)"
    ).bind(senderId, chatId, new Date().toISOString()).run();
  }
  if (cmd === "/start" || cmd === "/help") {
    await telegram(env, "sendMessage", {
      chat_id: chatId,
      text: "مرکز فرماندهی ADNANI FUTURES\n/status وضعیت سامانه\n/scan اجرای اسکن\n/watchlist فهرست پایش فعلی\n/history آخرین اسکن‌ها\n\nفقط داده عمومی KuCoin و هشدار WATCH؛ هیچ معامله‌ای اجرا نمی‌شود.",
      reply_markup: { remove_keyboard: true, selective: false },
    });
  } else if (cmd === "/status") {
    const row = await env.DB.prepare("SELECT completed_at, scanned_count FROM scan_runs ORDER BY id DESC LIMIT 1").first();
    await telegram(env, "sendMessage", { chat_id: chatId, text: row ?
      `آخرین اسکن: ${row.completed_at}\nتعداد نمادها: ${row.scanned_count}` :
      "هنوز اسکن ذخیره‌شده‌ای وجود ندارد." });
  } else if (cmd === "/scan") {
    await telegram(env, "sendMessage", {
      chat_id: chatId,
      text: "اسکن KuCoin شروع شد؛ نتیجه پس از تکمیل ارسال می‌شود.",
    });
    enqueueManualScan(env, chatId, ctx);
  } else if (cmd === "/watchlist") {
    const rows = await env.DB.prepare(
      "SELECT symbol, status, updated_at FROM latest_watchlist ORDER BY symbol"
    ).all();
    const lines = (rows.results || []).map((r) => `${r.symbol}: ${r.status}`);
    await telegram(env, "sendMessage", {
      chat_id: chatId,
      text: lines.join("\n") || "فهرست پایش فعلاً خالی است.",
    });
  } else if (cmd === "/history") {
    const rows = await env.DB.prepare("SELECT completed_at, scanned_count, status FROM scan_runs ORDER BY id DESC LIMIT 5").all();
    const lines = (rows.results || []).map((r) => `${r.completed_at} | ${r.scanned_count} | ${r.status}`);
    await telegram(env, "sendMessage", { chat_id: chatId, text: lines.join("\n") || "تاریخچه‌ای ثبت نشده است." });
  } else {
    await telegram(env, "sendMessage", { chat_id: chatId, text: "فرمان شناخته نشد. /help را بفرست." });
  }
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (request.method === "GET" && (url.pathname === "/" || url.pathname === "/health")) {
      const latest = await env.DB.prepare(
        "SELECT completed_at, scanned_count, status FROM scan_runs ORDER BY id DESC LIMIT 1"
      ).first();
      const watch = await env.DB.prepare(
        "SELECT COUNT(*) AS count FROM latest_watchlist"
      ).first();
      return Response.json({
        ok: true,
        service: "adnani-kucoin-staging",
        exchange: "kucoin-classic-futures-usdtm",
        mode: "signal-only",
        database: "connected",
        lastScan: latest || null,
        watchlistCount: Number(watch?.count || 0),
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
      try {
        const report = await scheduledScan(env);
        console.log("ADNANI_KUCOIN_CRON_COMPLETED", JSON.stringify({
          scanned: report.scanned,
          incomplete: report.items.some((item) => item.status === "DATA_UNAVAILABLE"),
          watchCount: report.items.filter((item) => item.status.startsWith("WATCH_")).length,
          completedAt: report.completedAt,
        }));
      } catch (error) {
        console.error("ADNANI_KUCOIN_CRON_FAILED", error?.message || String(error));
      }
    })());
  },
};
