# Verification and release gates

The APK, web client and API are real application code. **Installable does not mean production-certified.**

- Android build job: Flutter dependency resolution and unit tests, release-mode compilation, `apksigner verify`, package-name check, SHA-256, uploaded universal APK. Installation job: `adb install`, launch `ai.rs.workspace/.MainActivity` on an API 30 x86-64 emulator, inspect running PID and rendered workspace label. See [Android workflow runs](https://github.com/Rusindu12/1234/actions/workflows/android.yml).
- PostgreSQL tests run against a real disposable database, not SQLite. They cover independent web/mobile sessions, guest conversion, identity validation, MFA replay, single-use bootstrap, account erasure, uploaded-file isolation, real PDF parsing, model fallback, lease expiry, concurrent last-credit contention, idempotency conflicts, failure/duplicate notifications, immutable price snapshots, future subscription terms, full refunds/chargebacks, transaction rollback, audit/role gates, cost reconciliation, balanced journals and report exports. Commercial HTTP adapters use explicit **test transports**. Merchant fixtures use test signatures; they are not merchant sandbox acceptance.
- Chromium browser suite covers desktop/mobile, search, registration, real API submission and polling, Android bearer-session synchronization, saved history, theme changes, plans, admin denial and deletion. CI alone uses a test-only inference service, excluded from deployment images. A separate preview smoke test generated a real assistant reply from the local CPU model and charged exactly one trial credit.
- The deployment CI builds production web/backend images, starts PostgreSQL/Redis and a separate worker, tests the restricted runtime DB role, runs browser flows and restores a backup to a fresh disposable DB. [View actual check outcomes](https://github.com/Rusindu12/1234/actions/workflows/platform.yml); a configured workflow alone is not proof of a successful run.

## Delivered release evidence — 29 November 2026 (UTC)

| Check | Observed outcome |
|---|---|
| [Published Android preview](https://github.com/Rusindu12/1234/releases/tag/rs-ai-android-v1.0.0-preview.1) | `RS-AI.apk`, 51,513,074 bytes. SHA-256: `89bc6bc78e88e4839816a77149473cefca1165bade2d519957285c77a37852db`. This is the signed, installable binary, not an APK placeholder. |
| [Compilation and emulator jobs](https://github.com/Rusindu12/1234/actions/runs/46297117163) | Flutter tests, build, signature verification, installation and visible launch **passed** on API 30. The original in-job publication failed. [Separate release promotion](https://github.com/Rusindu12/1234/actions/runs/46297950953) **passed**, distributing the same verified bytes from build commit `5bf33a15b44c907746106d683d8be7abba207258`. |
| [Docker, DB and browser verification](https://github.com/Rusindu12/1234/actions/runs/46297950889) | Production container builds, PostgreSQL contracts, Redis-backed deployment, browser integration, Caddy configuration validation, runtime privilege check, and a backup-to-fresh-database restore **passed**. This did not provision a production domain. |
| Local delivery checks | **16 PostgreSQL-backed API/adapter tests passed**. Optimized Next.js build and TypeScript checks passed. Chromium exercised the workspace with real local inference, checked Android bearer-session synchronization, and successfully completed a request in a cross-site embedded preview. |
| Privileged console smoke test | Using an isolated test database and a real password + TOTP session, Chromium posted a hosting expense, found it in the journal, edited a package discount and model credit price, and checked the resulting audit entry. No default administrator was created in the preview for this test. |
| Dependency review | `npm audit --omit=dev` and `pip-audit` against the resolved backend constraints reported no known advisories at verification time. This is not a penetration test or a guarantee against future vulnerabilities. |

## Reproduce

```sh
# Use a disposable database whose actual DB name begins with rsai_test.
export RS_AI_TEST_DATABASE_URL='postgresql://testuser:password@localhost/rsai_test'
python -m pip install -c backend/constraints.txt -r backend/requirements.txt pytest
python -m pytest -q backend/tests
# Each DB test DROPS & recreates the public schema in that explicit test DB.

cd web
npm ci && npm run typecheck && npm run build
npx playwright-core install --with-deps chromium
# Only against a disposable deployment with the default seed, billing off and a working text model:
TEST_ORIGIN=http://localhost:3000 node tests/browser.mjs
# The test creates a test account, checks cross-client state, and erases it.
```

## Not signed off by the build

The physical-device matrix, a store-signed APK and Play compliance, real Google OAuth clients and certificate fingerprints, third-party model entitlements/latency/quality, end-to-end commercial media delivery, actual PayHere merchant acceptance/live refunds, production domains/TLS and merchant callback reachability, regional taxes/fees, independent security audit, high-load capacity and SLA, off-site disaster recovery, support, privacy/legal and content-moderation operations require owner-specific configuration and verification. No passwords, live merchants or paid generation keys were invented for this delivery. Single-device emulator and small concurrent-request tests are **not** a claim of global production capacity.
