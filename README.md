# RS AI · Beyond Intelligence.

A native Flutter Android app and a responsive Next.js workspace sharing a FastAPI gateway, PostgreSQL accounts, conversations, credit lots, payment orders, and double-entry journals. The separate `/admin` console requires a password, an administrator role, and a fresh TOTP login. No static demo balances or canned model responses are served by the application.

**[Download the Android APK](https://github.com/Rusindu12/1234/releases/download/rs-ai-android-v1.0.0-preview.1/RS-AI.apk)** · [Release, checksum & resolved Flutter dependencies](https://github.com/Rusindu12/1234/releases/tag/rs-ai-android-v1.0.0-preview.1) · [Android builds](https://github.com/Rusindu12/1234/actions/workflows/android.yml) · [Platform checks](https://github.com/Rusindu12/1234/actions/workflows/platform.yml)

**[Create a separate RS AI sandbox on GitHub](https://github.com/codespaces/new?repo=1420718705&ref=arena%2F31e780bb-1234)** · [Phone and APK connection steps](docs/SANDBOX.md). This starts a new full-stack Codespace after you confirm on GitHub; it does not reuse the old preview. Codespaces quota/billing applies.

**Phone shows “502 / Sandbox not found”?** The preview address is temporary; it is not the APK download or an always-on server. [Check the connection without reinstalling](docs/OPERATIONS.md#phone-connection-check).

![RS AI web workspace](docs/workspace.webp)

## Start the shared deployment

Requires Docker Engine with Compose v2, Python 3 for secret generation, persistent storage, and an actual model endpoint. To accept sign-ins from the APK, expose the web origin over trusted HTTPS.

```sh
python3 scripts/configure.py                     # creates a private .env, never overwrites one
# Edit .env: set RS_DOMAIN, PUBLIC_ORIGIN=https://your-domain, and provider settings.
# For the bundled Ollama profile, set OLLAMA_BASE_URL=http://ollama:11434/v1
docker compose --profile models --profile https --profile backups up -d --build
docker compose exec ollama ollama pull qwen2.5:3b
# Optional independent fallback:
docker compose exec ollama ollama pull llama3.2:3b
```

Open `https://your-domain`. Create an account (or try local text inference using the limited guest option). In **Settings → Connect a device**, install the APK and open the connection link, or enter the same HTTPS address in the app's Settings. Sign in on both platforms for the same balance and history. There is no permanent public RS AI service URL baked into this build.

For localhost-only evaluation, omit the `https` profile, open `http://localhost:3000`, and set `COOKIE_SECURE=false` **only** for local HTTP. `/api/*` always uses the same origin as the browser; internal Docker hosts are never called by browser code. The APK does not allow cleartext HTTP.

## What runs

| Area | Implementation |
|---|---|
| Clients | Flutter/Dart Android phone & tablet UI; TypeScript/React/Next.js web UI, responsive navigation, dark/light themes, workspace search, inbox, history, bookmarks, settings and plans. |
| Identity | Argon2id password hashes, expiring revocable sessions, HttpOnly web cookies, Android encrypted storage, optional verified Google ID tokens. Server-local single-use admin enrollment with encrypted TOTP secrets, replay protection, rate limits, and audit records. |
| AI | Durable PostgreSQL queue; provider routing/health, text fallback, credit reservation, per-attempt usage and invoice reconciliation. Real HTTP adapters for text, vision, image, video, audio and search. No provider key is sent to either client. |
| Business | Editable LKR catalog, currency-isolated reporting, prepaid monthly/yearly terms, manual renewal and scheduled plan changes, credit packs, grants, expiry, hosted PayHere checkout, signed notifications, merchant retrieval and full refund submission/reconciliation. |
| Accounting | Immutable matched debit/credit postings, idempotent settlement, nonnegative credit lots, expense and income posting, invoice payables, management P&L, per-model/feature cost attribution, charts, paginated search, PDF and CSV journal export. |
| Operations | PostgreSQL migrations, restricted runtime database role, Redis rate limiting (transactional PostgreSQL fallback for development), worker lease recovery, Caddy TLS, daily backup job, status and audit console, GitHub Actions build/test pipelines. |

## Read before deployment

- [Deployment, installation and maintenance](docs/OPERATIONS.md)
- [Provider contracts, infrastructure and costs](docs/PROVIDERS.md)
- [Accounting policies and integrity guarantees](docs/ACCOUNTING.md)
- [Android source, signing and installation](mobile/README.md)
- [Verification and production launch gates](docs/VERIFICATION.md)

Self-hosted inference needs model weights and compute. Commercial generation, Google identity, web research and merchant processing need their respective external services. The server rejects unavailable operations; it does not generate a pretend result. Subscription billing here is **prepaid**, not an automatic card mandate. The APK is an **installable, test-signed prerelease**, not a store-signed production app. Notifications are in-app, not push. The evidence document distinguishes contract tests from live-provider acceptance.

```
mobile/                Flutter application, native Android project & Gradle wrapper
web/                   Next.js workspace and /admin console, local fonts & brand artwork
backend/rsai/          Identity, gateway, queue, billing, finance, administration
backend/migrations/    Ordered, checksummed PostgreSQL migrations
backend/catalog.json   Editable installation seeds (not checkout price constants)
backend/tests/         Isolated PostgreSQL/concurrency tests and test-only transport
web/tests/             Chromium cross-client, responsive UI and privacy tests
deploy/                TLS, database permissions, backups, CI-only Compose override
.github/workflows/     Android compilation, emulator installation, browser & DB verification
```
