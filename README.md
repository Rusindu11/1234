# Pulse Spot

Android 9+ prototype for Binance Spot markets. Requires a current Android System WebView and automatic network date/time. This is not an official Binance product. **Not validated with real funds or on a physical Android device.** Review the source and build with a trusted toolchain before using private keys.

## Markets

Tap the pair above the chart to search assets or filter by quote. At startup and on Reload, `/api/v3/exchangeInfo` supplies active Spot pairs. Without access, the picker shows cached names or offline examples, not a verified current market list. Three slots independently monitor BTC/USDT, ETH/USDT and SOL/USDT by default. Select a slot and use the pair picker to replace just that slot. Picking an already monitored pair focuses it. Start all ready enables only slots that have fresh data and enough history. Individual start/stop controls also allow running just one or two. Stop all disables all paper bots; stopping or replacing a bot does not liquidate its position. Two closed candles are required for charts, 200 for signals. Each pair has its own simulated portfolio, not a combined balance.

## භාවිතය

- Chart එක උඩ BTC / USDT ඔබලා coin එක හොයන්න. Reload මඟින් Binance Spot ලැයිස්තුව යාවත්කාලීන කරන්න.

- මුලින්ම Overview → Start paper bot තෝරන්න. සැබෑ මුදල් වැය නොවේ. Coins කිහිපයක් සඳහා Start all ready ඔබන්න. නැවුම් දත්ත නැත්නම් ඒ pair එක තාවකාලිකව නවතී.
- Live mode සඳහා Binance → Connect Binance තෝරන්න. API key සහ secret එක app එකේ පමණක් ඇතුළත් කරන්න. Withdrawals සක්‍රිය නොකරන්න. Live order යැවීමට ඔබේ තහවුරු කිරීම අනිවාර්යයි.
- Order එකේ ප්‍රතිඵලය නොදනී නම් නැවත order යවන්න එපා. Binance order history බලන්න. පාඩු සිදුවිය හැක.

## Modes

* Live data only: no synthetic fallback. Browser preview (`python3 -m http.server 8080 -d web`) cannot submit real orders.
* Paper: 1,000 virtual quote units, one 10 quote-unit position at a time, 0.1% fee per side. Simulated fills use the latest trade after the signal candle and ignore latency, liquidity and exchange filters. Runs in foreground only; missed candles are not replayed. Wallet and last 50 paper trades use local storage.
* Live: Android-only. Use a dedicated, IP-restricted HMAC key, minimal Spot permissions, no withdrawals/transfers, low balance, and only where permitted. The native dialog accepts keys for this session; no app persistence or JS access to keys. Disconnect or background the app to drop references. Avoid clipboard and third-party keyboards. No automated live trades, exits, leverage, or stop-loss. Disconnecting does not close positions. Live SELL can spend existing base assets, not just assets bought here. Check your actual account balance and fills in Binance.

The app polls `/api/v3/aggTrades?limit=1` for each slot every five seconds in the foreground, skipping overlapping requests. The quoted price is the last executed trade, not a guaranteed fill. A failed request or a quote 15 seconds old pauses trading on that pair until a fresh trade arrives. Thinly traded pairs may remain unavailable. Closed five-minute candles (up to 500) refresh at each interval; a trade must postdate the latest closed candle. The live quote drives paper fills, valuation and the chart endpoint, while signals use closed candles to avoid changes inside an interval. k-nearest neighbors uses log returns over 1, 3 and 12 bars and compares 21 similar historical samples' next 15 minutes. 14 votes in one direction trigger BUY or SELL, otherwise HOLD. Chart range does not affect signals. No proven predictive edge; not a probability or profit guarantee.

Review sends a signed `POST /api/v3/order/test` to production, **not Testnet**. Only positive confirmation sends `POST /api/v3/order`, using a market order. For USDT quotes the target is 10 USDT. Other quotes use the latest direct or inverse USDT ticker, rounded down to quote precision; no currency conversion trade occurs. This is an approximate target, not a hard USDT limit. Check the actual quote units spent on buy or targeted proceeds on sell in the 30-second confirmation. No live orders without supported market quote-quantity orders and a conversion pair when needed. Exchange restrictions, filters, clock skew, slippage and insufficient funds can affect results. All three signals run in parallel, but live reviews and submissions are serialized. A fresh trade is checked again before submission. One live attempt per pair per candle locally, not a cumulative spending limit. Three approved orders can total roughly 30 USDT per five-minute interval; the same account funds are shared across pairs. If status is uncertain, reconcile in Binance before continuing. [Binance Spot REST reference](https://github.com/binance/binance-spot-api-docs/blob/master/rest-api.md).

## Build from source

Linux, JDK 17, Node 22, zip, OpenSSL, Android SDK platform 34 and build-tools 34.0.0. Set `ANDROID_HOME` and `JAVA_HOME`, ensure JDK tools are on PATH, then run `./build.sh`. Runs offline tests, packages web assets, compiles Java, signs `Pulse.apk` and checks its signature. The generated development signing key and password in `build/` are local only. Keep them private. A different signer requires uninstalling the previous build, losing local data and locks. Never commit credentials. No server or external runtime dependencies beyond Binance and the device WebView.
