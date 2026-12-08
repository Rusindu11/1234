# CryptoAI PRO — Trading Lab

A mobile-first crypto analysis and paper-trading app based on the supplied CryptoAI PRO prototype. It includes a specialist signal committee (trend, momentum, mean reversion, volume/flow, structure, market context, breadth, news, macro-event risk, on-chain TVL, fundamentals, regime/anomaly, pattern library, and adaptive learning), multi-timeframe signals, a strategy bot, portfolio exposure/correlation limits, risk-budget sizing, alerts, strategy comparison, Monte Carlo resampling, performance-drift monitoring, and historical backtests.

## Safety and scope

The supplied futures-workflow diagram is being applied only where components overlap with the existing **Spot** product. This build adds spot-portfolio correlation blocking plus anomaly-agent, parameter-comparison, bootstrap Monte Carlo, and trade-performance drift diagnostics. It does **not** switch the product to USD-M Futures: futures basis/open interest/funding, leverage and liquidation-distance controls, calibrated GBDT claims, unattended server-side live brackets, exchange-order partial-fill automation, Telegram/Discord services, and encrypted remote backup remain unimplemented. Do not infer futures readiness from the diagram.

- **Web/browser and bot trading remain paper-only.** The Android APK now includes an opt-in native bridge for manually confirmed Binance Spot and Bybit Spot orders only. No futures, margin, withdrawals, or unattended bot orders are supported.
- Exchange keys are encrypted at rest with an Android Keystore AES-GCM key. Signing happens inside the Android app; keys are not written to browser storage. The native bridge only permits a narrow list of balance/order endpoints and asks for a second Android confirmation for every order placement.
- Testnet is the default for newly saved keys. Mainnet is an explicit settings choice with a warning, and every order dialog identifies the environment stored with that key. Use testnet first. If using mainnet, create a key with **spot trading only**, disable withdrawals and transfers, and use exchange IP restrictions where available. Real trades can lose funds; no outcome is guaranteed.
- The native trading bridge is new and has not been validated against an exchange account or compiled into an APK in this environment. Review and test on testnet before considering mainnet. A working Java 17 / Android SDK toolchain is required for `npm run android:debug`.
- The bot runs in the open app only. Backgrounding, suspending, or closing the app may pause timers and alerts. No always-on Android service is included.
- Prices in **demo** mode are simulated. When the exchange data connection is available, public market prices/candles may be live; this does not make the paper account real.
- The bot runs in the open app only. Backgrounding, suspending, or closing the app may pause timers and alerts. No always-on Android service is included.
- Signals, backtests, and the learning brain are experimental decision-support tools, not financial advice or a promise of returns. Historical results do not predict future results.
- The spot paper bot scans the app's 26 built-in USDT pairs by default, so coin-by-coin selection is optional. It still caps concurrent positions (3 by default), filters symbols unavailable on the selected exchange, and scans at a slower cadence for the full list. This is the app's supported watchlist, not every asset listed by an exchange.
- The bot also applies a modeled 2× round-trip cost/reward filter and a configurable peak-to-equity drawdown circuit breaker (10% default; Auto pilot uses a tighter cap). Auto pilot's adaptive exit lets a winning trend run with an ATR-based trailing stop, but exits on the protective stop or strong opposite agent consensus; time/loss brakes remain. A tripped portfolio breaker latches: it stops new bot entries and leaves existing paper positions open for review. Reset is explicit and resets the peak reference. None of these controls guarantee profit or prevent gaps/slippage from exceeding modeled losses.
- Do not save exchange secrets on a public/shared device. Never enable withdrawals or transfers on trading keys. The browser preview cannot place live orders; Android requires the installed native bridge and explicit order confirmation.

## Run the sandbox/web preview

This is a static app; serve it over HTTP (not `file://`) so the offline shell can be installed:

```bash
python3 -m http.server 4173 --bind 0.0.0.0
```

Open `http://localhost:4173`. On Android Chrome, use **Install app** / **Add to Home screen**. The app shell is cached for offline launch; exchange feeds still require a network connection and fall back to simulated prices.

## Build an Android APK

The repository includes a Capacitor shell configuration. To generate and build a debug APK on a machine with Node.js 18+, Java 17, Android Studio/Android SDK, and the SDK command-line tools configured:

```bash
npm install
npm run android:add       # first time only: creates android/
npm run android:debug
```

The APK is produced at `android/app/build/outputs/apk/debug/app-debug.apk`. To refresh the app after changing `index.html`:

```bash
npm run cap:sync
```

Open the generated native project with `npm run android:open` if you prefer Android Studio. `npm run cap:sync` installs the reviewed native bridge sources from `android-src/`; the wrapper does **not** add a native background trading service, and automated bot execution remains paper-only.

## Verify

```bash
npm test
npm run build:web
```

## Core modules

- `index.html` — mobile UI, exchange market-data feeds, charting, alerts, paper-broker integration and bot controls.
- First embedded script — deterministic indicators, signal scoring, and backtesting.
- `agent-engine.js` — specialist signal committee, regime weighting, volatility/research vetoes, outcome-weighted reliability, and walk-forward history training.
- `research-engine.js` — normalized spot order-book imbalance, taker-flow, quote freshness, market breadth, headline sentiment, macro-event windows, mapped-chain DeFi TVL change, fundamentals quality metrics, and fail-closed feed coverage.
- AI-managed paper entries additionally require fresh CryptoCompare news, a preconfigured public macro-calendar JSON endpoint (replaceable under Settings), DeFiLlama historical chain TVL for the selected asset's mapped network, and CoinGecko market-cap/rank/volume data. A high-impact calendar event within one hour blocks new entries; events nearer than 24 hours add a macro-risk agent vote. Feed sources are rate-limited, API availability/CORS vary, non-DeFi or unmapped chain data can be missing, and these proxies are not full news/macro/on-chain/fundamental analysis. The agent abstains without all four fresh sources. Paper-only by default; no profitability is implied.
- `execution-engine.js` — adverse paper-market fills, fees, risk-budget sizing, cash limits, and total-exposure cap.
- Embedded pattern and brain modules — candlestick/chart patterns and local online learning.
- `service-worker.js`, `manifest.webmanifest`, `assets/` — installable offline app shell.
- `capacitor.config.ts` — Android WebView wrapper configuration.
