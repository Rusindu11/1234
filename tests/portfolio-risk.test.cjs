const test = require('node:test');
const assert = require('node:assert/strict');
const Execution = require('../execution-engine.js');

function priceSeries(returns) {
  let close = 100;
  return returns.map((ret, i) => {
    const previous = close;
    close *= 1 + ret;
    return { t: i * 60_000, o: previous, h: Math.max(previous, close), l: Math.min(previous, close), c: close, v: 1 };
  });
}
const commonReturns = Array.from({ length: 80 }, (_, i) => Math.sin(i * 0.39) * 0.01 + Math.cos(i * 0.17) * 0.003);

test('spot portfolio correlation identifies high positive co-movement, not inverse diversification', () => {
  const candidate = priceSeries(commonReturns);
  const same = priceSeries(commonReturns);
  const inverse = priceSeries(commonReturns.map((x) => -x));
  assert.ok(Execution.pearsonReturns(candidate, same, 60) > 0.999);
  assert.ok(Execution.pearsonReturns(candidate, inverse, 60) < -0.999);
  const report = Execution.portfolioCorrelation(candidate, [{ sym: 'ETHUSDT' }], { ETHUSDT: same }, { threshold: 0.9 });
  assert.equal(report.blocked, true);
  const hedge = Execution.portfolioCorrelation(candidate, [{ sym: 'ETHUSDT' }], { ETHUSDT: inverse }, { threshold: 0.9 });
  assert.equal(hedge.blocked, false);
  assert.equal(Execution.portfolioCorrelation(candidate, [{ sym: 'SOLUSDT' }], {}, {}).ok, false);
});

test('Monte Carlo resamples realized net trade returns deterministically and returns downside statistics', () => {
  const returns = [0.02, -0.015, 0.01, -0.005, 0.004, 0.012, -0.02, 0.008];
  const a = Execution.monteCarlo(returns, { runs: 300, horizon: 40, seed: 7 });
  const b = Execution.monteCarlo(returns, { runs: 300, horizon: 40, seed: 7 });
  assert.equal(a.ok, true);
  assert.deepEqual(a, b);
  assert.ok(a.endingP05Pct <= a.endingMedianPct && a.endingMedianPct <= a.endingP95Pct);
  assert.ok(a.maxDrawdownP95Pct >= 0 && a.lossProbabilityPct >= 0 && a.lossProbabilityPct <= 100);
  assert.equal(Execution.monteCarlo([0.1, -0.1], {}).ok, false);
});

test('walk-forward drift monitor flags a sustained drop in recent per-trade returns', () => {
  const stable = Execution.performanceDrift(Array(40).fill(0.01), { window: 20 });
  const drifted = Execution.performanceDrift([...Array(20).fill(0.01), ...Array(20).fill(-0.01)], { window: 20 });
  assert.equal(stable.ok, true);
  assert.equal(stable.degraded, false);
  assert.equal(drifted.degraded, true);
  assert.equal(Execution.performanceDrift([0.01, -0.01], { window: 20 }).ok, false);
});
