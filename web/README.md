# CryptoAI PRO — Web

Standalone, installable **web app** (PWA) version of CryptoAI PRO. Fully independent of the
Android APK in this repository: it's a self-contained static site — no build step, no server,
no API keys.

**Live demo:** deployed on Vercel as the `cryptoai-pro-web` project.

## What it does

- Live crypto markets (Binance / Bybit / OKX public data) with graceful offline → demo-data fallback
- Price chart with volume, market watchlist with sparklines
- AI-assisted trade signals (AST + EMA/RSI/MACD/Bollinger/ATR/Stochastic scoring)
- Paper trading with TP/SL, limit orders, bot with strategy backtesting
- AI explanation (optional: OpenRouter / HuggingFace / any OpenAI-compatible endpoint, with your own key)
- English / සිංහල UI
- Installable PWA: add to home screen, offline app shell, works like a native app

## What it deliberately doesn't do

- **No real-money trading in the browser.** API secrets must never be trusted to web-page
  JavaScript, so live order placement and key management exist only in the Android app
  (`../app`). All "Live" controls are hidden in this build; paper trading, signals, charts,
  alerts and backtesting work fully.

## Run locally

```bash
python3 -m http.server 8080 --directory web
# → http://localhost:8080
```

Any static file server works. Service worker requires HTTPS or localhost.

## Files

| File | Purpose |
| --- | --- |
| `index.html` | The entire app (markup, CSS, JS) — derived from the bundled app but web-specific |
| `manifest.webmanifest` | PWA manifest (name, icons, standalone display) |
| `sw.js` | Service worker: network-first HTML, stale-while-revalidate icons, never caches exchange APIs |
| `vercel.json` | Response headers (nosniff, no-frame, referrer policy) |
| `icons/` | PWA icons (192/512/maskable) |

## Deploy

Hosted on Vercel as a static project with `rootDirectory = web`. Every push to the connected
branch redeploys automatically.
