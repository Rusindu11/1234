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
