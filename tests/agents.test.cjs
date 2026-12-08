const test = require('node:test');
const assert = require('node:assert/strict');
const Agents = require('../agent-engine.js');

function candles(count = 260) {
  return Array.from({ length: count }, (_, i) => {
    const c = 200 + i * 0.13 + Math.sin(i / 8) * 1.4 + Math.cos(i / 3) * 0.25;
    const prev = i ? 200 + (i - 1) * 0.13 + Math.sin((i - 1) / 8) * 1.4 + Math.cos((i - 1) / 3) * 0.25 : c - 0.1;
    return { t: i * 60_000, o: prev, h: Math.max(prev, c) + 0.45, l: Math.min(prev, c) - 0.45, c, v: 100 + (i % 13) * 7 };
  });
}

test('agent committee combines independent signals with bounded consensus', () => {
  const report = Agents.analyze(candles(), { symbol: 'ETHUSDT', btcChg: 0.8, brainScore: 0.3 });
  assert.equal(report.ok, true);
  assert.ok(report.agents.length >= 7);
  assert.ok(Number.isFinite(report.score) && report.score >= -1 && report.score <= 1);
  assert.ok(report.confidence >= 0 && report.confidence <= 100);
  assert.ok(['trend', 'range'].includes(report.regime));
  assert.equal(report.veto, false);
});

test('high-volatility risk guard blocks new entries', () => {
  const bars = candles();
  const last = bars[bars.length - 1];
  bars[bars.length - 1] = { ...last, h: last.c * 1.06, l: last.c * 0.94 };
  const report = Agents.analyze(bars, { symbol: 'BTCUSDT' });
  assert.equal(report.veto, true);
  assert.equal(report.bias, 0);
  assert.ok(report.agents.some((agent) => agent.id === 'anomaly' && agent.score < 0));
});

test('historical walk-forward training only learns from completed future bars', () => {
  Agents.reset();
  const result = Agents.trainHistory(candles(), { forward: 8 });
  assert.ok(Number.isFinite(result.accuracy));
  assert.ok(result.signals >= 0);
  assert.equal(result.forwardBars, 8);
  Agents.reset();
});

test('agent outcomes update local reliability statistics', () => {
  Agents.reset();
  const before = Agents.stats();
  Agents.learn({ bias: 1, scores: { trend: 0.7, momentum: 0.4, reversion: -0.6 } }, 12);
  const after = Agents.stats();
  assert.equal(after.trades, before.trades + 1);
  assert.equal(after.outcomes.trend.wins, 1);
  assert.equal(after.outcomes.momentum.wins, 1);
  assert.equal(after.outcomes.reversion.losses, 1);
  Agents.reset();
});

test('AI research gate abstains unless fresh order-book and taker-flow evidence is available', () => {
  const result = Agents.analyze(candles(), { symbol: 'ETHUSDT', requireMicrostructure: true, microstructure: { ok: false } });
  assert.equal(result.veto, true);
  assert.equal(result.bias, 0);
  assert.match(result.reasons.join(' '), /order-book and trade-flow/);
});

test('Arena profile allows missing optional research feeds but preserves the high-impact macro veto', () => {
  const feeds = { news: { ok: true, score: 0.3, count: 2 }, macro: { ok: true, score: -0.25, blocked: false, highImpact: 1, nearest: { title: 'Rate decision' } }, onchain: { ok: true, score: 0.1, changePct: 0.8 }, fundamentals: { ok: true, score: 0.2, rank: 20, volume24h: 400, marketCap: 1000 } };
  const base = { symbol: 'BTCUSDT', externalResearch: feeds, MarketResearch: require('../research-engine.js'), requireExternalResearch: false };
  const missing = Agents.analyze(candles(), { ...base, externalResearch: { ...feeds, news: { ok: false } } });
  assert.equal(missing.veto, false);
  assert.ok(missing.research.external.missing.includes('news'));
  const strictMissing = Agents.analyze(candles(), { ...base, requireExternalResearch: true, externalResearch: { ...feeds, news: { ok: false } } });
  assert.equal(strictMissing.veto, true);
  assert.match(strictMissing.reasons.join(' '), /fresh news feed data required/);
  const event = Agents.analyze(candles(), { ...base, externalResearch: { ...feeds, macro: { ok: true, score: -0.55, blocked: true, highImpact: 1, nearest: { title: 'Rate decision' } } } });
  assert.equal(event.veto, true);
  assert.match(event.reasons.join(' '), /high-impact event within one hour/);
  assert.ok(event.agents.some((agent) => agent.id === 'fundamentals'));
  assert.ok(event.agents.some((agent) => agent.id === 'macro' && agent.score === -0.55));
});

test('the risk layer abstains if market history is insufficient', () => {
  const report = Agents.analyze(candles(24));
  assert.equal(report.ok, false);
  assert.equal(report.bias, 0);
});
