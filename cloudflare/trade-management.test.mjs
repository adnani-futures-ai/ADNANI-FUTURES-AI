import test from "node:test";
import assert from "node:assert/strict";
import { createTradeManagementState, evaluateTradeManagement } from "./trade-management.mjs";

test("paper TP ladder books 25 percent at each target and protects entry after TP1", () => {
  let state = createTradeManagementState({ direction: "LONG", entry_price: 100, stop_loss: 98 });
  const first = evaluateTradeManagement(state, { timestamp: 1, high: 102.1, low: 100.2, close: 101.8 });
  assert.equal(first.action, "TP1");
  assert.equal(first.remainingFraction, 0.75);
  assert.equal(first.currentStop, 100);
  assert.equal(first.realizedR, 0.25);
  state = first.state;
  const duplicate = evaluateTradeManagement(state, { timestamp: 1, high: 104, low: 101, close: 103 });
  assert.equal(duplicate.action, "NOOP");
});

test("same-candle protective stop and target resolves conservatively", () => {
  const state = createTradeManagementState({ direction: "LONG", entry_price: 100, stop_loss: 98 });
  const first = evaluateTradeManagement(state, { timestamp: 1, high: 103, low: 97, close: 101 });
  assert.equal(first.action, "STOP_EXIT");
  assert.equal(first.reason, "stop_and_target_same_candle_stop_assumed");
  assert.equal(first.state.remainingFraction, 0);
  assert.equal(first.realizedR, -1);
});

test("short ladder mirrors long prices and locks profit after TP2", () => {
  let state = createTradeManagementState({ direction: "SHORT", entry_price: 100, stop_loss: 102 });
  const first = evaluateTradeManagement(state, { timestamp: 1, high: 99.8, low: 97.8, close: 98 });
  assert.equal(first.action, "TP1");
  assert.equal(first.currentStop, 100);
  const second = evaluateTradeManagement(first.state, { timestamp: 2, high: 98, low: 96.8, close: 97 });
  assert.equal(second.action, "TP2");
  assert.equal(second.currentStop, 98);
  assert.equal(second.remainingFraction, 0.5);
});

test("confirmed reversal after a partial take profit emits a deduplicable exit warning", () => {
  const state = createTradeManagementState({ direction: "LONG", entry_price: 100, stop_loss: 98 });
  const first = evaluateTradeManagement(state, { timestamp: 1, high: 102.1, low: 100.2, close: 101.8 });
  const warning = evaluateTradeManagement(first.state, { timestamp: 2, high: 101.5, low: 100.5, close: 101 }, {
    trends: { "1h": "BEARISH", "15m": "BEARISH" },
  });
  assert.equal(warning.action, "EXIT_WARNING");
  assert.equal(warning.recommendation, "CONSIDER_EXIT_OR_PROTECT_REMAINDER");
});

test("TP4 closes the final quarter and reports weighted realized R", () => {
  let state = createTradeManagementState({ direction: "LONG", entry_price: 100, stop_loss: 98 });
  let result = evaluateTradeManagement(state, { timestamp: 1, high: 102.1, low: 100.2, close: 102 });
  state = result.state;
  result = evaluateTradeManagement(state, { timestamp: 2, high: 103.1, low: 102.2, close: 103 });
  state = result.state;
  result = evaluateTradeManagement(state, { timestamp: 3, high: 104.1, low: 103.2, close: 104 });
  state = result.state;
  result = evaluateTradeManagement(state, { timestamp: 4, high: 106.1, low: 104.2, close: 106 });
  assert.equal(result.action, "TP4_EXIT");
  assert.equal(result.state.remainingFraction, 0);
  assert.equal(result.state.realizedR, 1.875);
});

test("after TP3, a tighter valid structural stop is adopted for a long trade", () => {
  let state = createTradeManagementState({ direction: "LONG", entry_price: 100, stop_loss: 98 });
  state = evaluateTradeManagement(state, { timestamp: 1, high: 102.1, low: 100.2, close: 102 }).state;
  state = evaluateTradeManagement(state, { timestamp: 2, high: 103.1, low: 102.2, close: 103 }).state;
  const third = evaluateTradeManagement(state, { timestamp: 3, high: 104.1, low: 103.2, close: 104 }, { structuralStop: 102.5 });
  assert.equal(third.action, "TP3");
  assert.equal(third.currentStop, 102.5);
});

test("after TP3, a tighter valid structural stop is adopted for a short trade", () => {
  let state = createTradeManagementState({ direction: "SHORT", entry_price: 100, stop_loss: 102 });
  state = evaluateTradeManagement(state, { timestamp: 1, high: 99.8, low: 97.8, close: 98 }).state;
  state = evaluateTradeManagement(state, { timestamp: 2, high: 97.8, low: 96.8, close: 97 }).state;
  const third = evaluateTradeManagement(state, { timestamp: 3, high: 96.8, low: 95.8, close: 96 }, { structuralStop: 97.5 });
  assert.equal(third.action, "TP3");
  assert.equal(third.currentStop, 97.5);
});

test("after TP1, a candle wick approaching the protective stop emits an exit warning", () => {
  const state = createTradeManagementState({ direction: "LONG", entry_price: 100, stop_loss: 98 });
  const first = evaluateTradeManagement(state, { timestamp: 1, high: 102.1, low: 100.2, close: 101.8 });
  const warning = evaluateTradeManagement(first.state, { timestamp: 2, high: 101.5, low: 100.2, close: 101.4 });
  assert.equal(warning.action, "EXIT_WARNING");
  assert.equal(warning.reason, "price_near_protective_stop");
});
