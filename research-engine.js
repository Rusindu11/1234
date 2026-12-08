/* CryptoAI PRO — point-in-time spot market research helpers. */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.MarketResearch = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, Number.isFinite(Number(v)) ? Number(v) : 0));
  const stamp = (v) => {
    const n = Number(v);
    if (Number.isFinite(n) && n > 0) return n >= 1e9 && n < 1e12 ? n * 1000 : n;
    const parsed = Date.parse(v);
    return Number.isFinite(parsed) ? parsed : 0;
  };

  function orderBookImbalance(bids, asks) {
    const notional = (levels) => (Array.isArray(levels) ? levels : []).slice(0, 50).reduce((sum, level) => {
      const price = Number(level && level[0]), size = Number(level && level[1]);
      return price > 0 && size > 0 && Number.isFinite(price * size) ? sum + price * size : sum;
    }, 0);
    const bidNotional = notional(bids), askNotional = notional(asks);
    const total = bidNotional + askNotional;
    if (!(total > 0)) return { ok: false, score: 0, bidNotional, askNotional, why: 'empty order book' };
    return { ok: true, score: clamp((bidNotional - askNotional) / total, -1, 1), bidNotional, askNotional };
  }

  function takerFlow(trades) {
    const rows = Array.isArray(trades) ? trades : [];
    let buyNotional = 0, sellNotional = 0, latestTs = 0, count = 0;
    rows.forEach((trade) => {
      const price = Number(trade && trade.price), size = Number(trade && trade.size);
      if (!(price > 0) || !(size > 0) || !Number.isFinite(price * size)) return;
      const side = String(trade.side || '').toLowerCase();
      if (side !== 'buy' && side !== 'sell') return;
      const value = price * size;
      if (side === 'buy') buyNotional += value; else sellNotional += value;
      latestTs = Math.max(latestTs, stamp(trade.ts));
      count++;
    });
    const total = buyNotional + sellNotional;
    if (!(total > 0)) return { ok: false, score: 0, buyNotional, sellNotional, latestTs, count, why: 'no valid trades' };
    return { ok: true, score: clamp((buyNotional - sellNotional) / total, -1, 1), buyNotional, sellNotional, latestTs, count };
  }

  function assess(book, flow, options) {
    options = options || {};
    const now = Number.isFinite(Number(options.now)) ? Number(options.now) : Date.now();
    const maxAgeMs = Math.max(1000, Number(options.maxAgeMs) || 60000);
    const ageMs = flow && Number(flow.latestTs) > 0 ? Math.max(0, now - Number(flow.latestTs)) : Infinity;
    const fresh = ageMs <= maxAgeMs;
    const ok = !!(book && book.ok && flow && flow.ok && fresh);
    const bookScore = book && book.ok ? clamp(book.score, -1, 1) : 0;
    const flowScore = flow && flow.ok ? clamp(flow.score, -1, 1) : 0;
    const reasons = [];
    if (!(book && book.ok)) reasons.push('order book unavailable');
    if (!(flow && flow.ok)) reasons.push('trade flow unavailable');
    if (!fresh) reasons.push('trade flow stale');
    return {
      ok, score: ok ? clamp(bookScore * 0.55 + flowScore * 0.45, -1, 1) : 0,
      bookScore, flowScore, ageMs, maxAgeMs,
      bidNotional: book ? book.bidNotional : 0, askNotional: book ? book.askNotional : 0,
      buyNotional: flow ? flow.buyNotional : 0, sellNotional: flow ? flow.sellNotional : 0,
      tradeCount: flow ? flow.count : 0, latestTs: flow ? flow.latestTs : 0, reasons,
    };
  }

  function marketBreadth(tickers, symbols, options) {
    options = options || {};
    const now = Number.isFinite(Number(options.now)) ? Number(options.now) : Date.now();
    const maxAgeMs = Math.max(1000, Number(options.maxAgeMs) || 120000);
    const available = (Array.isArray(symbols) ? symbols : []).map((symbol) => tickers && tickers[symbol]).filter((ticker) =>
      ticker && Number.isFinite(Number(ticker.chg)) && Number(ticker.ts) > 0 && now - Number(ticker.ts) <= maxAgeMs);
    if (!available.length) return { ok: false, score: 0, up: 0, down: 0, total: 0 };
    const up = available.filter((ticker) => Number(ticker.chg) > 0).length;
    const down = available.filter((ticker) => Number(ticker.chg) < 0).length;
    return { ok: true, score: clamp((up - down) / available.length, -1, 1), up, down, total: available.length };
  }

  function newsSentiment(items, options) {
    options = options || {};
    const now = Number(options.now) || Date.now(), maxAgeMs = Math.max(60_000, Number(options.maxAgeMs) || 24 * 60 * 60_000);
    const positive = /\b(approval|approved|adoption|breakthrough|bull|bullish|buy|partnership|record high|surge|upgrade|gains|inflow|rally|launch|growth|rise|uptrend)\b/gi;
    const negative = /\b(arrest|ban|breach|collapse|crash|bear|bearish|fraud|hack|lawsuit|liquidation|outflow|probe|rejection|risk|sell|stolen|suspend|sanction|decline|fall|downturn)\b/gi;
    const usable = (Array.isArray(items) ? items : []).map((item) => {
      const ts = stamp(item && (item.publishedAt || item.published_on || item.publishedAtUtc || item.time));
      const text = `${item && item.title || ''} ${item && item.body || ''}`.toLowerCase();
      return { ts, text };
    }).filter((item) => item.ts && item.ts <= now + 5 * 60_000 && now - item.ts <= maxAgeMs && item.text.trim());
    if (!usable.length) return { ok: false, score: 0, count: 0, capturedAt: now, reason: 'no fresh news items' };
    let pos = 0, neg = 0;
    usable.forEach(({ text }) => {
      pos += (text.match(positive) || []).length;
      neg += (text.match(negative) || []).length;
    });
    const score = pos + neg ? clamp((pos - neg) / (pos + neg), -1, 1) : 0;
    return { ok: true, score, count: usable.length, positiveHits: pos, negativeHits: neg, capturedAt: now };
  }

  function macroEventRisk(events, options) {
    options = options || {};
    const now = Number(options.now) || Date.now(), maxAgeMs = Math.max(60_000, Number(options.maxAgeMs) || 15 * 60_000);
    const capturedAt = Number(options.capturedAt) || 0;
    const rows = (Array.isArray(events) ? events : []).map((event) => ({
      title: String(event && (event.title || event.event || event.name) || ''),
      ts: stamp(event && (event.ts || event.date || event.datetime || event.dateTime || event.timestamp || event.time)),
      impact: String(event && (event.impact || event.importance || event.Impact) || '').toLowerCase(),
      currency: String(event && (event.currency || event.country || '')).toUpperCase(),
    })).filter((event) => event.title && event.ts && event.ts >= now - 15 * 60_000 && event.ts <= now + 7 * 24 * 60 * 60_000);
    if (!capturedAt || now - capturedAt > maxAgeMs) return { ok: false, score: 0, blocked: true, events: [], capturedAt, reason: 'macro calendar missing or stale' };
    if (!rows.length) return { ok: false, score: 0, blocked: true, events: 0, capturedAt, reason: 'macro calendar contains no valid events' };
    const upcoming = rows.filter((event) => event.ts >= now && /high|3|red|major/.test(event.impact)).sort((a, b) => a.ts - b.ts);
    const near = upcoming.filter((event) => event.ts - now <= (Number(options.blockWindowMs) || 60 * 60_000));
    const nearest = upcoming[0] || null;
    const untilMs = nearest ? nearest.ts - now : Infinity;
    const riskScore = near.length ? -0.55 : untilMs <= 6 * 60 * 60_000 ? -0.25 : untilMs <= 24 * 60 * 60_000 ? -0.1 : 0;
    return { ok: true, score: riskScore, blocked: near.length > 0, events: rows.length, highImpact: upcoming.length, nearest, capturedAt, reason: near.length ? 'high-impact event within one hour' : '' };
  }

  function onChainChange(currentTvl, history, options) {
    options = options || {};
    const now = Number(options.now) || Date.now(), capturedAt = Number(options.capturedAt) || 0;
    const current = Number(currentTvl);
    const rows = (Array.isArray(history) ? history : []).map((row) => ({ ts: stamp(row && (row.date || row.timestamp || row.ts)), tvl: Number(row && (row.tvl || row.totalLiquidityUSD || row.value)) })).filter((x) => x.ts && x.tvl > 0 && Number.isFinite(x.tvl));
    const past = rows.filter((x) => x.ts <= now - 20 * 60 * 60_000 && x.ts >= now - 28 * 60 * 60_000).sort((a, b) => Math.abs(a.ts - (now - 24 * 60 * 60_000)) - Math.abs(b.ts - (now - 24 * 60 * 60_000)))[0];
    if (!(current > 0) || !past || !capturedAt || now - capturedAt > (Number(options.maxAgeMs) || 30 * 60_000)) return { ok: false, score: 0, capturedAt, reason: 'on-chain TVL history unavailable or stale' };
    const changePct = (current / past.tvl - 1) * 100;
    return { ok: true, currentTvl: current, changePct, score: clamp(changePct / 8, -1, 1), capturedAt };
  }

  function fundamentalQuality(coin, options) {
    options = options || {};
    const now = Number(options.now) || Date.now(), capturedAt = Number(options.capturedAt) || 0;
    const cap = Number(coin && (coin.market_cap || coin.marketCap)), rank = Number(coin && (coin.market_cap_rank || coin.marketCapRank));
    const volume = Number(coin && (coin.total_volume || coin.totalVolume));
    const supply = Number(coin && (coin.circulating_supply || coin.circulatingSupply));
    const maxSupply = Number(coin && (coin.max_supply || coin.maxSupply));
    if (!(cap > 0) || !(volume > 0) || !capturedAt || now - capturedAt > (Number(options.maxAgeMs) || 60 * 60_000)) return { ok: false, score: 0, capturedAt, reason: 'fundamentals missing or stale' };
    const liquidity = clamp((Math.log10(Math.max(1e-6, volume / cap)) + 3) / 2, 0, 1); // 0.1% to 10% 24h turnover
    const rankScore = rank > 0 ? clamp(1 - Math.log10(rank) / 4, 0, 1) : 0.4;
    const dilution = maxSupply > 0 && supply > 0 ? clamp(1 - supply / maxSupply, 0, 1) : 0.25;
    const score = clamp((liquidity * 0.5 + rankScore * 0.35 + dilution * 0.15) * 2 - 1, -1, 1);
    return { ok: true, score, marketCap: cap, rank: rank || null, volume24h: volume, capturedAt };
  }

  function researchCoverage(report) {
    const feeds = report || {};
    const keys = ['news', 'macro', 'onchain', 'fundamentals'];
    const missing = keys.filter((key) => !(feeds[key] && feeds[key].ok));
    const eventBlocked = !!(feeds.macro && feeds.macro.ok && feeds.macro.blocked);
    return { ok: missing.length === 0 && !eventBlocked, missing, eventBlocked };
  }

  return { orderBookImbalance, takerFlow, assess, marketBreadth, newsSentiment, macroEventRisk, onChainChange, fundamentalQuality, researchCoverage };
});
