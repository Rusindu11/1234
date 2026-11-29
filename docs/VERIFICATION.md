# Verification and release gates

The APK, web client and API are real application code. **Installable does not mean production-certified.**

- Android build job: Flutter dependency resolution and unit tests, release-mode compilation, `apksigner verify`, package-name check, SHA-256, uploaded universal APK. Installation job: `adb install`, launch `ai.rs.workspace/.MainActivity` on an API 30 x86-64 emulator, inspect running PID and rendered workspace label. See [Android workflow runs](https://github.com/Rusindu12/1234/actions/workflows/android.yml).
- PostgreSQL tests run against a real disposable database, not SQLite. They cover independent web/mobile sessions, guest conversion, identity validation, MFA replay, single-use bootstrap, account erasure, uploaded-file isolation, real PDF parsing, model fallback, lease expiry, concurrent last-credit contention, idempotency conflicts, failure/duplicate notifications, immutable price snapshots, future subscription terms, full refunds/chargebacks, transaction rollback, audit/role gates, cost reconciliation, balanced journals and report exports. Commercial HTTP adapters use explicit **test transports**. Merchant fixtures use test signatures; they are not merchant sandbox acceptance.
- Chromium browser suite covers desktop/mobile, search, registration, real API submission and polling, Android bearer-session synchronization, saved history, theme changes, plans, admin denial and deletion. CI alone uses a test-only inference service, excluded from deployment images. A separate preview smoke test generated a real assistant reply from the local CPU model and charged exactly one trial credit.
- The deployment CI builds production web/backend images, starts PostgreSQL/Redis and a separate worker, tests the restricted runtime DB role, runs browser flows and restores a backup to a fresh disposable DB. [View actual check outcomes](https://github.com/Rusindu12/1234/actions/workflows/platform.yml); a configured workflow alone is not proof of a successful run.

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
