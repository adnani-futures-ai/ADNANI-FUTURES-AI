import test from "node:test";
import assert from "node:assert/strict";
import { analyzeStructure } from "./worker.mjs";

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
