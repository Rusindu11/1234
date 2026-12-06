# CryptoAI PRO — Android

Native Android WebView host for the bundled CryptoAI PRO web app, with the full
bridge that the page expects (`window.AndroidBridge`) implemented in Kotlin.

## What's inside

| Piece | Path | Purpose |
| --- | --- | --- |
| Web app bundle | `app/src/main/assets/index.html` | The entire CryptoAI PRO UI (markets, chart, signals, trade, bot, settings) — served offline from the APK |
| WebView host | `app/src/main/java/com/cryptoai/pro/MainActivity.kt` | Serves the bundle over the secure origin `https://appassets.androidplatform.net/` via `WebViewAssetLoader` |
| JS ↔ Kotlin bridge | `app/src/main/java/com/cryptoai/pro/AndroidBridge.kt` | `version()`, haptics, notifications, TTS, keep-screen-on, bot flags, foreground service control, HTTP(S) GET/POST, signed exchange calls, API-key management |
| HTTP + HMAC-SHA256 signing | `app/src/main/java/com/cryptoai/pro/ExchangeApi.kt` | Binance (mainnet/testnet) and Bybit v5 request signing done **on-device**; the page never sees API secrets |
| Key storage | `app/src/main/java/com/cryptoai/pro/SecureKeyStore.kt` | API keys AES-256-GCM encrypted with an Android Keystore key, stored as ciphertext; excluded from backups/transfers |
| Bot foreground service | `app/src/main/java/com/cryptoai/pro/BotService.kt` | Ongoing "CryptoAI bot" notification + keeps the process alive while the bot runs |
| Notifications | `app/src/main/java/com/cryptoai/pro/Notifications.kt` | Signal/alert channel (tap to open app) |
| CI build | `.github/workflows/build-apk.yml` | Builds `app-debug.apk` on every push to the `arena/b1d85793-1234` branch |

## Getting the APK

Every push to branch `arena/b1d85793-1234` triggers the **Build APK** workflow, which builds
`app-debug.apk` and publishes it as the rolling [`app-debug` release](../../releases/tag/app-debug):

**Download:** https://github.com/Rusindu11/1234/releases/download/app-debug/app-debug.apk

Debug builds are signed with the standard Android debug key — install by enabling
"Install unknown apps" for your file manager/browser. The latest build's SHA-256 is shown in the
workflow's Verify APK step log.

## Build locally

Requires: JDK 17, Android SDK (platforms;android-34, build-tools;34.0.0), Gradle 8.7+.

```bash
gradle :app:assembleDebug
# → app/build/outputs/apk/debug/app-debug.apk
```

or open the repo root in Android Studio (Koala or newer) and hit ▶.

## Security notes

- Exchange API keys are encrypted on-device (Android Keystore, AES-256-GCM); they are never
  written to the WebView, localStorage, logs or backups.
- Signed requests (Binance `X-MBX-APIKEY` + HMAC-SHA256, Bybit v5 `X-BAPI-*`) are assembled
  entirely in native code; JS only sees the signed result.
- The WebView allows mixed content never, plain file access disabled, and opens external
  links in the system browser.
- Paper-trading mode works fully offline; live trading requires your own Binance/Bybit API
  keys and is executed by your device, never by this repository.
