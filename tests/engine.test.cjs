const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const html = fs.readFileSync(new URL('../index.html', `file://${__filename}`), 'utf8');
const scripts = [...html.matchAll(/<script[^>]*>([\s\S]*?)<\/script>/gi)].map((match) => match[1]);
const loadModule = (source) => {
  const sandbox = { module: { exports: {} }, console };
  vm.runInNewContext(source, sandbox, { timeout: 1000 });
  return sandbox.module.exports;
};
const TA = loadModule(scripts[0]);
const Patterns = loadModule(scripts[1]);
const Brain = loadModule(scripts[2]);

function makeCandles(count = 260) {
  return Array.from({ length: count }, (_, i) => {
    const close = 100 + i * 0.16 + Math.sin(i / 7) * 2.4 + Math.sin(i / 2.5) * 0.35;
    const open = i ? (100 + (i - 1) * 0.16 + Math.sin((i - 1) / 7) * 2.4 + Math.sin((i - 1) / 2.5) * 0.35) : close - 0.2;
    return { t: i * 60_000, o: open, h: Math.max(open, close) + 0.7, l: Math.min(open, close) - 0.7, c: close, v: 100 + (i % 11) * 8 };
  });
}

test('technical-analysis indicators return bounded, finite output', () => {
  const candles = makeCandles();
  const report = TA.analyze(candles);
  assert.equal(report.ok, true);
  assert.ok(['BUY', 'SELL', 'NEUTRAL'].includes(report.verdict));
  assert.ok(Number.isFinite(report.score));
  assert.ok(report.confidence >= 0 && report.confidence <= 100);
  const bt = TA.backtest(candles, { minScore: 8 });
  assert.ok(bt.trades >= 0);
  assert.ok(Number.isFinite(bt.pnlPct));
  assert.ok(Number.isFinite(bt.maxDD));
});

test('learning brain produces finite features and decisions', () => {
  const candles = makeCandles();
  const features = Brain.features(candles, { symbol: 'BTCUSDT' });
  assert.ok(features && Object.keys(features).length > 0);
  const decision = Brain.decide(features);
  assert.ok(Number.isFinite(decision.score));
  assert.ok([-1, 0, 1].includes(decision.bias));
  const before = Brain.stats().n;
  Brain.learn(features, 1);
  assert.equal(Brain.stats().n, before + 1);
  Brain.reset();
});

test('pattern detector accepts market candles and safety copy is present', () => {
  const hits = Patterns.detect(makeCandles());
  assert.ok(hits && Array.isArray(hits.hit));
  assert.match(html, /Paper fills are simulated; market data may be live/);
  assert.match(html, /app\.safetyMainnet/);
  assert.match(html, /LIVE MAINNET: confirmed orders use real funds/);
  assert.match(html, /No native background service in this build/);
});
