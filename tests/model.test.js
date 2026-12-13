const test = require("node:test"),
  assert = require("node:assert/strict");
const { predict, step } = require("../web/model");
test("trend, flat and invalid input", () => {
  const p = Array.from({ length: 500 }, (_, i) => i + 1);
  assert.equal(predict(p).signal, "BUY");
  assert.equal(predict(p.reverse()).signal, "SELL");
  assert.equal(predict(p.fill(22)).signal, "HOLD");
  assert.throws(() => predict(p.fill(NaN)));
});
test("single position, fees, duplicate and old candles", () => {
  const w = { cash: 1000, position: 0, last: 0, log: [] };
  step(w, 100, 1, "BUY");
  step(w, 100, 2, "BUY");
  step(w, 120, 2, "SELL");
  step(w, 120, 1, "SELL");
  assert.equal(w.cash, 990);
  assert.equal(w.log.length, 1);
  step(w, 100, 3, "SELL");
  assert.equal(w.position, 0);
  assert.equal(w.cash, 999.98001);
});
const { freshFeed, updateFeed, paperTick } = require("../web/model");
test("three pairs can enter on the same candle, use actual tick prices and pause independently", () => {
  const now = 1800000010000;
  const bars = Array.from({ length: 300 }, (_, i) => [
    0,
    0,
    0,
    0,
    i + 1,
    0,
    now - 10001 - 300000 * (299 - i),
  ]);
  const slots = [3, 25, 31].map((price) => {
    const f = {
      stamp: 0,
      running: true,
      wallet: { position: 0, cash: 1000, last: 0, log: [] },
    };
    updateFeed(f, now - 500, price, bars, now);
    assert.ok(paperTick(f, now));
    assert.equal(f.wallet.position, 9.99 / price);
    assert.ok(!paperTick(f, now));
    return f;
  });
  slots[0].trade = 0;
  assert.equal(freshFeed(slots[0], now), false);
  assert.equal(freshFeed(slots[1], now), true);
  assert.ok(!freshFeed(slots[2], now + 15000));
  assert.throws(() => updateFeed(slots[1], now - 16000, 25, null, now));
  assert.throws(() => updateFeed(slots[1], now + 1, 25, null, now));
  assert.throws(() => updateFeed(slots[1], now, 0, null, now));
  assert.throws(() => updateFeed(slots[1], now, 25, bars.slice(0, -1), now));
});
