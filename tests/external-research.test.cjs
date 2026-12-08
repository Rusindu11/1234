const test = require('node:test');
const assert = require('node:assert/strict');
const Research = require('../research-engine.js');

test('news sentiment uses only fresh published headlines and returns bounded evidence', () => {
  const now = 2_000_000_000_000;
  const result = Research.newsSentiment([
    { title: 'Adoption surge after approval', published_on: (now - 60_000) / 1000 },
    { title: 'Exchange hack and crash risk', published_on: (now - 2 * 24 * 60 * 60_000) / 1000 },
  ], { now });
  assert.equal(result.ok, true);
  assert.equal(result.count, 1);
  assert.equal(result.score, 1);
  assert.equal(Research.newsSentiment([], { now }).ok, false);
});

test('macro feed freshness and high-impact event window can block a trade', () => {
  const now = Date.parse('2026-12-06T12:00:00Z');
  const events = [{ title: 'Rate decision', date: '2026-12-06T12:30:00Z', impact: 'high', currency: 'USD' }];
  const near = Research.macroEventRisk(events, { now, capturedAt: now, maxAgeMs: 600_000 });
  assert.equal(near.ok, true);
  assert.equal(near.blocked, true);
  assert.equal(near.score, -0.55);
  assert.equal(near.nearest.title, 'Rate decision');
  assert.equal(Research.macroEventRisk(events, { now, capturedAt: now - 900_000, maxAgeMs: 600_000 }).ok, false);
  assert.equal(Research.macroEventRisk([{ ...events[0], date: '2026-12-06T16:00:00Z' }], { now, capturedAt: now }).blocked, false);
  const providerShape = Research.macroEventRisk([{ name: 'CPI release', time: '2026-12-06T12:20:00Z', importance: 'high', country: 'US' }], { now, capturedAt: now });
  assert.equal(providerShape.ok, true);
  assert.equal(providerShape.blocked, true);
});

test('on-chain TVL and market fundamentals require fresh comparable data', () => {
  const now = 2_000_000_000_000;
  const onchain = Research.onChainChange(110, [
    { date: (now - 25 * 60 * 60_000) / 1000, tvl: 100 },
    { date: now / 1000, tvl: 110 },
  ], { now, capturedAt: now });
  assert.equal(onchain.ok, true);
  assert.ok(Math.abs(onchain.changePct - 10) < 1e-9);
  const fundamentals = Research.fundamentalQuality({ market_cap: 1_000_000, total_volume: 30_000, market_cap_rank: 25, circulating_supply: 80, max_supply: 100 }, { now, capturedAt: now });
  assert.equal(fundamentals.ok, true);
  assert.ok(fundamentals.score >= -1 && fundamentals.score <= 1);
  assert.equal(Research.fundamentalQuality({}, { now, capturedAt: now }).ok, false);
});

test('strict research coverage rejects missing feeds and blocked macro windows', () => {
  const feeds = { news: { ok: true }, macro: { ok: true, blocked: false }, onchain: { ok: true }, fundamentals: { ok: true } };
  assert.deepEqual(Research.researchCoverage(feeds), { ok: true, missing: [], eventBlocked: false });
  assert.deepEqual(Research.researchCoverage({ ...feeds, onchain: { ok: false } }).missing, ['onchain']);
  assert.equal(Research.researchCoverage({ ...feeds, macro: { ok: true, blocked: true } }).eventBlocked, true);
});
