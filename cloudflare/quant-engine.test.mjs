import test from "node:test";
import assert from "node:assert/strict";
import {
  analyzeTechnicalEvidence, calculateCorrelation, calculateOrderBookSpread, calculatePositionRisk, calculateRsi, calculateSupertrend, classifyMarketRegime, evaluateStrategyHealth,
  detectFalseBreakout, evaluateNewsRisk, independentTrendVote,
  parseEconomicCalendar, relativeVolume, scoreSignalQuality,
} from "./quant-engine.mjs";

function candles(direction = "up", count = 50) {
  return Array.from({length:count},(_,i)=>{
    const close = direction === "up" ? 100+i*0.8 : direction === "down" ? 150-i*0.8 : 120+Math.sin(i)*0.4;
    return {timestamp:1_700_000_000_000+i*900_000,open:close-0.1,high:close+0.5,low:close-0.5,close,volume:100+i%4};
  });
}

test("market regime and independent trend engine identify a persistent rising series",()=>{
  const rows=candles("up");
  assert.equal(classifyMarketRegime(rows).regime,"TRENDING");
  assert.equal(independentTrendVote(rows).direction,"LONG");
});

test("market regime fails closed on insufficient data",()=>{
  assert.equal(classifyMarketRegime(candles("up",10)).regime,"UNKNOWN");
  assert.equal(independentTrendVote(candles("up",10)).direction,"NEUTRAL");
});

test("false breakout detector identifies a wick above resistance that closes back inside",()=>{
  const rows=candles("flat");
  const base=rows.slice(0,-1);
  const resistance=Math.max(...base.slice(-20).map(c=>c.high));
  rows[rows.length-1]={...rows.at(-1),high:resistance*1.01,close:resistance*0.995,open:resistance*0.99,low:resistance*0.98};
  const result=detectFalseBreakout(rows);
  assert.equal(result.detected,true);
  assert.equal(result.side,"UP");
});

test("relative volume reports elevated activity",()=>{
  const rows=candles("up");
  rows[rows.length-1].volume=300;
  assert.equal(relativeVolume(rows).status,"ELEVATED");
});

test("quality gate blocks false breakouts, stale data and high-impact news",()=>{
  const result=scoreSignalQuality({
    direction:"LONG",trends:{ "4h":"BULLISH","1h":"BULLISH","15m":"BULLISH" },
    independentVote:{direction:"LONG"},regime:{regime:"TRENDING"},
    falseBreakout:{detected:true},relativeVolume:{ratio:2},turnover24h:2_000_000,
    spreadPct:0.03,riskReward:2.5,dataAgeSeconds:30,newsRisk:"LOW"
  });
  assert.equal(result.eligible,false);
  assert.ok(result.hardBlockers.includes("FALSE_BREAKOUT"));
});

test("risk calculator caps percentage risk and returns informational sizing only",()=>{
  const result=calculatePositionRisk({equity:1000,riskPct:0.5,entry:100,stop:98,maxLeverage:3});
  assert.equal(result.valid,true);
  assert.equal(result.riskBudget,5);
  assert.equal(result.notional,250);
  assert.equal(result.leverageIsInformational,true);
  assert.equal(calculatePositionRisk({equity:1000,riskPct:2,entry:100,stop:98}).valid,false);
});

test("news risk blocks only when supplied feed contains a high-impact event in the window",()=>{
  const now=Date.now();
  assert.equal(evaluateNewsRisk([{timestamp:new Date(now).toISOString(),impact:"CRITICAL"}],now).blocked,true);
  assert.equal(evaluateNewsRisk([],now).risk,"LOW");
  assert.equal(evaluateNewsRisk(null,now).risk,"UNKNOWN");
});

test("correlation engine detects highly correlated price series",()=>{
  const a=candles("up"), b=candles("up");
  const result=calculateCorrelation(a,b);
  assert.ok(result.correlation>0.99);
  assert.equal(result.status,"HIGH_CORRELATION");
});

test("quality gate does not promote missing evidence to a positive score",()=>{
  const result=scoreSignalQuality({direction:"LONG",trends:{},newsRisk:"UNKNOWN"});
  assert.equal(result.eligible,false);
  assert.equal(result.complete,false);
  assert.ok(result.reasons.length>0);
});

test("correlation refuses to compare candles with unmatched timestamps",()=>{
  const a=candles("up"), b=candles("up").map(c=>({...c,timestamp:c.timestamp+1}));
  assert.equal(calculateCorrelation(a,b).status,"UNALIGNED_DATA");
});

test("order-book spread validates top-of-book and timestamp freshness",()=>{
  const now=1_800_000_000_000;
  const good=calculateOrderBookSpread({ts:now*1_000_000,bids:[["100","5"]],asks:[["100.1","4"]]},now);
  assert.equal(good.valid,true);
  assert.ok(good.spreadPct>0);
  assert.equal(calculateOrderBookSpread({ts:(now-120_000)*1_000_000,bids:[["100","5"]],asks:[["101","4"]]},now).valid,false);
  assert.equal(calculateOrderBookSpread({ts:now*1_000_000,bids:[["101","5"]],asks:[["100","4"]]},now).valid,false);
});

test("quality gate blocks a highly correlated same-direction exposure",()=>{
  const result=scoreSignalQuality({
    direction:"LONG",trends:{"4h":"BULLISH","1h":"BULLISH","15m":"BULLISH"},
    independentVote:{direction:"LONG"},regime:{regime:"TRENDING"},
    falseBreakout:{detected:false},relativeVolume:{ratio:2},turnover24h:2_000_000,
    spreadPct:0.03,riskReward:2,dataAgeSeconds:10,newsRisk:"LOW",correlationRisk:"HIGH"
  });
  assert.equal(result.eligible,false);
  assert.ok(result.hardBlockers.includes("HIGH_CORRELATION"));
});

test("quality score is graded and uses a stricter threshold in ranging regimes",()=>{
  const base={
    direction:"LONG",trends:{"4h":"BULLISH","1h":"BULLISH","15m":"BULLISH"},
    independentVote:{direction:"LONG"},falseBreakout:{detected:false},
    relativeVolume:{ratio:0.9},turnover24h:500_000,spreadPct:0.12,
    riskReward:2,dataAgeSeconds:30,newsRisk:"LOW",correlationRisk:"LOW"
  };
  const trending=scoreSignalQuality({...base,regime:{regime:"TRENDING"}});
  const ranging=scoreSignalQuality({...base,regime:{regime:"RANGING"}});
  assert.equal(trending.score,77);
  assert.equal(trending.eligible,true);
  assert.equal(ranging.score,74);
  assert.equal(ranging.minimumScore,80);
  assert.equal(ranging.eligible,false);
  assert.equal(ranging.complete,true);
});

test("null spread and freshness are missing evidence, not zero-valued safe data",()=>{
  const result=scoreSignalQuality({
    direction:"LONG",trends:{"4h":"BULLISH","1h":"BULLISH","15m":"BULLISH"},
    independentVote:{direction:"LONG"},regime:{regime:"TRENDING"},
    falseBreakout:{detected:false},relativeVolume:{ratio:2},turnover24h:2_000_000,
    spreadPct:null,riskReward:2,dataAgeSeconds:null,newsRisk:"LOW",correlationRisk:"NONE"
  });
  assert.equal(result.eligible,false);
  assert.ok(result.missingEvidence.some(x=>x.includes("اسپرد")));
  assert.ok(result.missingEvidence.some(x=>x.includes("snapshot")));
});

test("strategy health uses a warmup, degraded threshold and hard circuit breaker",()=>{
  assert.equal(evaluateStrategyHealth(Array(29).fill(0.2)).state,"WARMUP");
  assert.equal(evaluateStrategyHealth(Array(30).fill(0.2)).state,"NORMAL");
  assert.equal(evaluateStrategyHealth(Array(30).fill(-0.2)).state,"PAUSED");
  const base={
    direction:"LONG",trends:{"4h":"BULLISH","1h":"BULLISH","15m":"BULLISH"},
    independentVote:{direction:"LONG"},regime:{regime:"TRENDING"},
    falseBreakout:{detected:false},relativeVolume:{ratio:0.9},turnover24h:500_000,
    spreadPct:0.12,riskReward:2,dataAgeSeconds:30,newsRisk:"LOW",correlationRisk:"LOW"
  };
  assert.equal(scoreSignalQuality({...base,strategyHealth:"WARMUP"}).eligible,true);
  const degraded=scoreSignalQuality({...base,strategyHealth:"DEGRADED"});
  assert.equal(degraded.minimumScore,86);
  assert.equal(degraded.eligible,false);
  const paused=scoreSignalQuality({...base,strategyHealth:"PAUSED"});
  assert.ok(paused.hardBlockers.includes("STRATEGY_CIRCUIT_BREAKER"));
  assert.equal(paused.eligible,false);
});


test("RSI and Supertrend provide supporting multi-timeframe evidence", () => {
  const up = candles("up", 60);
  const down = candles("down", 60);
  assert.ok(calculateRsi(up).value > 70);
  assert.ok(calculateRsi(down).value < 30);
  assert.ok(["BULLISH", "BEARISH"].includes(calculateSupertrend(up).direction));
  const structures = {
    "4h": { trend: "BULLISH", swingHigh: 100, swingLow: 90 },
    "1h": { trend: "BULLISH", swingHigh: 100, swingLow: 90 },
    "15m": { trend: "BULLISH", swingHigh: 100, swingLow: 90 },
  };
  const evidence = analyzeTechnicalEvidence({ "4h": up, "1h": up, "15m": up }, structures);
  assert.ok(evidence.rsi["15m"] > 70);
  assert.ok(["BULLISH", "BEARISH"].includes(evidence.supertrend["1h"]));
  assert.ok(["BULLISH", "BEARISH", "NEUTRAL"].includes(evidence.maCloud["4h"]));
  assert.equal(evidence.structureBreak["15m"].event, "BOS");
});

test("missing swing levels never create a phantom BOS event", () => {
  const up = candles("up", 60);
  const evidence = analyzeTechnicalEvidence({ "4h": up, "1h": up, "15m": up }, {
    "4h": { trend: "BULLISH", swingHigh: null, swingLow: null },
    "1h": { trend: "BULLISH", swingHigh: null, swingLow: null },
    "15m": { trend: "BULLISH", swingHigh: null, swingLow: null },
  });
  assert.equal(evidence.structureBreak["15m"].event, "NONE");
});

test("low or unavailable relative volume is auxiliary and cannot veto an otherwise valid setup", () => {
  const base = {
    direction: "LONG",
    trends: { "4h": "BULLISH", "1h": "BULLISH", "15m": "BULLISH" },
    independentVote: { direction: "LONG" },
    regime: { regime: "TRENDING" },
    falseBreakout: { detected: false },
    turnover24h: 2_000_000,
    spreadPct: 0.03,
    riskReward: 2.5,
    dataAgeSeconds: 5,
    newsRisk: "LOW",
    correlationRisk: "NONE",
    technicalEvidence: {
      supertrend: { "4h": "BULLISH", "1h": "BULLISH", "15m": "BULLISH" },
      rsi: { "15m": 55 },
      maCloud: { "4h": "BULLISH", "1h": "BULLISH", "15m": "BULLISH" },
      structureBreak: { "15m": { event: "BOS", direction: "LONG" } },
    },
  };
  const low = scoreSignalQuality({ ...base, relativeVolume: { ratio: 0.1 } });
  const missing = scoreSignalQuality({ ...base, relativeVolume: { ratio: null } });
  assert.equal(low.eligible, true);
  assert.equal(missing.eligible, true);
  assert.equal(missing.missingEvidence.length, 0);
});

test("independent slope disagreement is advisory when the three timeframe structure is aligned", () => {
  const result = scoreSignalQuality({
    direction: "LONG",
    trends: { "4h": "BULLISH", "1h": "BULLISH", "15m": "BULLISH" },
    independentVote: { direction: "SHORT" },
    regime: { regime: "TRENDING" },
    falseBreakout: { detected: false },
    relativeVolume: { ratio: 1.5 },
    turnover24h: 2_000_000,
    spreadPct: 0.03,
    riskReward: 2.5,
    dataAgeSeconds: 5,
    newsRisk: "LOW",
    correlationRisk: "NONE",
    technicalEvidence: {
      supertrend: { "4h": "BULLISH", "1h": "BULLISH", "15m": "BULLISH" },
      rsi: { "15m": 55 },
      maCloud: { "4h": "BULLISH", "1h": "BULLISH", "15m": "BULLISH" },
      structureBreak: { "15m": { event: "BOS", direction: "LONG" } },
    },
  });
  assert.equal(result.eligible, true);
  assert.ok(!result.hardBlockers.includes("ENGINE_DISAGREEMENT"));
  assert.ok(result.reasons.some(reason => reason.includes("رأی شیب مستقل")));
});

test("MA Cloud is diagnostic only and RSI exhaustion warns without becoming an absolute veto", () => {
  const base = {
    direction: "LONG",
    trends: { "4h": "BULLISH", "1h": "BULLISH", "15m": "BULLISH" },
    independentVote: { direction: "LONG" },
    regime: { regime: "TRENDING" },
    falseBreakout: { detected: false },
    relativeVolume: { ratio: 1.2 },
    turnover24h: 2_000_000,
    spreadPct: 0.03,
    riskReward: 2.5,
    dataAgeSeconds: 5,
    newsRisk: "LOW",
    correlationRisk: "NONE",
    technicalEvidence: {
      supertrend: { "4h": "BULLISH", "1h": "BULLISH", "15m": "BULLISH" },
      rsi: { "15m": 76 },
      maCloud: { "4h": "BEARISH", "1h": "BULLISH", "15m": "BEARISH" },
      structureBreak: { "15m": { event: "NONE", direction: null } },
    },
  };
  const result = scoreSignalQuality(base);
  assert.equal(result.eligible, true);
  assert.ok(result.reasons.some(reason => reason.includes("RSI")));
  assert.ok(result.reasons.some(reason => reason.includes("MA Cloud")));
  assert.equal(result.score, 93);
});

test("economic calendar parser requires complete high-impact UTC events",()=>{
  const now=new Date("2026-12-13T12:00:00Z");
  const parsed=parseEconomicCalendar({total:1,events:[{
    name:"US CPI",country:"US",impact:"High",
    release_at_utc:"2026-12-13T12:15:00Z",source_name:"Official source"
  }]});
  assert.equal(parsed[0].name,"US CPI");
  assert.equal(evaluateNewsRisk(parsed,now.getTime(),30).risk,"HIGH");
  assert.equal(evaluateNewsRisk(parsed,now.getTime()+60*60_000,30).risk,"LOW");
  assert.throws(()=>parseEconomicCalendar({total:2,events:[{impact:"High",release_at_utc:"2026-12-13T12:15:00Z"}]}),/truncated/);
  assert.throws(()=>parseEconomicCalendar({total:1,events:[{impact:"High"}]}),/missing_utc_time/);
});

test("admin filter settings tune score thresholds without weakening protected market gates", () => {
  const base = {
    direction: "LONG",
    trends: { "4h": "BULLISH", "1h": "BULLISH", "15m": "BULLISH" },
    independentVote: { direction: "LONG" },
    regime: { regime: "TRENDING" },
    falseBreakout: { detected: false },
    relativeVolume: { ratio: 1.6 },
    turnover24h: 2_000_000,
    spreadPct: 0.03,
    riskReward: 2.5,
    dataAgeSeconds: 5,
    newsRisk: "LOW",
    correlationRisk: "NONE",
    technicalEvidence: {
      supertrend: { "4h": "BULLISH", "1h": "BULLISH", "15m": "BULLISH" },
      rsi: { "15m": 55 },
      maCloud: {},
      structureBreak: { "15m": { event: "BOS", direction: "LONG" } },
    },
  };
  const stricter = scoreSignalQuality({ ...base, filterSettings: {
    min_quality_score: 95, ranging_min_score: 95, transitional_min_score: 95,
    min_turnover_usd: 3000000, max_spread_pct: 0.05,
    relative_volume_confirm_ratio: 2.0,
  } });
  assert.equal(stricter.minimumScore, 95);
  assert.equal(stricter.filterSettings.min_turnover_usd, 3000000);
  assert.equal(stricter.eligible, false);

  const unsafe = scoreSignalQuality({ ...base, filterSettings: {
    min_quality_score: 76, ranging_min_score: 80, transitional_min_score: 85,
    min_turnover_usd: 1, max_spread_pct: 1,
  } });
  assert.ok(unsafe.hardBlockers.length === 0);
  assert.equal(unsafe.filterSettings.min_turnover_usd, 100000);
  assert.equal(unsafe.filterSettings.max_spread_pct, 0.15);
  assert.ok(unsafe.hardBlockers.includes("LOW_TURNOVER") === false);
});


test("optional signal filters can be disabled without removing hard safety gates", () => {
  const base = {
    direction: "LONG",
    trends: { "4h": "BULLISH", "1h": "BULLISH", "15m": "BULLISH" },
    independentVote: { direction: "LONG" },
    regime: { regime: "TRENDING" },
    falseBreakout: { detected: false },
    relativeVolume: { ratio: 2.2 },
    turnover24h: 2_000_000,
    spreadPct: 0.03,
    riskReward: 2.5,
    dataAgeSeconds: 5,
    newsRisk: "LOW",
    correlationRisk: "NONE",
    technicalEvidence: {
      supertrend: { "4h": "BULLISH", "1h": "BULLISH", "15m": "BULLISH" },
      rsi: { "15m": 55 },
      maCloud: {},
      structureBreak: { "15m": { event: "BOS", direction: "LONG" } },
    },
  };
  const result = scoreSignalQuality({ ...base, filterSettings: {
    enable_independent_vote: false,
    enable_relative_volume: false,
    enable_supertrend: false,
    enable_rsi: false,
  } });
  assert.equal(result.filterSettings.enable_independent_vote, false);
  assert.equal(result.filterSettings.enable_relative_volume, false);
  assert.equal(result.filterSettings.enable_supertrend, false);
  assert.equal(result.filterSettings.enable_rsi, false);
  assert.ok(result.reasons.some(reason => reason.includes("RSI توسط مدیر خاموش")));
  assert.ok(result.reasons.some(reason => reason.includes("سوپرترند توسط مدیر خاموش")));
  assert.ok(!result.hardBlockers.includes("LOW_TURNOVER"));
  assert.ok(!result.hardBlockers.includes("LOW_RISK_REWARD"));
});
