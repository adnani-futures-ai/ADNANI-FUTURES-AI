import test from "node:test";
import assert from "node:assert/strict";
import { analyzeStructure, enqueueManualScan, selectContracts, validateCandleFreshness } from "./worker.mjs";

function series(direction = "up") {
  const out = [];
  for (let i = 0; i < 45; i += 1) {
    const wave = Math.sin(i * Math.PI / 4) * 3;
    const base = direction === "up" ? 100 + i * 0.8 : 160 - i * 0.8;
    const close = base + wave;
    out.push({
      timestamp: 1_700_000_000_000 + i * 900_000,
      high: close + 2,
      low: close - 2,
      close,
    });
  }
  return out;
}

test("analyzeStructure rejects insufficient candles", () => {
  assert.throws(() => analyzeStructure(series().slice(0, 10)), /30 completed candles/);
});

test("analyzeStructure returns a finite close and a valid trend label", () => {
  const result = analyzeStructure(series());
  assert.ok(Number.isFinite(result.close));
  assert.ok(["BULLISH", "BEARISH", "MIXED"].includes(result.trend));
});

test("analyzeStructure rejects unordered history", () => {
  const rows = series();
  rows[4].timestamp = rows[3].timestamp;
  assert.throws(() => analyzeStructure(rows), /Unordered or discontinuous/);
});

test("analyzeStructure rejects invalid prices", () => {
  const rows = series();
  rows[12].close = Number.NaN;
  assert.throws(() => analyzeStructure(rows), /Malformed candle data/);
});

test("analyzeStructure rejects timeframe-specific candle gaps", () => {
  const rows = series();
  rows[20].timestamp += 900_000;
  for (let i = 21; i < rows.length; i += 1) rows[i].timestamp += 900_000;
  assert.throws(() => analyzeStructure(rows, 15), /discontinuous/);
});

test("selectContracts selects a broad dynamic universe of liquid open USDT-M contracts", () => {
  const contracts = Array.from({ length: 125 }, (_, i) => ({
    symbol: `COIN${i}USDTM`, quoteCurrency: "USDT", settleCurrency: "USDT",
    status: "Open", turnoverOf24h: String(1000 - i),
  }));
  contracts.push({ symbol: "BTCUSDTM", quoteCurrency: "USDT", settleCurrency: "USDT", status: "Closed", turnoverOf24h: "9999" });
  contracts.push({ symbol: "ETHUSDT", quoteCurrency: "USDT", settleCurrency: "USDT", status: "Open", turnoverOf24h: "9999" });
  const selected = selectContracts(contracts);
  assert.equal(selected.length, 100);
  assert.equal(selected[0].symbol, "COIN0USDTM");
  assert.ok(selected.every((item) => (item.status ?? "Open") === "Open" && item.settleCurrency === "USDT"));
  assert.ok(!selected.some((item) => item.symbol === "BTCUSDTM" || item.symbol === "ETHUSDT"));
  assert.equal(selectContracts(contracts, 75).length, 75);
  assert.equal(selectContracts(contracts, 10).length, 61);
});

test("selectContracts rejects malformed contract responses", () => {
  assert.throws(() => selectContracts({}), /Malformed active-contract response/);
});

test("validateCandleFreshness rejects stale and future histories", () => {
  const now = 1_800_000_000_000;
  assert.throws(() => validateCandleFreshness([{ timestamp: now - 3 * 15 * 60_000 }], 15, now), /Stale or future/);
  assert.throws(() => validateCandleFreshness([{ timestamp: now + 10_000 }], 15, now), /Stale or future/);
  assert.equal(validateCandleFreshness([{ timestamp: now - 15 * 60_000 }], 15, now).length, 1);
});


test("manual Telegram scan is queued without waiting for market work", async () => {
  let background;
  let resolveScan;
  const sent = [];
  const scanPromise = new Promise((resolve) => { resolveScan = resolve; });
  const ctx = { waitUntil(promise) { background = promise; } };
  enqueueManualScan({}, "123", ctx, () => scanPromise, async (_env, method, payload) => {
    sent.push({ method, ...payload });
  });

  assert.ok(background instanceof Promise);
  assert.equal(sent.length, 0);
  resolveScan({ items: [{ symbol: "XBTUSDTM", status: "WATCH_LONG" }] });
  await background;
  assert.equal(sent.length, 1);
  assert.match(sent[0].text, /XBTUSDTM: WATCH_LONG/);
  assert.match(sent[0].text, /\n\nصرفاً پایش/);
  assert.doesNotMatch(sent[0].text, /\\\\n/);
});

test("manual Telegram scan reports incomplete data and never publishes WATCH", async () => {
  let background;
  const sent = [];
  const ctx = { waitUntil(promise) { background = promise; } };
  enqueueManualScan({}, "123", ctx, async () => ({
    items: [{ symbol: "ETHUSDTM", status: "DATA_UNAVAILABLE" }],
  }), async (_env, method, payload) => {
    sent.push({ method, ...payload });
  });
  await background;
  assert.equal(sent.length, 1);
  assert.match(sent[0].text, /اسکن ناقص بود/);
  assert.doesNotMatch(sent[0].text, /WATCH_LONG|WATCH_SHORT/);
});

test("manual Telegram scan reports unexpected scan errors", async () => {
  let background;
  const sent = [];
  const ctx = { waitUntil(promise) { background = promise; } };
  enqueueManualScan({}, "123", ctx, async () => { throw new Error("temporary"); },
    async (_env, method, payload) => { sent.push({ method, ...payload }); });
  await background;
  assert.equal(sent.length, 1);
  assert.match(sent[0].text, /خطای موقت/);
});
