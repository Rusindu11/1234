const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');

const bridge = fs.readFileSync('android-src/com/cryptoai/pro/SecureTradingBridge.java', 'utf8');
const app = fs.readFileSync('index.html', 'utf8');
const androidSetup = fs.readFileSync('scripts/prepare-android.mjs', 'utf8');
const serviceWorker = fs.readFileSync('service-worker.js', 'utf8');
const workflow = fs.readFileSync('.github/workflows/android-apk.yml', 'utf8');
const capacitorConfig = JSON.parse(fs.readFileSync('capacitor.config.json', 'utf8'));

test('Android bridge stores exchange credentials with an Android Keystore AES-GCM key', () => {
  assert.match(bridge, /AndroidKeyStore/);
  assert.match(bridge, /AES\/GCM\/NoPadding/);
  assert.match(bridge, /SecureTradingBridge\(BridgeActivity activity\)/);
  assert.match(bridge, /jsonValueString\(object\.get\(key\)\)/);
  assert.doesNotMatch(bridge, /JSONObject\.valueToString/);
  assert.match(androidSetup, /android:allowBackup="false"/);
});

test('fresh live app uses a distinct Android package and clear startup identity', () => {
  assert.equal(capacitorConfig.appId, 'com.cryptoai.pro.live');
  assert.equal(capacitorConfig.appName, 'CryptoAI PRO Live');
  assert.match(androidSetup, /appId\.replaceAll\('\.', '\/'\)/);
  assert.match(androidSetup, /package \$\{appId\}/);
  assert.match(androidSetup, /applicationId.*\$\{appId\}/);
  assert.match(app, /CryptoAI PRO Live · com\.cryptoai\.pro\.live/);
  assert.match(bridge, /android-secure-bridge-2\.2-rest-1s/);
});

test('APK startup invalidates cached web shells and uses increasing Android version codes', () => {
  assert.match(serviceWorker, /cryptoai-shell-v22/);
  assert.match(androidSetup, /ANDROID_VERSION_CODE/);
  assert.match(androidSetup, /versionCode \$\{requestedVersionCode\}/);
  assert.match(workflow, /ANDROID_VERSION_CODE: \$\{\{ github\.run_number \}\}/);
});

test('public market-data GETs tolerate Android WebView origins but remain HTTPS exchange-allowlisted', () => {
  const publicGet = bridge.slice(bridge.indexOf('@JavascriptInterface public String httpGet'), bridge.indexOf('@JavascriptInterface public String httpPost'));
  assert.match(publicGet, /publicRequest\("GET", address/);
  assert.doesNotMatch(publicGet, /isTrustedAppPage\(\)/);
  assert.match(bridge, /isAllowedHost\(url\.getHost\(\), method\.equals\("GET"\)\)/);
  for (const host of ['h.equals("api.binance.com")', 'h.equals("api.bybit.com")', 'h.equals("www.okx.com")']) assert.ok(bridge.includes(host));
});

test('signed trading endpoints are explicitly restricted to spot balance/order operations', () => {
  for (const route of ['/api/v3/account', '/api/v3/openOrders', '/api/v3/order', '/v5/account/wallet-balance', '/v5/order/realtime', '/v5/order/create', '/v5/order/cancel']) {
    assert.ok(bridge.includes(route), `missing expected spot route ${route}`);
  }
  assert.doesNotMatch(bridge, /path\.startsWith\("\/api\/v3\/"\)/);
  assert.doesNotMatch(bridge, /path\.startsWith\("\/v5\/"\)/);
  assert.match(bridge, /confirmOrder\(testnet, exchange, params\)/);
  assert.match(bridge, /MAINNET — REAL FUNDS AT RISK/);
  assert.match(bridge, /if \(!isTrustedAppPage\(\)\) return error\("Trading bridge is available only to the installed app"\)/);
  assert.match(bridge, /validSpotOrder\(exchange, params\)/);
  assert.match(bridge, /quotePrice/);
  assert.match(bridge, /params\.remove\("quotePrice"\)/);
});

test('market data is live-only: no synthetic fallback, retries while offline, and clears stale quotes', () => {
  assert.doesNotMatch(app, /function demoInit\(|function demoTick\(|function demoCandles\(|state\.dataMode = "demo"/);
  assert.match(app, /return \[\];/);
  const startData = app.slice(app.indexOf('async function startData()'), app.indexOf('function startStream()'));
  assert.match(startData, /state\.dataMode = "off"/);
  assert.match(startData, /state\.klines = state\.dataMode === "live" \?/);
  const timersStart = app.indexOf('function startTimers()');
  const timersEnd = app.indexOf('/* --------------------------------------------------------------- connection */', timersStart);
  const timers = app.slice(timersStart, timersEnd);
  assert.match(timers, /state\.dataMode !== "live" && !liveRetryBusy/);
  assert.match(timers, /await fetchTickersSmart\(\)/);
  assert.match(timers, /state\.dataMode = "off"; state\.dataSource = "—"; state\.tickers = \{\}/);
  assert.match(app, /Live exchange unavailable — prices are hidden, not simulated/);
  assert.match(app, /function liveTickerFor\(sym, maxAgeMs = 20000\)/);
  assert.match(app, /failures\.push\(EX\[id\]\.label \+ ": " \+ reason/);
  assert.match(app, /note\.textContent = t\("offline.note"\) \+ \(state\.dataError/);
  assert.match(app, /WebView market request failed; trying Android network bridge/);
  assert.match(app, /\[T\("net.market"\), marketStatus\]/);
  assert.match(app, /if \(v == null \|\| String\(v\)\.trim\(\) === ""\) return "—"/);
  assert.match(app, /now\(\) - Number\(tk\.ts \|\| 0\) > 15000/);
});

test('markets collect live snapshots from every exchange and expose per-provider quotes/status', () => {
  const fetchers = app.slice(app.indexOf('async function fetchTickersSmart()'), app.indexOf('async function fetchKlinesSmart'));
  assert.match(fetchers, /Promise\.allSettled\(EX_IDS\.map\(\(id\) => \{/);
  assert.match(fetchers, /return EX\[id\]\.fetchTickers\(WATCHLIST\)/);
  assert.match(fetchers, /tickersFetchPromise\) return tickersFetchPromise/);
  assert.match(fetchers, /state\.marketQuotes\[id\] = validMap/);
  assert.match(fetchers, /state\.marketFeeds\[id\] =/);
  assert.match(app, /function liveExchangeQuote\(exchangeId, sym = state\.sym, maxAgeMs = 20000\)/);
  assert.match(app, /id="exchangeQuotes"/);
  assert.match(app, /Live quotes · all exchanges/);
  assert.match(app, /restQuoteTimer = setInterval\(async/);
  assert.match(app, /}, 1000\);\n  signalPaintTimer = setInterval/);
  assert.match(app, /now\(\) - allExchangeRefreshAt < 950/);
  assert.ok(app.includes('if (rateLimit) restBlockedUntil[id] = now() + (/418/.test(reason) ? 60000 : 30000);'));
  assert.match(app, /function startOtherExchangeStreams\(\)/);
  assert.match(app, /EX_IDS\.filter\(\(id\) => id !== activeExchangeId\(\)\)/);
  assert.match(app, /markExchangeStreamLive\(id\)/);
  assert.match(app, /respondToExchangePing\(socket, raw, message\)/);
  assert.match(app, /LIVE \$\{transport\}/);
  assert.match(app, /\[T\("net\.market"\), marketStatus\]/);
});

test('exchange key entry is visible before keys are saved in the native app', () => {
  const settingsStart = app.indexOf('function paintSettings()');
  const settingsEnd = app.indexOf('function paintKeyStatus()', settingsStart);
  const settings = app.slice(settingsStart, settingsEnd);
  assert.match(settings, /liveKeysCard\.style\.display = supportedLiveExchange \? "block" : "none"/);
  assert.match(settings, /keyEntryAvailable = hasBridge\(\) && bc\("liveTradingEnabled"\) === true && supportedLiveExchange/);
  assert.doesNotMatch(settings, /liveKeysCard\.style\.display = canTradeLive\(\)/);
  assert.ok(app.indexOf('id="liveKeysCard"') < app.indexOf('data-i18n="set.researchTitle"'));
  assert.match(app, /Trade tab's Live option unlocks after saving/);
});

test('Arena AI provider uses documented OpenAI-compatible model, endpoint and Android host allowlist', () => {
  assert.match(app, /<option value="arena">Arena AI<\/option>/);
  assert.match(app, /arena: "coding-router-preview"/);
  assert.match(app, /url = arenaChatEndpoint\(state\.settings\.aiBase \|\| "https:\/\/api\.arena\.ai\/v1"\)/);
  assert.match(app, /httpPost\(arenaChatEndpoint\(state\.settings\.aiBase \|\| "https:\/\/api\.arena\.ai\/v1"\)/);
  assert.match(app, /headers = \{ Authorization: "Bearer " \+ state\.settings\.aiKey \}/);
  assert.match(app, /openAIChatEndpoint\(state\.settings\.aiBase \|\| "https:\/\/api\.openai\.com\/v1\/chat\/completions"\)/);
  assert.match(app, /Arena evaluates agent-qualified setups and returns BUY\/SELL\/HOLD/);
  assert.match(app, /AI never sends live orders: each live order remains a separate action you must review and confirm/);
  assert.match(bridge, /h\.equals\("api\.arena\.ai"\)/);
  const start = app.indexOf('function openAIChatEndpoint(');
  const end = app.indexOf('async function aiExplain()', start);
  const endpoint = new Function(app.slice(start, end) + '; return openAIChatEndpoint;')();
  assert.equal(endpoint('https://api.arena.ai/v1'), 'https://api.arena.ai/v1/chat/completions');
  assert.equal(endpoint('https://api.arena.ai/v1/chat/completions/'), 'https://api.arena.ai/v1/chat/completions');
  assert.equal(endpoint('https://api.openai.com/v1/chat/completions'), 'https://api.openai.com/v1/chat/completions');
  const arenaEndpointStart = app.indexOf('function arenaChatEndpoint(');
  const arenaEndpointEnd = app.indexOf('function parseArenaTradeDecision(', arenaEndpointStart);
  const arenaEndpoint = new Function('openAIChatEndpoint', app.slice(arenaEndpointStart, arenaEndpointEnd) + '; return arenaChatEndpoint;')(endpoint);
  assert.equal(arenaEndpoint('https://api.arena.ai/v1'), 'https://api.arena.ai/v1/chat/completions');
  assert.throws(() => arenaEndpoint('https://attacker.example/v1'));
  const parserStart = app.indexOf('function parseArenaTradeDecision(');
  const parserEnd = app.indexOf('async function requestArenaPaperDecision(', parserStart);
  const parse = new Function(app.slice(parserStart, parserEnd) + '; return parseArenaTradeDecision;')();
  assert.deepEqual(parse('{"action":"BUY","confidence":82,"reason":"trend agrees"}'), { action: 'BUY', confidence: 82, reason: 'trend agrees' });
  assert.deepEqual(parse('```json\\n{"action":"HOLD","confidence":98}\\n```'), { action: 'HOLD', confidence: 98, reason: '' });
  assert.equal(parse('{"action":"BUY","confidence":150}'), null);
  assert.equal(parse('not json'), null);
  const botEval = app.slice(app.indexOf('async function botEvalSymbol('), app.indexOf('function onPrice(', app.indexOf('async function botEvalSymbol(')));
  assert.doesNotMatch(botEval, /livePlaceOrder/);
  assert.match(botEval, /requestArenaPaperDecision\(/);
  assert.match(botEval, /arenaExitOnly/);
  assert.match(botEval, /state\.settings\.liveMode !== "paper"/);
  assert.doesNotMatch(app, /function botOnTick\(/);
  const botStart = app.slice(app.indexOf('function botStart()'), app.indexOf('function botStop()'));
  assert.match(botStart, /aiProvider === "arena" && !state\.settings\.aiKey/);
});

test('live spot orders fail closed when exchange filters are unavailable and enforce precision/notional rules', () => {
  assert.match(app, /const cacheKey = liveEx\(\) \+ ":" \+ \(keyTestnet \? "testnet" : "mainnet"\) \+ ":" \+ sym/);
  assert.match(app, /Cannot verify current .* spot trading rules .* live order blocked/);
  assert.match(app, /minNotional/);
  assert.match(app, /tick size/);
  assert.match(app, /marketUnit = "baseCoin"/);
  const start = app.indexOf("function decimalStep(");
  const end = app.indexOf("async function livePlaceOrder(", start);
  const helpers = new Function(app.slice(start, end) + "; return { decimalStep, decimalPlaces, roundQty }; ")();
  assert.equal(helpers.decimalStep("1"), 1);
  assert.equal(helpers.decimalStep("0.000001"), 0.000001);
  assert.equal(helpers.decimalStep("6", true), 0.000001);
  assert.equal(helpers.decimalPlaces(1e-8), 8);
  assert.equal(helpers.roundQty(1.239, { step: 0.01, dp: 2 }), 1.23);
  assert.match(app, /No available USDT balance or current price/);
  assert.match(app, /Price moved more than 0\.25% while preparing the order/);
  assert.match(app, /That quick-size is based on free USDT for a BUY/);
  assert.match(app, /testnet\.binance\.vision\/api\/v3\/ticker\/price/);
  assert.match(app, /api-testnet\.bybit\.com\/v5\/market\/tickers/);
  assert.match(app, /MAINNET DATA · TESTNET ORDER/);
  assert.match(app, /storedEnvironment\.testnet/);
  assert.doesNotMatch(app, /catch \(e\) \{ \/\* keep defaults \*\/ \}/);
});

test('bot exposes only the consensus AI strategy and migrates older selections to it', () => {
  assert.doesNotMatch(app, /bot\.strat\.(signal|trend|revert|breakout)/);
  assert.doesNotMatch(app, /id="bStrat"/);
  assert.match(app, /savedBot\.strategy = "brain"/);
  assert.match(app, /data-i18n="bot\.strat\.brain"/);
});

test('AI paper entries gate on closed, exchange-matched candles and live order-flow research', () => {
  assert.match(app, /closedCandlesOnly\(klines, cfg\.tf\)/);
  assert.match(app, /cache\.source !== state\.settings\.exchange/);
  assert.match(app, /fetchMicrostructure\(sym\)/);
  assert.match(app, /requireMicrostructure: true/);
  assert.match(app, /requireMarketBreadth: cfg\.autoConfig === true/);
  assert.match(app, /research-engine\.js/);
});

test('signal screen refreshes selected candles on live data and labels freshness/source', () => {
  assert.match(app, /state\.tab === "signals" \? 15000 : 45000/);
  assert.match(app, /signalPaintTimer = setInterval\(async/);
  assert.match(app, /\}, 1000\);\n  tickTimer = setInterval/);
  assert.doesNotMatch(app, /signalTickerPollAt/);
  assert.match(app, /patchLiveSignalCandle\(sym, tk\)/);
  assert.match(app, /refreshSignalCandles\(true\)/);
  assert.match(app, /function refreshSignalCandles/);
  assert.match(app, /NO LIVE FEED/);
  assert.match(app, /candles \$\{esc\(signalAge\)\} ago/);
});

test('market trades fetch a fresh selected-exchange quote and refuse stale/demo prices', () => {
  assert.match(app, /async function getFreshTickerForOrder/);
  assert.match(app, /ex\.fetchTicker\(ex\.nsym\(sym\)\)/);
  assert.match(app, /No fresh price from the selected exchange — market order blocked/);
  assert.match(app, /getFreshTickerForOrder\(sym, 0, true\)/);
  assert.match(app, /getFreshTickerForOrder\(state\.sym, 0, true\)/);
  assert.match(app, /state\.dataSource} · LIVE/);
  assert.match(app, /Price moved more than 0\.25% since confirmation/);
  assert.doesNotMatch(app, /signalTickerPollAt/);
});

test('position cards never substitute entry as the current quote and display source/freshness', () => {
  const positions = app.slice(app.indexOf('function paintPositions()'), app.indexOf('function paintOrders()'));
  assert.match(positions, /const hasPrice = Number\(tk\.last\) > 0/);
  assert.doesNotMatch(positions, /\{ last: p\.entry \}/);
  assert.match(positions, /NO QUOTE/);
  assert.match(positions, /fmtMarketPrice\(currentPrice\)/);
  assert.match(positions, /activeTrail = Number\(p\.trailStop\)/);
  assert.match(positions, /protectiveStop.*Math\.max\(baseStop, activeTrail\).*Math\.min\(baseStop, activeTrail\)/);
  assert.match(positions, /TRAIL SL/);
  assert.match(positions, /const lo = Math\.min\(p\.tp \|\| chartPrice, protectiveStop \|\| chartPrice, p\.entry\)/);
  assert.match(positions, /AI SL · TRAIL WAIT/);
  assert.match(positions, /getFreshTickerForOrder\(pos\.sym, 0, true\)/);
  const manager = app.slice(app.indexOf('function checkPaperPositions('), app.indexOf('/* ====', app.indexOf('function checkPaperPositions(')));
  assert.match(manager, /x\.sym === sym && \(x\.src === "bot" \|\| x\.src === "bot-dca"\)/, 'min-profit mode must only manage bot-owned positions');
  assert.match(manager, /pos\.sym === sym && \(pos\.src === "bot" \|\| pos\.src === "bot-dca"\)/, 'adaptive mode must only manage bot-owned positions');
});

test('bot defaults to scanning every app-supported USDT pair without manual selection', () => {
  assert.match(app, /symbols: WATCHLIST\.slice\(\)/);
  assert.match(app, /savedBot\.symbols = WATCHLIST\.slice\(\)/);
  assert.match(app, /const symbols = WATCHLIST\.slice\(\)/);
  assert.match(app, /const list = WATCHLIST/);
  assert.match(app, /cfg\.symbols\.length > 10 \? 60000 : 20000/);
  assert.match(app, /if \(!b\.running \|\| b\.tickBusy\) return/);
});

test('AI-managed paper entries treat optional feeds as evidence and retain macro event safety', () => {
  assert.match(app, /min-api\.cryptocompare\.com\/data\/v2\/news/);
  assert.match(app, /api\.llama\.fi\/v2\/historicalChainTvl/);
  assert.match(app, /api\.coingecko\.com\/api\/v3\/coins\/markets/);
  assert.match(app, /setMacroUrl/);
  assert.match(app, /DEFAULT_MACRO_CALENDAR_URL = "https:\/\/biquote\.io\/api\/calendar\/upcoming\?importance=high"/);
  assert.match(app, /requireExternalResearch: false/);
  assert.match(fs.readFileSync('agent-engine.js', 'utf8'), /const macroEventVeto = externalCoverage\.eventBlocked === true/);
  assert.match(app, /configure a fresh macro calendar feed/);
  assert.match(fs.readFileSync('agent-engine.js', 'utf8'), /high-impact event within one hour/);
  assert.match(app, /externalResearchCache/);
});

test('AI configuration manages all bot parameters and requires a fresh profile before starting', () => {
  assert.match(app, /autoConfig: true, autoConfiguredAt: 0/);
  assert.match(app, /autoConfiguredAt: now\(\)/);
  assert.match(app, /autoConfigureBot\(true\); return/);
  assert.match(app, /const aiManages = cfg\.autoConfig === true/);
  assert.match(app, /botManualConfig/);
  for (const key of ['dayTarget', 'maxHoldDays', 'dca: false', 'volGuard: true', 'maxDrawdownPct']) {
    assert.ok(app.includes(key), `AI profile missing ${key}`);
  }
});

test('spot portfolio risk blocks highly correlated auto entries and keeps drift/Monte Carlo diagnostics', () => {
  assert.match(app, /assessBotPortfolioCorrelation\(sym, klines, cfg\.tf\)/);
  assert.match(app, /Portfolio correlation gate:/);
  assert.match(fs.readFileSync('execution-engine.js', 'utf8'), /function portfolioCorrelation/);
  assert.match(app, /Higher frequency/);
  assert.match(app, /PaperExecution\.monteCarlo/);
  assert.match(app, /PaperExecution\.performanceDrift/);
});

test('AI profile trails winners, cuts strong reversals, and keeps a protective stop', () => {
  assert.match(app, /exitMode: "adaptive"/);
  assert.match(app, /PaperExecution\.adaptiveExit\(pos, price/);
  assert.match(app, /"bot\.adaptiveExitNote": "AI exit management/);
  assert.match(app, /autoProfileVersion: 4/);
});

test('spot bot uses a latched drawdown circuit breaker and a two-times-cost entry gate', () => {
  assert.match(app, /drawdown >= maxDrawdown/);
  assert.match(app, /cfg\.riskHalted = true/);
  assert.match(app, /botResetRisk/);
  assert.match(app, /costFilter\(tradePlan\.targetPct, \{ multiple: 2/);
});

test('live mode requires installed Android bridge and saved keys; bot start forces paper mode', () => {
  assert.match(app, /bc\("liveTradingEnabled"\) !== true/);
  assert.match(app, /credentials\.hasKeys === true/);
  assert.match(app, /testnet: true/);
  assert.match(app, /liveSafetyVersion\) \|\| 0\) < 1[\s\S]*state\.settings\.testnet = true/);
  const botStart = app.slice(app.indexOf('function botStart()'), app.indexOf('function botStop()'));
  assert.match(botStart, /state\.settings\.liveMode = "paper"/);
  assert.match(app, /if \(state\.settings\.liveMode === "live"\) \{[\s\S]{0,120}state\.settings\.liveMode = "paper"/);
  assert.match(app, /b\.dataset\.mode === "live" && bot\(\)\.running/);
});
