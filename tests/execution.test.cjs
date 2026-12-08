const test = require('node:test');
const assert = require('node:assert/strict');
const Execution = require('../execution-engine.js');

test('market paper fills apply adverse slippage in the correct direction', () => {
  assert.ok(Execution.fillPrice(100, 1, false) > 100);
  assert.ok(Execution.fillPrice(100, 1, true) < 100);
  assert.ok(Execution.fillPrice(100, -1, false) < 100);
  assert.ok(Execution.fillPrice(100, -1, true) > 100);
  assert.equal(Execution.fillPrice(100, 1, false, false), 100);
});

test('paper P&L includes both sides fees and closing slippage', () => {
  const entry = Execution.fillPrice(100, 1, false);
  const pnl = Execution.netPnl({ dir: 1, qty: 1, entry }, 100);
  assert.ok(pnl < 0);
  assert.ok(Math.abs(pnl + 0.30005) < 0.002);
});

test('adaptive exit lets a profitable trend run, trails a gain, and cuts on hard stop or consensus reversal', () => {
  const position = { dir: 1, entry: 100, qty: 1, sl: 98.5, ts: 1000, entryAtrPct: 1, peakPrice: 100 };
  const opts = { feeRate: 0, slippageRate: 0, atrPct: 1, now: 2000, minNetProfit: 0.1, maxHoldMs: 0, maxHoldLossPct: 0 };
  const run = Execution.adaptiveExit(position, 101.5, opts);
  assert.equal(run.reason, null);
  assert.equal(position.trailArmed, true);
  assert.ok(position.trailStop > 100);
  const retrace = Execution.adaptiveExit(position, position.trailStop - 0.01, opts);
  assert.equal(retrace.reason, 'trail');
  const stop = Execution.adaptiveExit({ ...position, trailArmed: false, trailStop: null }, 98, opts);
  assert.equal(stop.reason, 'SL');
  const reversal = Execution.adaptiveExit({ ...position, trailArmed: false, trailStop: null }, 100, { ...opts, consensusBias: -1, confidence: 80 });
  assert.equal(reversal.reason, 'signal');
});

test('minimum-net-profit exit closes a winning trade while retaining stop-loss and brake exits', () => {
  const position = { dir: 1, entry: 100, qty: 1, tp: 120, sl: 95, ts: 1000 };
  const options = { feeRate: 0, slippageRate: 0, minNetProfit: 0.1, now: 2000, maxHoldMs: 0, maxHoldLossPct: 0 };
  assert.equal(Execution.exitReason(position, 101, options), 'profit');
  assert.equal(Execution.exitReason(position, 94, options), 'SL');
  assert.equal(Execution.exitReason(position, 98, options), null);
});

test('two-times-cost filter requires reward to exceed modeled round-trip friction', () => {
  const costs = Execution.roundTripCostPct(0.001, 0.0005);
  assert.ok(Math.abs(costs - 0.3) < 1e-12);
  assert.equal(Execution.costFilter(0.59, { feeRate: 0.001, slippageRate: 0.0005 }).ok, false);
  assert.equal(Execution.costFilter(0.6, { feeRate: 0.001, slippageRate: 0.0005 }).ok, true);
});

test('drawdown guard reports loss from peak equity and never returns negative drawdown', () => {
  assert.equal(Execution.drawdownPct(10000, 9000), 10);
  assert.equal(Execution.drawdownPct(10000, 11000), 0);
  assert.equal(Execution.drawdownPct(0, 100), 0);
});

test('sizing respects risk, notional, cash, and total exposure limits', () => {
  const riskLimited = Execution.sizeOrder({ equity: 10_000, cash: 10_000, riskPct: 2, stopPct: 10, sizeCap: 2_000, maxExposurePct: 30 });
  assert.ok(riskLimited.amount <= riskLimited.riskNotional);
  assert.ok(Math.abs(riskLimited.amount - riskLimited.riskNotional) < 0.001);
  const exposureLimited = Execution.sizeOrder({ equity: 10_000, cash: 10_000, riskPct: 2, stopPct: 0.8, sizeCap: 2_000, maxExposurePct: 15, existingExposure: 14_950 });
  assert.ok(exposureLimited.amount <= 50);
  const cashLimited = Execution.sizeOrder({ equity: 10_000, cash: 20, riskPct: 2, stopPct: 0.8, sizeCap: 2_000, maxExposurePct: 30 });
  assert.ok(cashLimited.amount < 20);
});
