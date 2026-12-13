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
test("ten pairs can enter on the same candle, use actual tick prices and pause independently", () => {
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
  const slots = [3, 25, 31, 4, 5, 6, 7, 8, 9, 10].map((price) => {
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
const Monitor = require("../web/monitor");
test("stream keeps unchanged markets, rejects stale messages and separates tickers from executions", () => {
  const m = new Monitor(
      () => ["BTCUSDT"],
      () => {},
    ),
    now = 1800000000000;
  m.pending = now - 1000;
  m.receive(
    { stream: "!miniTicker@arr", data: [{ s: "BTCUSDT", c: "50", E: now }] },
    now,
  );
  m.seed(
    [
      ["BTCUSDT", "49"],
      ["OTHER", "2"],
    ],
    now,
  );
  m.receive(
    {
      stream: "!miniTicker@arr",
      data: [{ s: "BTCUSDT", c: "48", E: now - 1000 }],
    },
    now,
  );
  assert.equal(m.quotes.get("BTCUSDT").price, 50);
  assert.equal(m.quotes.get("OTHER").price, 2);
  assert.equal(m.trades.size, 0);
  const msg = {
    stream: "btcusdt@aggTrade",
    data: { e: "aggTrade", s: "BTCUSDT", T: now, p: "51", a: 5 },
  };
  m.receive(msg, now + 16000);
  assert.equal(m.trades.size, 0);
  m.receive(msg, now);
  m.receive({ ...msg, data: { ...msg.data, a: 4, p: "36" } }, now);
  assert.equal(m.trades.get("BTCUSDT").price, 51);
  assert.equal(m.available(now + 6000), false);
  m.reset();
  assert.equal(m.trades.size, 0);
});
test("one connection covers the market and ten slots, with a single pending bulk snapshot and reconnect", () => {
  const old = global.WebSocket;
  const requests = [];
  const connections = [];
  global.WebSocket = class {
    constructor(url) {
      this.url = url;
      connections.push(this);
    }
    close() {
      this.onclose();
    }
  };
  try {
    const m = new Monitor(
      () => Array.from({ length: 10 }, (_, i) => "A" + i + "USDT"),
      (id) => requests.push(id),
    );
    const now = Date.now();
    m.tick(now);
    m.tick(now + 1000);
    assert.equal(requests.length, 1);
    assert.equal(connections.length, 1);
    assert.equal(connections[0].url.split("@aggTrade").length, 11);
    assert.match(connections[0].url, /!miniTicker@arr/);
    m.seed([["XUSDT", "3"]], now + 1100);
    m.tick(now + 2000);
    assert.equal(requests.length, 2);
    connections[0].close();
    m.tick(m.retry - 1);
    assert.equal(connections.length, 1);
    m.tick(m.retry);
    assert.equal(connections.length, 2);
    m.reset();
    assert.equal(m.available(), false);
  } finally {
    global.WebSocket = old;
  }
});
