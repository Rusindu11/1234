/* CryptoAI PRO — independent, explainable paper-trading agents.
 * Pure JavaScript: no network access, no exchange orders. The app owns execution.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.TradingAgents = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  const STORAGE_KEY = 'cryptoai.agents.v1';
  const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, Number.isFinite(x) ? x : 0));
  const tanh = (x) => Math.tanh(Number.isFinite(x) ? x : 0);
  const last = (xs) => xs[xs.length - 1];
  const BASE_WEIGHT = {
    trend: 1.1, momentum: 0.95, reversion: 0.65, volume: 0.7,
    structure: 1.0, market: 0.55, breadth: 0.65, orderbook: 0.72, flow: 0.82,
    news: 0.45, macro: 0.5, onchain: 0.35, fundamentals: 0.35, anomaly: 0.55, adaptive: 0.9, patterns: 0.6,
  };

  function ema(xs, period) {
    if (!xs || xs.length < period) return null;
    let value = 0;
    for (let i = 0; i < period; i++) value += xs[i];
    value /= period;
    const alpha = 2 / (period + 1);
    for (let i = period; i < xs.length; i++) value = xs[i] * alpha + value * (1 - alpha);
    return value;
  }

  function readState() {
    try {
      if (typeof localStorage === 'undefined') return { outcomes: {} };
      const parsed = JSON.parse(localStorage.getItem(STORAGE_KEY) || '{}');
      return parsed && parsed.outcomes ? parsed : { outcomes: {} };
    } catch (_) { return { outcomes: {} }; }
  }
  let state = readState();
  function persist() {
    try { if (typeof localStorage !== 'undefined') localStorage.setItem(STORAGE_KEY, JSON.stringify(state)); } catch (_) { /* storage is optional */ }
  }

  function agent(id, label, score, confidence, why) {
    return { id, label, score: clamp(score, -1, 1), confidence: clamp(confidence, 0, 1), why: why || '' };
  }

  function analyze(candles, context) {
    context = context || {};
    if (!Array.isArray(candles) || candles.length < 60) {
      return { ok: false, bias: 0, score: 0, confidence: 0, regime: 'warming up', veto: false, agents: [], reasons: ['Need at least 60 candles'] };
    }
    const closes = candles.map((c) => Number(c.c));
    const highs = candles.map((c) => Number(c.h));
    const lows = candles.map((c) => Number(c.l));
    const volumes = candles.map((c) => Number(c.v) || 0);
    const price = last(closes);
    if (!(price > 0) || closes.some((x) => !Number.isFinite(x))) {
      return { ok: false, bias: 0, score: 0, confidence: 0, regime: 'invalid data', veto: true, agents: [], reasons: ['Invalid candle data'] };
    }

    const tr = [];
    for (let i = 1; i < candles.length; i++) {
      tr.push(Math.max(highs[i] - lows[i], Math.abs(highs[i] - closes[i - 1]), Math.abs(lows[i] - closes[i - 1])));
    }
    const atrWindow = tr.slice(-14);
    const atr = atrWindow.reduce((sum, x) => sum + x, 0) / Math.max(1, atrWindow.length);
    const atrPct = (atr / price) * 100;
    const e20 = ema(closes, 20), e50 = ema(closes, 50), e150 = ema(closes, 150);
    const rsiChanges = closes.slice(-15).slice(1).map((x, i) => x - closes[closes.length - 15 + i]);
    const gains = rsiChanges.reduce((s, x) => s + Math.max(0, x), 0);
    const losses = rsiChanges.reduce((s, x) => s + Math.max(0, -x), 0);
    const rsi = losses === 0 ? 100 : 100 - 100 / (1 + gains / Math.max(losses, 1e-12));
    const roc = (bars) => closes.length > bars ? ((price / closes[closes.length - 1 - bars]) - 1) * 100 : 0;
    const ema12 = ema(closes, 12), ema26 = ema(closes, 26);
    const macdAtr = atr > 0 && ema12 != null && ema26 != null ? (ema12 - ema26) / atr : 0;
    const sample = closes.slice(-20);
    const mean = sample.reduce((s, x) => s + x, 0) / sample.length;
    const sd = Math.sqrt(sample.reduce((s, x) => s + (x - mean) ** 2, 0) / sample.length) || 1e-12;
    const z = (price - mean) / sd;
    const recent = candles.slice(-21, -1);
    const recentHigh = Math.max(...recent.map((x) => x.h));
    const recentLow = Math.min(...recent.map((x) => x.l));
    const netMove = Math.abs(price - closes[closes.length - 31]);
    const pathLength = closes.slice(-31).slice(1).reduce((sum, x, i) => sum + Math.abs(x - closes[closes.length - 31 + i]), 0);
    const efficiency = pathLength > 0 ? clamp(netMove / pathLength, 0, 1) : 0;
    const regime = efficiency >= 0.38 ? 'trend' : 'range';
    const meanVolume = volumes.slice(-20).reduce((s, x) => s + x, 0) / Math.min(20, volumes.length);
    const volumeRatio = meanVolume > 0 ? last(volumes) / meanVolume : 1;
    const candle = last(candles);
    const candleRange = Math.max(Number(candle.h) - Number(candle.l), 1e-12);
    const body = (Number(candle.c) - Number(candle.o)) / candleRange;
    const pctChange24h = Number(context.btcChg) || 0;

    const agents = [];
    const trend = e20 != null && e50 != null ? tanh((e20 - e50) / Math.max(atr, price * 0.001) * 0.72 + (e50 - (e150 || e50)) / Math.max(atr * 2, price * 0.002) * 0.22) : 0;
    agents.push(agent('trend', 'Trend', trend, e150 == null ? 0.55 : 0.78, 'EMA structure'));

    const momentum = tanh((roc(6) * 0.14) + (roc(18) * 0.07) + macdAtr * 0.22 + ((rsi - 50) / 50) * 0.25);
    agents.push(agent('momentum', 'Momentum', momentum, 0.7, `RSI ${rsi.toFixed(0)} · ROC ${roc(6).toFixed(2)}%`));

    const reversion = tanh(-z * 0.52 - ((rsi - 50) / 50) * 0.22);
    agents.push(agent('reversion', 'Mean reversion', reversion, regime === 'range' ? 0.78 : 0.38, `Band z ${z.toFixed(2)} · ${regime} regime`));

    const volumeScore = tanh(body * Math.log(Math.max(0.1, volumeRatio)) * 1.1 + Math.sign(roc(3)) * Math.min(0.25, Math.max(0, volumeRatio - 1) * 0.12));
    agents.push(agent('volume', 'Volume/flow', volumeScore, clamp(0.35 + Math.min(1, volumeRatio) * 0.35, 0.35, 0.72), `Relative volume ${volumeRatio.toFixed(2)}×`));

    const breakout = price > recentHigh ? 0.85 : price < recentLow ? -0.85 : tanh((e20 - e50) / Math.max(atr, price * 0.001) * 0.22);
    agents.push(agent('structure', 'Structure', breakout, price > recentHigh || price < recentLow ? 0.85 : 0.58, price > recentHigh ? '20-bar high break' : price < recentLow ? '20-bar low break' : '20-bar range'));

    const marketScore = context.symbol === 'BTCUSDT' ? tanh(roc(6) * 0.1 + roc(18) * 0.05) : tanh(pctChange24h / 3.5) * 0.65;
    agents.push(agent('market', 'Market context', marketScore, context.symbol === 'BTCUSDT' ? 0.65 : 0.52, context.symbol === 'BTCUSDT' ? 'BTC trend' : `BTC 24h ${pctChange24h.toFixed(2)}%`));

    const breadth = context.marketBreadth;
    if (breadth && breadth.ok) {
      agents.push(agent('breadth', 'Market breadth', breadth.score, 0.62, `${breadth.up}/${breadth.total} supported pairs up`));
    }
    const micro = context.microstructure;
    if (micro && micro.ok) {
      agents.push(agent('orderbook', 'Order-book balance', micro.bookScore, 0.68, `bid/ask imbalance ${micro.bookScore >= 0 ? '+' : ''}${micro.bookScore.toFixed(2)}`));
      agents.push(agent('flow', 'Aggressor flow', micro.flowScore, 0.68, `taker flow ${micro.flowScore >= 0 ? '+' : ''}${micro.flowScore.toFixed(2)} · ${micro.tradeCount} trades`));
    }
    const external = context.externalResearch || {};
    if (external.news && external.news.ok) agents.push(agent('news', 'News pulse', external.news.score, 0.48, `${external.news.count} fresh headlines · ${external.news.positiveHits || 0} positive / ${external.news.negativeHits || 0} risk terms`));
    if (external.macro && external.macro.ok) {
      const next = external.macro.nearest;
      const why = external.macro.blocked ? 'high-impact event within one hour · entries vetoed' : next ? `${next.title} · scheduled event risk` : `${external.macro.events} calendar events · no near high-impact event`;
      agents.push(agent('macro', 'Macro event risk', external.macro.score, external.macro.highImpact ? 0.58 : 0.35, why));
    }
    if (external.onchain && external.onchain.ok) agents.push(agent('onchain', 'On-chain TVL', external.onchain.score, 0.42, `DeFi TVL 24h ${external.onchain.changePct >= 0 ? '+' : ''}${external.onchain.changePct.toFixed(2)}%`));
    if (external.fundamentals && external.fundamentals.ok) agents.push(agent('fundamentals', 'Fundamental quality', external.fundamentals.score, 0.38, `market-cap rank ${external.fundamentals.rank || '—'} · 24h volume / cap ${((external.fundamentals.volume24h / external.fundamentals.marketCap) * 100).toFixed(2)}%`));

    if (Number.isFinite(Number(context.brainScore))) {
      agents.push(agent('adaptive', 'Learning brain', Number(context.brainScore), 0.68, 'Online-adaptive factor weights'));
    }
    const patternResult = context.patterns && typeof context.patterns.detect === 'function' ? context.patterns.detect(candles) : null;
    if (patternResult) {
      const patternScore = clamp((Number(patternResult.bull) || 0) - (Number(patternResult.bear) || 0), -1, 1);
      agents.push(agent('patterns', 'Pattern library', patternScore, 0.55, `${(patternResult.hit || []).length} detected patterns`));
    }

    const lastChangePct = Math.abs(roc(1));
    const latestRangePct = ((Number(candle.h) - Number(candle.l)) / price) * 100;
    const crash = roc(3) <= -Math.max(2.8, atrPct * 2.2);
    const volatilityVeto = atrPct >= 5.5 || latestRangePct >= Math.max(7, atrPct * 4) || crash;
    const anomalyScore = -clamp(Math.max(0, atrPct - 2) / 6 + Math.max(0, latestRangePct - 2) / 8 + Math.max(0, volumeRatio - 3) / 12, 0, 1);
    agents.push(agent('anomaly', 'Regime / anomaly', anomalyScore, volatilityVeto ? 0.9 : 0.58, `ATR ${atrPct.toFixed(2)}% · last range ${latestRangePct.toFixed(2)}% · volume ${volumeRatio.toFixed(1)}×`));
    const weights = agents.map((a) => {
      const outcome = state.outcomes[a.id] || { wins: 0, losses: 0 };
      const samples = outcome.wins + outcome.losses;
      const accuracy = samples ? (outcome.wins + 2) / (samples + 4) : 0.5;
      const reliability = samples ? clamp(0.75 + (accuracy - 0.5) * 0.7, 0.55, 1.15) : 1;
      const regimeWeight = regime === 'trend' && a.id === 'reversion' ? 0.52 : regime === 'range' && a.id === 'reversion' ? 1.25 : 1;
      return (BASE_WEIGHT[a.id] || 0.5) * reliability * regimeWeight * a.confidence;
    });
    const sumWeight = weights.reduce((s, x) => s + x, 0) || 1;
    const weightedScore = agents.reduce((s, a, i) => s + a.score * weights[i], 0) / sumWeight;
    const absoluteScore = agents.reduce((s, a, i) => s + Math.abs(a.score) * weights[i], 0) / sumWeight;
    const agreement = absoluteScore > 0 ? clamp(Math.abs(weightedScore) / absoluteScore, 0, 1) : 0;
    const activeVotes = agents.filter((a) => Math.abs(a.score) >= 0.18);
    const sideVotes = activeVotes.filter((a) => Math.sign(a.score) === Math.sign(weightedScore)).length;
    const voteRatio = activeVotes.length ? sideVotes / activeVotes.length : 0;
    const confidence = Math.round(clamp((Math.abs(weightedScore) * 0.55 + agreement * 0.25 + voteRatio * 0.2) * 100, 0, 100));
    const threshold = context.threshold == null ? (regime === 'range' ? 0.24 : 0.2) : clamp(context.threshold, 0.14, 0.4);
    const researchVeto = context.requireMicrostructure === true && !(context.microstructure && context.microstructure.ok);
    const breadthVeto = context.requireMarketBreadth === true && !(context.marketBreadth && context.marketBreadth.ok && context.marketBreadth.total >= 3);
    const externalCoverage = context.externalResearch && context.MarketResearch
      ? context.MarketResearch.researchCoverage(context.externalResearch)
      : { ok: false, missing: ['news', 'macro', 'onchain', 'fundamentals'], eventBlocked: false };
    const externalVeto = context.requireExternalResearch === true && !externalCoverage.ok && !externalCoverage.eventBlocked;
    const macroEventVeto = externalCoverage.eventBlocked === true;
    const veto = volatilityVeto || researchVeto || breadthVeto || externalVeto || macroEventVeto;
    const bias = !veto && Math.abs(weightedScore) >= threshold && confidence >= 42 && sideVotes >= 2 ? Math.sign(weightedScore) : 0;
    const reasons = [];
    if (volatilityVeto) reasons.push(`Risk gate: volatility ${atrPct.toFixed(2)}% · sudden move ${lastChangePct.toFixed(2)}%`);
    if (researchVeto) reasons.push('Research gate: fresh order-book and trade-flow data required');
    if (breadthVeto) reasons.push('Research gate: fresh market breadth unavailable');
    if (externalVeto && externalCoverage.missing.length) reasons.push(`Research gate: fresh ${externalCoverage.missing.join(', ')} feed data required`);
    if (macroEventVeto) reasons.push('Macro event gate: high-impact event within one hour');
    if (bias) reasons.push(`${sideVotes}/${activeVotes.length} active agents agree · ${regime} market`);
    if (!bias && !veto) reasons.push(`Consensus ${weightedScore >= 0 ? '+' : ''}${weightedScore.toFixed(2)} / ${confidence}% confidence — wait`);
    return {
      ok: true, bias, score: weightedScore, confidence, agreement, regime, veto, atrPct,
      research: { required: context.requireMicrostructure === true, available: !!(context.microstructure && context.microstructure.ok), bookScore: context.microstructure && context.microstructure.bookScore, flowScore: context.microstructure && context.microstructure.flowScore, breadth: breadth && breadth.ok ? breadth : null, external: externalCoverage, feeds: external },
      agents: agents.map((a, i) => ({ ...a, weight: weights[i], vote: a.score >= 0.18 ? 1 : a.score <= -0.18 ? -1 : 0 })),
      votes: { active: activeVotes.length, aligned: sideVotes }, reasons,
      snapshot: { bias: Math.sign(weightedScore), scores: Object.fromEntries(agents.map((a) => [a.id, a.score])) },
    };
  }

  function learn(snapshot, pnl, fromHistory = false) {
    if (!snapshot || !snapshot.scores || !snapshot.bias) return;
    const outcome = Number(pnl) > 0 ? 1 : -1;
    for (const [id, score] of Object.entries(snapshot.scores)) {
      if (Math.abs(Number(score)) < 0.18) continue;
      const outcomeRecord = state.outcomes[id] || (state.outcomes[id] = { wins: 0, losses: 0 });
      if (Math.sign(Number(score)) === Math.sign(snapshot.bias) * outcome) outcomeRecord.wins++;
      else outcomeRecord.losses++;
      const n = outcomeRecord.wins + outcomeRecord.losses;
      if (n > 500) { outcomeRecord.wins = Math.round(outcomeRecord.wins * 0.9); outcomeRecord.losses = Math.round(outcomeRecord.losses * 0.9); }
    }
    state.trades = (state.trades || 0) + 1;
    if (fromHistory) state.historyTrades = (state.historyTrades || 0) + 1;
    state.netPnl = (state.netPnl || 0) + Number(pnl || 0);
    persist();
  }

  function trainHistory(candles, options) {
    options = options || {};
    const hold = Math.max(1, Math.min(48, Number(options.forward) || 12));
    const start = 160, end = candles.length - hold - 1;
    let signals = 0, profitable = 0;
    for (let i = start; i < end; i += 3) {
      const report = analyze(candles.slice(0, i + 1), options.context || {});
      if (!report.ok || report.veto || !report.bias) continue;
      const entry = candles[i].c, exit = candles[i + hold].c;
      const netPct = report.bias * ((exit - entry) / entry) * 100 - 0.3;
      learn(report.snapshot, netPct, true);
      signals++;
      if (netPct > 0) profitable++;
    }
    return { signals, profitable, accuracy: signals ? profitable / signals : 0, forwardBars: hold };
  }

  function stats() {
    const outcomes = {};
    for (const [id, value] of Object.entries(state.outcomes || {})) {
      const total = value.wins + value.losses;
      outcomes[id] = { wins: value.wins, losses: value.losses, accuracy: total ? value.wins / total : null };
    }
    return { trades: state.trades || 0, historyTrades: state.historyTrades || 0, netPnl: state.netPnl || 0, outcomes };
  }
  function reset() { state = { outcomes: {}, trades: 0, netPnl: 0 }; persist(); }
  return { analyze, learn, trainHistory, stats, reset, version: '1.0.0' };
});
