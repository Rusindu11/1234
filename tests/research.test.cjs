const test = require('node:test');
const assert = require('node:assert/strict');
const Research = require('../research-engine.js');

test('order-book imbalance weights price times size and is bounded', () => {
  const result = Research.orderBookImbalance([[100, 3], [99, 2]], [[101, 1], [102, 1]]);
  assert.equal(result.ok, true);
  assert.ok(result.score > 0 && result.score <= 1);
  assert.equal(Research.orderBookImbalance([], []).ok, false);
});

test('taker-flow score follows aggressor buy and sell notional', () => {
  const result = Research.takerFlow([
    { price: 100, size: 2, side: 'buy', ts: 1000 },
    { price: 100, size: 1, side: 'sell', ts: 2000 },
  ]);
  assert.equal(result.ok, true);
  assert.ok(result.score > 0);
  assert.equal(result.latestTs, 2000);
  assert.equal(Research.takerFlow([]).ok, false);
});

test('research gate rejects missing or stale flow data', () => {
  const book = Research.orderBookImbalance([[100, 2]], [[101, 1]]);
  const flow = Research.takerFlow([{ price: 100, size: 1, side: 'buy', ts: 10_000 }]);
  assert.equal(Research.assess(book, flow, { now: 20_000, maxAgeMs: 60_000 }).ok, true);
  assert.equal(Research.assess(book, flow, { now: 100_000, maxAgeMs: 60_000 }).ok, false);
  assert.equal(Research.assess(book, null, { now: 20_000 }).ok, false);
});

test('market breadth ignores stale quotes and returns normalized breadth', () => {
  const result = Research.marketBreadth({
    A: { chg: 2, ts: 90_000 }, B: { chg: -1, ts: 90_000 }, C: { chg: 5, ts: 1 },
  }, ['A', 'B', 'C'], { now: 100_000, maxAgeMs: 20_000 });
  assert.equal(result.ok, true);
  assert.equal(result.total, 2);
  assert.equal(result.score, 0);
});
