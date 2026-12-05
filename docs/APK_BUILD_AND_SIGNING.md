# Android APK Build, Signing & Direct Sideload Distribution Guide

The Android app is distributed via **direct sideload** (no Play Store) with cryptographic verification (HTTPS + TLS pinning + SHA-256 file verification + APK signing certificate verification).

---

## 1. Prerequisites
- JDK 17 (`java -version`)
- Android SDK Platform 35 & Build Tools (via Android Studio or `sdkmanager`)

## 2. Generate Release Keystore (Keep Offline & Backed Up!)
```bash
keytool -genkeypair -v \
  -keystore release-trader.jks \
  -alias trader_release \
  -keyalg RSA \
  -keysize 4096 \
  -validity 3650
```
**Never commit `release-trader.jks` or `keystore.properties` to Git** (both are ignored in `.gitignore`).

## 3. Extract Release Signing Certificate SHA-256 Fingerprint
```bash
keytool -list -v -keystore release-trader.jks -alias trader_release \
  | grep -i "SHA256:"
```
Remove colons and lowercase the hex string. Set it in:
1. `.env` on backend: `APK_SIGNING_CERT_SHA256=<64-hex-chars>`
2. `android/app/build.gradle.kts`: `EXPECTED_SIGNING_CERT_SHA256`

## 4. Configure `android/keystore.properties`
Create `android/keystore.properties` (never commit):
```properties
storeFile=/absolute/path/to/release-trader.jks
storePassword=YOUR_KEYSTORE_PASSWORD
keyAlias=trader_release
keyPassword=YOUR_KEY_PASSWORD
```
Also update `API_BASE_URL`, `WS_BASE_URL`, and `CERT_PIN_SHA256` in `android/app/build.gradle.kts` and `network_security_config.xml` to match your domain.

## 5. Build Signed Release APK
```bash
cd android
./gradlew assembleRelease
```
Signed APK output:
`android/app/build/outputs/apk/release/app-release.apk`

Rename with semantic version matching `versionName` in `build.gradle.kts`:
```bash
cp app/build/outputs/apk/release/app-release.apk ../apk_releases/aitrader-1.0.0.apk
sha256sum ../apk_releases/aitrader-1.0.0.apk
```

## 6. Sideload & In-App Self-Update Flow
1. For initial install, transfer `aitrader-1.0.0.apk` to your Android phone via USB/HTTPS and enable "Install unknown apps" for your installer.
2. For future updates (`1.0.1`, `1.1.0`, etc.):
   - Increment `versionCode` and `versionName` in `android/app/build.gradle.kts`.
   - Build and sign with the **same release keystore**.
   - Upload `aitrader-<version>.apk` to `/app/apk_releases/` on your VPS.
   - In the app, open **Settings -> Check for Signed APK Update**.
   - `ApkUpdater.kt` downloads over pinned HTTPS, verifies the file SHA-256 against `/api/v1/apk/latest`, verifies the APK signing certificate matches `EXPECTED_SIGNING_CERT_SHA256`, and launches Android's verified package installer.
