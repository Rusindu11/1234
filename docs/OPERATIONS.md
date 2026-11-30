# Deployment and operations

## Topology and sizing

Browser → HTTPS/Caddy → Next.js → FastAPI → PostgreSQL. The Android REST client uses the same HTTPS origin. A worker claims PostgreSQL jobs and contacts inference services over private networking. Redis shares abuse counters between API replicas; monetary balances never depend on cache availability. Managed PostgreSQL and Redis can replace the Compose services using their connection URLs.

Start with a Linux host, Docker Compose v2, persistent disks, 2–4 CPUs and 4 GB RAM for the application services **excluding inference**; building images and loading local models needs additional RAM/disk. Size inference to the actual context, quantization, and worker count. Set DNS to the host, allow inbound 80/443 for Caddy certificate issuance/renewal, and only expose HTTPS publicly. PostgreSQL, Redis, Ollama and the worker have no published TCP ports. `web` maps to server loopback for local diagnostics. Never expose a raw, unauthenticated inference server on a public interface.

1. Run `python3 scripts/configure.py` to generate private DB passwords and the MFA encryption key. Back up that key securely; losing it invalidates MFA secrets. Use a managed secret store in production. Generated passwords are URL-safe; percent-encode reserved URL characters if replacing them manually.
2. Set `PUBLIC_ORIGIN=https://your-domain` and `RS_DOMAIN=your-domain` in `.env`. Add providers following `PROVIDERS.md`. Pick the merchant environment **before** creating orders; keep sandbox and live DBs, merchant IDs, callback origins and keys separate.
3. Start Compose as in the README. The owner-only migration job applies ordered, hash-checked SQL and seeds the catalog once. The application role `rs_app` has no DDL, truncate, or update/delete permission on journals and audit records. Runtime starts with `AUTO_MIGRATE=0` and refuses a mismatched schema. Never edit a previously applied migration: add a new numbered SQL file.
4. `docker compose ps`, `docker compose logs --tail=80 api worker`, and `curl https://your-domain/api/health` validate basic health. Wait for the worker's periodic model probe. Pull the exact model named in the admin catalog; “configured” alone is not proof it is running.
5. Enroll the administrator (below). Set model priority, operation price, plan access, usage limits, currencies, and package discounts. Seed prices are illustrative editable business inputs, not financial advice or fixed prices in either client.
6. Install the APK and connect to the same origin. Test sign-in, chat and the financial policies with real devices and the merchant sandbox before enabling any real charge.

## Phone connection check

1. For a temporary Arena preview, reopen the workspace and open the current web **Live Preview** rather than a saved tab. For a deployed service, use its configured `PUBLIC_ORIGIN`.
2. In the phone's browser, open `/api/health` on that same HTTPS address. A response of `{"status":"online","database":"online"}` confirms the phone reached the API and database **through the web address**. It does not test model or payment availability. A successful check on the server's `localhost` alone does not prove the phone can reach it.
3. If the browser shows the hosting provider's **502 / Sandbox not found** page instead, the request did not reach RS AI. Reinstalling the APK or changing the account password will not restore the preview. If the current Live Preview is also unavailable, use an always-on deployment with a trusted HTTPS address as described above. A static site or APK download alone cannot run the backend and worker.
4. Once the check succeeds, open the web app at the same address **without** `/api/health`. Use **Settings → Connect a device → Open in RS AI**, or enter just that HTTPS origin in the APK's **Settings → Server address**. Pick only a server you trust; different deployments may have different accounts and data.

## Private admin enrollment

There is **no network bootstrap endpoint**. Set `ADMIN_BOOTSTRAP_CODE` privately to the one-time value requested by the project owner. The value is deliberately absent from source code, public build artifacts, images and examples. Run on the server:

```sh
docker compose --profile admin run --rm provision bootstrap --email owner@your-domain
```

Enter the bootstrap value at the hidden prompt, set and confirm a password of at least 16 characters, enroll the displayed TOTP URI into an authenticator **locally**, and enter a fresh code. Clear terminal scrollback. Use a fresh dedicated email, not a registered user account. The database consumes the setup flag in the same transaction as creation, under an advisory lock. Remove `ADMIN_BOOTSTRAP_CODE` from the secret environment immediately. The provisioning profile is not a public service. `/admin` requires a password + MFA; an ordinary user, Google token or old non-MFA session cannot access these APIs.

For routine rotation: `docker compose --profile admin run --rm provision rotate --email owner@your-domain`. This requires existing credentials/MFA, enrolls a new secret and revokes earlier sessions. Securely document break-glass DB-owner recovery with dual control; there is no default recovery password.

## Separate web/API deployment

Build the API from `backend/Dockerfile`. Run `python -m rsai.db` with an owner connection once per release; apply `deploy/privileges.sql` after creating the runtime role. Run separate `uvicorn rsai.main:app --host 0.0.0.0 --port 8000 --no-access-log` and `python -m rsai.worker` processes with the same runtime DB, Redis and provider config. For a native Python environment: Python 3.11+, `pip install -c backend/constraints.txt -r backend/requirements.txt`, `PYTHONPATH=backend`. `DATABASE_URL` is mandatory. Schema migration can be automatic for an isolated developer DB; never use that owner connection for public runtime traffic.

Build `web/Dockerfile` with `--build-arg API_INTERNAL_URL=https://your-private-api` or set `API_INTERNAL_URL` **at web build time** and run `npm ci && npm run build` inside `web`. This is a server deployment, not a static export: use standalone Node output or `npm run start`. For manual standalone deployment copy `.next/static` and `public` into `.next/standalone/.next/static` and `.next/standalone/public`, then run `HOSTNAME=0.0.0.0 PORT=3000 node .next/standalone/server.js`. Do not put any provider key in Next.js public variables. Only relative `/api` URLs go to browsers. The production domain must use trusted TLS, secure cookies, and correctly configured same-origin forwarding.

## Scaling and recovery

- Scale stateless API/worker containers; `docker compose up -d --scale worker=2` runs two independent claimers. PostgreSQL uses `FOR UPDATE SKIP LOCKED`. Each worker processes one operation at a time. Match concurrency to provider quota and RAM; bound DB connections using `DB_POOL_SIZE`. Place a load balancer in front of web replicas.
- Jobs are admitted only after feature/plan/credit checks. Lost leases release reservations rather than retrying potentially billable operations. Reconcile unknown upstream costs against provider invoices. Admin → System shows worker heartbeats, queue state, errors, attempts and audit records. Public health does not expose user or financial data.
- Apply request-size, connection, DDoS and per-IP rules at the trusted edge. Application throttling does not trust client-supplied forwarding headers. Behind one reverse proxy, IP limits may be shared between legitimate users; deploy trusted edge limits for large rollouts. Redis failure rejects rate-limited operations instead of silently disabling limits.
- Daily `pg_dump -Fc` backups under profile `backups` are verified with `pg_restore --list` and kept for 14 days on a persistent volume. This is **not off-site disaster recovery**. Encrypt disks, replicate snapshots to access-controlled off-site storage, back up the MFA encryption key separately, and enable managed WAL/PITR for production. Check disk usage, backup age, CPU, memory, provider error rates, queue age and payment discrepancy alerts with your monitoring system.
- Restore into a **new, isolated DB**, not the live database: `pg_restore --exit-on-error --no-owner -d <empty-recovery-db> <snapshot.dump>` using authorized owner credentials. Verify migration checksums, balanced journals, row counts and a sample account before switching connection strings. Reapply runtime grants. Never run the test suite against a production DB.
- Updates: verify backups, test in staging, drain workers, run the migration job once, then roll out matching API/worker and web images. Rebuild the APK when its API contract or native dependencies change. Pin deployment image digests and implement restore drills before public launch.

## Privacy and retention

Sessions are hashed in PostgreSQL and expire (7 days for users, 8 hours for MFA admin). Web cookies are HttpOnly with SameSite=Lax by default; Android tokens are encrypted locally. The intentionally embedded development preview opts into Secure, SameSite=None, top-level-site-partitioned cookies via `EMBEDDED_PREVIEW_COOKIES=1`; production Compose does not enable this exception. State-changing browser calls still require the custom client header. Uploads are private, owner-scoped, limited to 8 MB and bounded per user. Images are decoded and re-encoded; PDF extraction occurs in a CPU/memory-limited subprocess. Treat files and model output as untrusted. Chat text renders as text, not executable HTML. No prompt is executed as code. Avoid placing private data in prompts to third-party providers; negotiate their region/retention policy.

Settings → Delete my workspace removes threads, content, file bytes, sessions, name and sign-in credentials. It retains pseudonymous account IDs, verified payment totals and operational/accounting records for reconciliation. Password accounts must reauthenticate; federated/guest deletion requires recent sign-in. Pending financial operations and running jobs must resolve first. Deletion from existing backups follows retention. Adopt a jurisdiction-specific privacy notice, retention limits and verified support/recovery process before launch.
