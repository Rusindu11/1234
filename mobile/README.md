# RS AI for Android

The APK is a **native Flutter application**, not a WebView. Application ID: `ai.rs.workspace`. Android API 24+ (Android 7.0), ARMv7/ARM64/x86-64 universal APK, Flutter 3.38.5, JDK 17, Android SDK 36. Google Play publication requires a private stable production signing key and a separate review of billing and store policies for digital services.

## Install the verified preview

1. [Download RS-AI.apk and its SHA-256 file](https://github.com/Rusindu12/1234/releases/tag/rs-ai-android-v1.0.0-preview.1). Verify `sha256sum -c RS-AI.apk.sha256` (Windows: `Get-FileHash RS-AI.apk -Algorithm SHA256`). Obtain both from the project release.
2. Allow installation from your chosen installer for this APK, then switch that permission back off. Alternatively use `adb install -r RS-AI.apk` and `adb shell am start -n ai.rs.workspace/.MainActivity`.
3. In the web app, open Settings → Connect a device → Open in RS AI, on the same phone. Confirm the **exact trusted HTTPS server origin** in the native prompt. Alternatively tap Settings → Server address and enter the web address (not `/api`). No credentials travel through the connection link. Switching servers clears the old session before contacting the new host.
4. Register or sign in. Generation, uploads, polling, checkout, balances, notices, and history all use that server. For voice/transcription attach an MP3/WAV recording. Media is opened through the OS; install a compatible player/viewer if needed.

**Not a standalone on-device AI engine.** An unconfigured APK opens normally but needs a reachable RS AI backend to use online features. Preview debug certificates can differ across CI runs. If Android reports a signature mismatch, use the same signer for an upgrade, or uninstall the previous preview first (local session/settings lost; server account persists).

## Build from source

Install Flutter 3.38.5, Android Studio/command line tools and JDK 17. Accept SDK licenses (`flutter doctor --android-licenses`), then:

```sh
cd mobile
# To reproduce the released dependency resolution, copy the release's pubspec.lock here first.
flutter pub get
flutter test
flutter build apk --release --dart-define=RS_API_ORIGIN=https://ai.example.com
# Output: build/app/outputs/flutter-apk/app-release.apk
```

The origin is public configuration, not a key. Omit the define to use on-device enrollment. Android Gradle, manifest, branded icons and splash are committed. No `flutter create` regeneration step is required. Keep Play signing credentials, merchant secrets, admin secrets, and provider tokens OUT of the repository and Dart defines. For Android Google sign-in, register the package and signing certificate fingerprint, and configure the backend's Web OAuth client ID as the Android server client ID.

For release signing create **untracked** `android/key.properties`:

```properties
storeFile=/absolute/private/path/to/production.jks
keyAlias=your-private-key-alias
storePassword=use-your-secret-store
keyPassword=use-your-secret-store
```

Without this file the release runtime is **test-signed for sideloading**. `apksigner verify --verbose --print-certs RS-AI.apk` shows the actual signing certificate. Back up production signing material privately; a newly generated key is not an update to an existing production app.

## GitHub build

Pushing `mobile/**` rebuilds and tests the APK. The `RS-AI-Android` artifact contains the APK, digest and resolved dependency lockfile. A subsequent job installs and launches it on an Android API 30 x86-64 emulator, verifies its process, and checks a rendered workspace label. `RS_API_ORIGIN` can be configured as a repository **variable** for a permanently hosted API. Publishing is a separate, explicit promotion step. After a build and its install test succeed, update `deploy/android-release.json` with its run ID, full source SHA, and the unused prerelease tag in `release-tag.txt`. The release workflow verifies the build workflow identity, branch, successful APK and emulator jobs, SHA-256 and unchanged Android source/config before promoting those exact bytes. It tags the promotion commit, identifies the original build commit in the notes, and does not replace the repository's production release. Production signing is intentionally not performed by this public preview job.
