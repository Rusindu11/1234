/* CryptoAI PRO — deterministic paper execution and portfolio risk sizing. */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.PaperExecution = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  const FEE_RATE = 0.001;       // 0.10% each side
  const SLIPPAGE_RATE = 0.0005; // modeled adverse 0.05% each market fill
  const clamp = (value, lo, hi) => Math.max(lo, Math.min(hi, Number.isFinite(Number(value)) ? Number(value) : lo));

  function fillPrice(price, direction, closing, market = true, slippageRate = SLIPPAGE_RATE) {
    const px = Number(price);
    if (!(px > 0) || !Number.isFinite(px)) return NaN;
    if (!market) return px;
    const dir = Number(direction) < 0 ? -1 : 1;
    const side = closing ? -dir : dir;
    return px * (1 + side * Math.max(0, Number(slippageRate) || 0));
  }

  function netPnl(position, marketPrice, options) {
    options = options || {};
    const dir = Number(position.direction || position.dir) < 0 ? -1 : 1;
    const entry = Number(position.entry), qty = Number(position.qty);
    const exit = fillPrice(marketPrice, dir, true, options.market !== false, options.slippageRate);
    if (!(entry > 0) || !(qty > 0) || !Number.isFinite(exit)) return 0;
    return (exit - entry) * qty * dir - (entry + exit) * qty * (Number(options.feeRate) >= 0 ? Number(options.feeRate) : FEE_RATE);
  }

  function roundTripCostPct(feeRate = FEE_RATE, slippageRate = SLIPPAGE_RATE) {
    return (Math.max(0, Number(feeRate) || 0) + Math.max(0, Number(slippageRate) || 0)) * 200;
  }

  function costFilter(rewardPct, options) {
    options = options || {};
    const multiple = Math.max(1, Number(options.multiple) || 2);
    const roundTripPct = roundTripCostPct(options.feeRate, options.slippageRate);
    const requiredRewardPct = roundTripPct * multiple;
    const projectedRewardPct = Math.max(0, Number(rewardPct) || 0);
    return { ok: projectedRewardPct >= requiredRewardPct, roundTripPct, requiredRewardPct, projectedRewardPct, multiple };
  }

  function drawdownPct(peakEquity, currentEquity) {
    const peak = Number(peakEquity), current = Number(currentEquity);
    if (!(peak > 0) || !Number.isFinite(current)) return 0;
    return Math.max(0, ((peak - current) / peak) * 100);
  }

  function exitReason(position, marketPrice, options) {
    options = options || {};
    const price = Number(marketPrice), dir = Number(position.direction || position.dir) < 0 ? -1 : 1;
    if (!(price > 0)) return null;
    if (position.sl && (dir > 0 ? price <= Number(position.sl) : price >= Number(position.sl))) return 'SL';
    if (position.tp && (dir > 0 ? price >= Number(position.tp) : price <= Number(position.tp))) return 'TP';
    const net = netPnl(position, price, options);
    const currentTime = Number.isFinite(Number(options.now)) ? Number(options.now) : Date.now();
    const openedAt = Number.isFinite(Number(position.ts)) ? Number(position.ts) : currentTime;
    const heldMs = Math.max(0, currentTime - openedAt);
    const maxHoldMs = Math.max(0, Number(options.maxHoldMs) || 0);
    const maxHoldLossPct = Math.max(0, Number(options.maxHoldLossPct) || 0);
    const lossFloor = (Number(position.qty) * Number(position.entry) * maxHoldLossPct) / 100;
    if (maxHoldMs > 0 && heldMs >= maxHoldMs && net <= -lossFloor) return 'brake';
    const minNetProfit = Math.max(0, Number(options.minNetProfit) || 0);
    if (net >= minNetProfit) return 'profit';
    return null;
  }

  function adaptiveExit(position, marketPrice, options) {
    options = options || {};
    const price = Number(marketPrice), entry = Number(position.entry);
    const dir = Number(position.direction || position.dir) < 0 ? -1 : 1;
    if (!(price > 0) || !(entry > 0)) return { reason: null, changed: false };

    const atrPct = Math.max(0.05, Number(options.atrPct) || Number(position.entryAtrPct) || 1);
    const riskDistance = Number(position.sl) > 0 ? Math.abs(entry - Number(position.sl)) : entry * atrPct * 1.5 / 100;
    const hardStop = Number(position.sl) > 0 ? Number(position.sl) : entry - dir * riskDistance;
    const addedStop = !(Number(position.sl) > 0);
    if (addedStop) position.sl = hardStop;
    if (dir > 0 ? price <= hardStop : price >= hardStop) {
      return { reason: 'SL', price: hardStop, changed: addedStop };
    }
    if (position.tp && (dir > 0 ? price >= Number(position.tp) : price <= Number(position.tp))) {
      return { reason: 'TP', price: Number(position.tp), changed: addedStop };
    }

    const net = netPnl(position, price, options);
    const now = Number.isFinite(Number(options.now)) ? Number(options.now) : Date.now();
    const age = Math.max(0, now - (Number(position.ts) || now));
    const maxHoldMs = Math.max(0, Number(options.maxHoldMs) || 0);
    const maxHoldLossPct = Math.max(0, Number(options.maxHoldLossPct) || 0);
    const lossFloor = Number(position.qty) * entry * maxHoldLossPct / 100;
    if (maxHoldMs > 0 && age >= maxHoldMs && net <= -lossFloor) return { reason: 'brake', price, changed: false };

    const consensusBias = Math.sign(Number(options.consensusBias) || 0);
    const minConfidence = Math.max(0, Number(options.minConfidence) || 65);
    if (consensusBias === -dir && Number(options.confidence) >= minConfidence) return { reason: 'signal', price, changed: false };

    const oldPeak = Number(position.peakPrice) || entry;
    const peak = dir > 0 ? Math.max(oldPeak, price) : Math.min(oldPeak, price);
    const changed = addedStop || peak !== oldPeak;
    position.peakPrice = peak;
    const favorableR = dir * (peak - entry) / riskDistance;
    const peakNet = netPnl(position, peak, options);
    const minNetProfit = Math.max(0, Number(options.minNetProfit) || 0);
    if (favorableR >= 1 && peakNet >= minNetProfit) position.trailArmed = true;

    if (!position.trailArmed) return { reason: null, changed };
    const trailGap = Math.max(entry * atrPct / 100 * 1.25, riskDistance * 0.75);
    const feeRate = options.feeRate == null ? FEE_RATE : Math.max(0, Number(options.feeRate) || 0);
    const slippageRate = options.slippageRate == null ? SLIPPAGE_RATE : Math.max(0, Number(options.slippageRate) || 0);
    const costBuffer = entry * (feeRate + slippageRate) * 2;
    const rawTrail = dir > 0 ? peak - trailGap : peak + trailGap;
    const trail = dir > 0
      ? Math.max(Number(position.sl) || -Infinity, entry + costBuffer, rawTrail)
      : Math.min(Number(position.sl) || Infinity, entry - costBuffer, rawTrail);
    const improved = !Number.isFinite(Number(position.trailStop)) || (dir > 0 ? trail > Number(position.trailStop) : trail < Number(position.trailStop));
    if (improved) position.trailStop = trail;
    const stop = Number(position.trailStop);
    if (Number.isFinite(stop) && (dir > 0 ? price <= stop : price >= stop)) {
      return { reason: 'trail', price: stop, changed: changed || improved, trailStop: stop, favorableR };
    }
    return { reason: null, changed: changed || improved, trailStop: Number.isFinite(stop) ? stop : null, favorableR };
  }

  function pearsonReturns(left, right, lookback) {
    const toMap = (candles) => {
      const rows = Array.isArray(candles) ? candles.filter((x) => Number(x && x.c) > 0) : [];
      const map = new Map();
      rows.forEach((row, index) => map.set(Number.isFinite(Number(row.t)) ? Number(row.t) : index, Number(row.c)));
      return map;
    };
    const a = toMap(left), b = toMap(right);
    const keys = [...a.keys()].filter((key) => b.has(key)).sort((x, y) => x - y).slice(-(Math.max(20, Number(lookback) || 60) + 1));
    const x = [], y = [];
    for (let i = 1; i < keys.length; i++) {
      const px = a.get(keys[i - 1]), nx = a.get(keys[i]), py = b.get(keys[i - 1]), ny = b.get(keys[i]);
      if (px > 0 && py > 0 && nx > 0 && ny > 0) { x.push(nx / px - 1); y.push(ny / py - 1); }
    }
    if (x.length < 20) return null;
    const mx = x.reduce((s, v) => s + v, 0) / x.length, my = y.reduce((s, v) => s + v, 0) / y.length;
    let covariance = 0, vx = 0, vy = 0;
    for (let i = 0; i < x.length; i++) { const dx = x[i] - mx, dy = y[i] - my; covariance += dx * dy; vx += dx * dx; vy += dy * dy; }
    return vx > 0 && vy > 0 ? clamp(covariance / Math.sqrt(vx * vy), -1, 1) : 0;
  }

  function portfolioCorrelation(candidateCandles, heldPositions, candlesBySymbol, options) {
    options = options || {};
    const threshold = clamp(options.threshold == null ? 0.88 : options.threshold, 0.5, 0.99);
    const lookback = Math.max(20, Number(options.lookback) || 60);
    const rows = (Array.isArray(heldPositions) ? heldPositions : []).filter((p) => p && p.sym && p.sym !== options.candidateSymbol);
    const correlations = [], missing = [];
    rows.forEach((position) => {
      const peer = candlesBySymbol && candlesBySymbol[position.sym];
      const value = peer ? pearsonReturns(candidateCandles, peer, lookback) : null;
      if (value == null) missing.push(position.sym);
      else correlations.push({ symbol: position.sym, correlation: value, high: value >= threshold });
    });
    const maxPositive = correlations.reduce((max, x) => Math.max(max, x.correlation), -1);
    return {
      ok: missing.length === 0,
      blocked: correlations.some((x) => x.high),
      threshold, lookback, maxPositive,
      correlations, missing,
    };
  }

  function monteCarlo(tradeReturns, options) {
    options = options || {};
    const returns = (Array.isArray(tradeReturns) ? tradeReturns : []).map(Number).filter((x) => Number.isFinite(x) && x > -1);
    if (returns.length < 5) return { ok: false, reason: 'need at least five completed trades' };
    const runs = Math.max(100, Math.min(10000, Math.floor(Number(options.runs) || 1000)));
    const horizon = Math.max(1, Math.min(returns.length * 4, Math.floor(Number(options.horizon) || returns.length)));
    let seed = (Number(options.seed) >>> 0) || 0x9e3779b9;
    const random = () => { seed ^= seed << 13; seed ^= seed >>> 17; seed ^= seed << 5; return (seed >>> 0) / 4294967296; };
    const endings = [], drawdowns = [];
    for (let run = 0; run < runs; run++) {
      let equity = 1, peak = 1, maxDd = 0;
      for (let i = 0; i < horizon; i++) {
        equity *= 1 + returns[Math.floor(random() * returns.length)];
        peak = Math.max(peak, equity);
        maxDd = Math.max(maxDd, peak > 0 ? (peak - equity) / peak : 1);
      }
      endings.push(equity); drawdowns.push(maxDd);
    }
    const quantile = (values, q) => { const sorted = values.slice().sort((a, b) => a - b); return sorted[Math.min(sorted.length - 1, Math.floor(q * (sorted.length - 1)))]; };
    return {
      ok: true, runs, horizon,
      endingP05Pct: (quantile(endings, 0.05) - 1) * 100,
      endingMedianPct: (quantile(endings, 0.5) - 1) * 100,
      endingP95Pct: (quantile(endings, 0.95) - 1) * 100,
      maxDrawdownP95Pct: quantile(drawdowns, 0.95) * 100,
      lossProbabilityPct: endings.filter((x) => x < 1).length / runs * 100,
    };
  }

  function performanceDrift(tradeReturns, options) {
    options = options || {};
    const values = (Array.isArray(tradeReturns) ? tradeReturns : []).map(Number).filter(Number.isFinite);
    const window = Math.max(5, Math.floor(Number(options.window) || 20));
    if (values.length < window * 2) return { ok: false, degraded: false, required: window * 2, trades: values.length };
    const prior = values.slice(-(window * 2), -window), recent = values.slice(-window);
    const mean = (xs) => xs.reduce((sum, x) => sum + x, 0) / xs.length;
    const priorMean = mean(prior), recentMean = mean(recent), minDrop = Math.max(0, Number(options.minDrop) || 0.002);
    return { ok: true, degraded: recentMean < priorMean - minDrop, priorMeanPct: priorMean * 100, recentMeanPct: recentMean * 100, deltaPct: (recentMean - priorMean) * 100, window };
  }

  function sizeOrder(options) {
    options = options || {};
    const equity = Math.max(0, Number(options.equity) || 0);
    const riskPct = clamp(options.riskPct == null ? 0.5 : options.riskPct, 0.1, 2);
    const exposurePct = clamp(options.maxExposurePct == null ? 15 : options.maxExposurePct, 1, 30);
    const stopPct = Math.max(0.1, Number(options.stopPct) || 0.8);
    const feeRate = Math.max(0, Number(options.feeRate) || FEE_RATE);
    const slippageRate = Math.max(0, Number(options.slippageRate) || SLIPPAGE_RATE);
    const riskBudget = equity * riskPct / 100;
    const costsPct = roundTripCostPct(feeRate, slippageRate);
    const riskNotional = riskBudget / ((stopPct + costsPct) / 100);
    const maxExposure = equity * exposurePct / 100;
    const exposureRemaining = Math.max(0, maxExposure - Math.max(0, Number(options.existingExposure) || 0));
    const cashCap = Math.max(0, (Number(options.cash) || 0) / (1 + feeRate + slippageRate));
    const requestedCap = Math.max(0, Number(options.sizeCap) || 0);
    const amount = Math.max(0, Math.min(requestedCap, riskNotional, exposureRemaining, cashCap));
    return { amount, equity, riskBudget, riskNotional, maxExposure, exposureRemaining, cashCap, riskPct, exposurePct };
  }

  return { FEE_RATE, SLIPPAGE_RATE, fillPrice, netPnl, exitReason, adaptiveExit, roundTripCostPct, costFilter, drawdownPct, pearsonReturns, portfolioCorrelation, monteCarlo, performanceDrift, sizeOrder };
});
