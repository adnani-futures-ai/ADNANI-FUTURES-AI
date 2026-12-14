import test from "node:test";
import assert from "node:assert/strict";
import worker, { analyzeStructure, buildSignalSetup, enqueueManualScan, evaluateSignalTransition, formatSignalNotification, selectContractBatch, selectContracts, shouldNotifyOperationalAlert, validateCandleFreshness } from "./worker.mjs";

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
  assert.equal(selectContracts(contracts, 75).length, 100);
  assert.equal(selectContracts(contracts, 10).length, 100);
  assert.equal(selectContracts(contracts, 150).length, 125);
});

test("selectContracts requires 100 genuinely eligible liquid contracts", () => {
  const contracts = Array.from({ length: 99 }, (_, i) => ({
    symbol: `COIN${i}USDTM`, quoteCurrency: "USDT", settleCurrency: "USDT",
    status: "Open", turnoverOf24h: String(1000 - i),
  }));
  assert.throws(() => selectContracts(contracts), /minimum is 100/);
  contracts.push({
    symbol: "ZEROUSDTM", quoteCurrency: "USDT", settleCurrency: "USDT",
    status: "Open", turnoverOf24h: "0",
  });
  assert.throws(() => selectContracts(contracts), /minimum is 100/);
  contracts.push({
    symbol: "ONEUSDTM", quoteCurrency: "USDT", settleCurrency: "USDT",
    status: "Open", turnoverOf24h: "1",
  });
  assert.equal(selectContracts(contracts).length, 100);
  assert.ok(!selectContracts(contracts).some((item) => item.symbol === "ZEROUSDTM"));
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

test("buildSignalSetup creates a bounded 2R long setup from aligned structure", () => {
  const setup=buildSignalSetup({status:"WATCH_LONG",swingHigh:103,swingLow:100});
  assert.equal(setup.direction,"LONG");
  assert.ok(setup.entry>103);
  assert.equal(setup.stop,100);
  assert.equal(setup.target,setup.entry+2*setup.risk);
  assert.ok(setup.riskPct>=0.15 && setup.riskPct<=4);
});

test("buildSignalSetup creates a short setup and rejects excessive structural risk", () => {
  const setup=buildSignalSetup({status:"WATCH_SHORT",swingHigh:103,swingLow:100});
  assert.equal(setup.direction,"SHORT");
  assert.ok(setup.entry<100);
  assert.equal(setup.stop,103);
  assert.equal(setup.target,setup.entry-2*setup.risk);
  assert.equal(buildSignalSetup({status:"WATCH_LONG",swingHigh:110,swingLow:100}),null);
  assert.equal(buildSignalSetup({status:"NO_CONFLUENCE",swingHigh:103,swingLow:100}),null);
});

test("pending long signal requires a completed 15m close beyond entry, not a wick touch", () => {
  const signal={direction:"LONG",status:"PENDING",entry_price:101,stop_loss:99,take_profit_1:105};
  assert.equal(evaluateSignalTransition(signal,{high:102,low:100.1,close:100.8}).status,"PENDING");
  assert.equal(evaluateSignalTransition(signal,{high:100.9,low:100.1}).status,"PENDING");
  assert.equal(evaluateSignalTransition(signal,{high:102,low:100.5,close:101.2}).status,"STARTED");
});

test("pending short signal requires a completed 15m close below entry", () => {
  const signal={direction:"SHORT",status:"PENDING",entry_price:99,stop_loss:101,take_profit_1:95};
  assert.equal(evaluateSignalTransition(signal,{high:99.5,low:97,close:99.2}).status,"PENDING");
  assert.equal(evaluateSignalTransition(signal,{high:99.5,low:97,close:98.8}).status,"STARTED");
});

test("pending signals are invalidated when their setup loses confluence before entry", () => {
  const signal={direction:"LONG",status:"PENDING",entry_price:101,stop_loss:99,take_profit_1:105};
  const result=evaluateSignalTransition(signal,{high:100.8,low:100.1,close:100.5},{status:"NO_CONFLUENCE"});
  assert.equal(result.status,"FINISHED");
  assert.equal(result.outcome,"NEUTRAL");
  assert.equal(result.reason,"invalidated_before_entry");
  assert.equal(result.realizedR,null);
});

test("an already-started signal remains active without creating another entry transition", () => {
  const signal={direction:"SHORT",status:"STARTED",entry_price:99,stop_loss:101,take_profit_1:95};
  const result=evaluateSignalTransition(signal,{high:99.5,low:98,close:98.7},{status:"WATCH_SHORT",trends:{"1h":"BEARISH","15m":"BEARISH"}});
  assert.equal(result.status,"STARTED");
  assert.equal(result.started,undefined);
});

test("started signals are invalidated only after a confirmed 1h and 15m reversal", () => {
  const signal={direction:"LONG",status:"STARTED",entry_price:101,stop_loss:99,take_profit_1:105};
  const stillActive=evaluateSignalTransition(signal,{high:103,low:100.5},{status:"NO_CONFLUENCE",trends:{"1h":"BEARISH","15m":"BULLISH"}});
  assert.equal(stillActive.status,"STARTED");
  const invalid=evaluateSignalTransition(signal,{high:103,low:100.5,close:100.8},{status:"NO_CONFLUENCE",trends:{"1h":"BEARISH","15m":"BEARISH"}});
  assert.equal(invalid.status,"FINISHED");
  assert.equal(invalid.outcome,"NEUTRAL");
  assert.equal(invalid.reason,"market_reversal_after_entry");
});

test("signal setup snapshots a bounded informational leverage value", () => {
  const setup=buildSignalSetup({status:"WATCH_LONG",swingHigh:103,swingLow:100},7);
  assert.equal(setup.leverage,7);
  assert.equal(buildSignalSetup({status:"WATCH_LONG",swingHigh:103,swingLow:100},99).leverage,20);
});

test("same-candle stop and target ambiguity resolves conservatively as a loss", () => {
  const signal={direction:"LONG",status:"STARTED",entry_price:101,stop_loss:99,take_profit_1:105};
  const result=evaluateSignalTransition(signal,{high:106,low:98});
  assert.equal(result.status,"FINISHED");
  assert.equal(result.outcome,"FAILED");
  assert.equal(result.realizedR,-1);
});

test("take profit and short stop update the signal lifecycle with fixed R outcomes", () => {
  const long={direction:"LONG",status:"STARTED",entry_price:101,stop_loss:99,take_profit_1:105};
  const win=evaluateSignalTransition(long,{high:105,low:102});
  assert.equal(win.outcome,"SUCCESS");
  assert.equal(win.realizedR,2);
  const short={direction:"SHORT",status:"STARTED",entry_price:99,stop_loss:101,take_profit_1:95};
  const loss=evaluateSignalTransition(short,{high:102,low:97});
  assert.equal(loss.outcome,"FAILED");
  assert.equal(loss.realizedR,-1);
});

test("rotating contract batches cover the selected universe exactly once", () => {
  const universe=Array.from({length:100},(_,i)=>"C"+i);
  const seen=[];
  let offset=0;
  for(let i=0;i<10;i++){
    const batch=selectContractBatch(universe,offset,10);
    assert.equal(batch.items.length,10);
    seen.push(...batch.items);
    offset=batch.nextOffset;
  }
  assert.equal(offset,0);
  assert.equal(new Set(seen).size,100);
  assert.equal(selectContractBatch(universe,95,10).items[0],"C95");
  assert.equal(selectContractBatch(universe,95,10).items[5],"C0");
  assert.equal(selectContractBatch(universe,0,100).items.length,12);
});

test("selectContractBatch skips active symbols while preserving rotation progress", () => {
  const universe=Array.from({length:20},(_,i)=>({symbol:"C"+i}));
  const batch=selectContractBatch(universe,0,8,["C2","C3"]);
  assert.equal(batch.items.length,8);
  assert.deepEqual(batch.items.map(x=>x.symbol),["C0","C1","C4","C5","C6","C7","C8","C9"]);
  assert.equal(batch.nextOffset,10);
  assert.equal(selectContractBatch(universe,0,0).items.length,0);
});

test("Telegram diagnostics never disclose secrets and fail closed without credentials", async () => {
  const response=await worker.fetch(new Request("https://example.test/telegram-health"),{}, {waitUntil(){}});
  assert.equal(response.status,503);
  assert.deepEqual(await response.json(),{ok:false,telegramApi:"unavailable"});
});

test("signal notification shows fixed levels and decision evidence without calling quality a win probability", () => {
  const message = formatSignalNotification({
    kind: "ISSUED",
    signal: {
      symbol: "BTCUSDTM", direction: "LONG", entry_price: 100, stop_loss: 98,
      take_profit_1: 104, leverage: 3, quality_score: 82,
      quality_json: JSON.stringify({ reasons: ["حجم نسبی پایین‌تر از حد مطلوب است"], technicalEvidence: { supertrend: { "4h": "BULLISH", "1h": "BULLISH", "15m": "BEARISH" }, rsi: { "4h": 61, "1h": 68, "15m": 76 }, maCloud: { "4h": "BULLISH", "1h": "BULLISH", "15m": "BEARISH" }, structureBreak: { "15m": { event: "BOS", direction: "LONG" } } } }),
      market_regime: "TRENDING", independent_vote: "LONG", correlation_risk: "LOW",
    },
  });
  assert.equal(message.split(String.fromCharCode(10))[0], "📣 سیگنال جدید ADNANI FUTURES | KuCoin");
  assert.equal(message.split(String.fromCharCode(10))[1], "🟢 ▲ LONG");
  assert.ok(message.includes("Enter: 100"));
  assert.ok(message.includes("Stop: 98"));
  assert.ok(message.includes("Take: 104"));
  assert.ok(message.includes("امتیاز کیفیت: 82/100 (احتمال برد نیست)"));
  assert.ok(message.includes("رأی موتور مستقل: LONG"));
  assert.ok(message.includes("Supertrend 4H/1H/15M: 4h:BULLISH / 1h:BULLISH / 15m:BEARISH"));
  assert.ok(message.includes("RSI 4H/1H/15M: 4h:61 / 1h:68 / 15m:76"));
  assert.ok(message.includes("MA Cloud 10/40 (تشخیصی): 4h:BULLISH / 1h:BULLISH / 15m:BEARISH"));
  assert.ok(message.includes("ساختار 15M: BOS LONG"));
  assert.ok(message.includes("ملاحظات کیفیت: حجم نسبی پایین‌تر از حد مطلوب است"));
  assert.ok(!message.includes("احتمال موفقیت: 82%"));
  const short = formatSignalNotification({ kind: "ISSUED", signal: { symbol: "ETHUSDTM", direction: "SHORT", entry_price: 50, stop_loss: 52, take_profit_1: 46 } });
  assert.ok(short.startsWith("📣 سیگنال جدید ADNANI FUTURES | KuCoin" + String.fromCharCode(10) + "🔴 ▼ SHORT"));
});

test("operational alert cooldown deduplicates repeated failures and allows recovery notification",()=>{
  const now=1_800_000_000_000;
  assert.equal(shouldNotifyOperationalAlert(null,now),true);
  assert.equal(shouldNotifyOperationalAlert({active:1,last_notified_at:new Date(now-60_000).toISOString()},now),false);
  assert.equal(shouldNotifyOperationalAlert({active:1,last_notified_at:new Date(now-16*60_000).toISOString()},now),true);
  assert.equal(shouldNotifyOperationalAlert({active:0,last_notified_at:new Date(now).toISOString()},now),true);
});
