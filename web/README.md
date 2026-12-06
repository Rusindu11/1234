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
- **Agent tab — a built-in paper-trading engine + autonomous AI trading agent**: ATR-based
  position sizing from your risk %, per-symbol cooldowns, max open positions, daily loss
  kill-switch, TP/SL/trailing/time exits, equity curve, full decision journal, one-click
  backtest (TA.backtest), JSON export — and an optional **AI advisor** that vets every entry
  through your own LLM key (it can veto weak setups, never forces one). Spot long/flat,
  10,000 USDT paper by default. **Live orders are impossible in this mode.**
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

The Vercel project `cryptoai-pro-web` (project ID `prj_P0hFRweDU8p00l75zGkVFlOLu61A`) is already
created and configured with **Root Directory = `web`**, framework = Other (static). To connect:

1. Vercel Dashboard → Settings → **Login Connections → GitHub → Connect**
   (the repo deploy currently fails with "GitHub API rate limit exceeded" / missing login connection)
2. Then either push to the connected branch, or **Add New → Project → Import `Rusindu11/1234`**
   with **Root Directory: `web`** and **Framework Preset: Other** — that's all it needs.
