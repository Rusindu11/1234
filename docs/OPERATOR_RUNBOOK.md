# 7-Day Operator Runbook & Go-Live Procedure

Safety and correctness come before profit. Never skip steps or bypass the Go-Live Gate.

---

## Daily Routine (Every Day — 10 Minutes)

1. **Dashboard & Health**: Verify `/health` is OK, WebSocket stream is green, clock drift `< 500ms`, and no symbols are auto-disabled for slippage (`p95 > 15 bps`).
2. **Audit Integrity**: Open **Logs** in the Android APK and confirm `Hash-Chained Audit Log: VERIFIED`.
3. **Positions & Protective SLs**: Confirm every open position has an active `STOP_MARKET` (`closePosition=true`) conditional algo order on Binance.
4. **Approvals & Reviews**: Inspect recent Post-Trade Reviews and override-vs-auto statistics.
5. **Backups**: Verify daily `.sql.gz.enc` + `.sha256` encrypted backup landed off-box.

---

## 7-Day Pre-Live Validation & Ramp Runbook

### Day 1 — Paper Mode & Chaos Drills
- Boot stack in `TRADING_MODE=PAPER`, `EXECUTION_MODE=MANUAL_APPROVAL`.
- Execute test signals through the Approval Queue (approve 1, reject 1, let 1 expire after 60s).
- Confirm audit log records every decision with valid SHA-256 chain.
- Verify Android APK: `FLAG_SECURE`, 15-minute auto-logout, Sinhala/English toggle, and 5-second emergency hold.

### Day 2 — Binance Testnet Bootstrap & Reconciler Kill -9 Drill (3×)
- Switch to `TRADING_MODE=TESTNET` with Binance Testnet API keys.
- Verify boot log sets `ISOLATED` margin, leverage `<= 3x`, consistent position mode, and fetches `/fapi/v1/commissionRate` + `/fapi/v1/exchangeInfo`.
- Open a Testnet position with `POST_ONLY LIMIT` + Algo `STOP_MARKET` + Algo `TAKE_PROFIT_MARKET`.
- **Chaos Drill (repeat 3 times):**
  1. `docker kill -s KILL <engine_container>` while a position is open.
  2. Delete the protective SL manually on Testnet UI (once during drill).
  3. Restart container (`docker compose up -d engine`).
  4. Verify Reconciler detects the position, restores the missing `STOP_MARKET` algo SL automatically, and emits a `CRITICAL` alert.

### Day 3 — Emergency Panel & External Dead-Man's Switch Drill
- Deploy `deadmans_switch/` on an independent host with a **Testnet trade-only key** (no withdrawal).
- Verify 30s heartbeats arrive at `/status`.
- Stop heartbeats (`docker compose stop engine`) and wait 95 seconds (3 misses).
- Verify dead-man's switch cancels BOTH regular (`/fapi/v1/allOpenOrders`) AND conditional algo (`/fapi/v1/algoOpenOrders`) orders and closes the open Testnet position.
- Test Android Emergency Panel (`CANCEL ALL`, `FLATTEN ALL`, `KILL SWITCH`, `REARM`).

### Day 4 — 90-Day Purged-CV Backtest, Monte Carlo & Stress Suite
- Run 90-day historical backtest with Purged K-Fold + embargo and realistic maker/taker fees, slippage, and 8h funding.
- Confirm:
  - Backtest Sharpe `> 1.0`
  - Block-bootstrap Monte Carlo `P5 equity > 85%` of starting equity
  - Stress tests pass: `-15%` flash crash, `+50 bps` funding spike, 10-bar exchange gap.

### Day 5 — Testnet Soak Review (>= 14 Days & >= 200 Trades Required)
- Confirm Testnet soak metrics meet ALL thresholds:
  - Duration `>= 14 days`, Trades `>= 200`
  - Sharpe `> 1.0`, Profit Factor `> 1.3`, Max Drawdown `< 15%`.

### Day 6 — Shadow Mode on Live Feed (>= 5 Days Required)
- Run Champion model on live market data feed in shadow mode (zero live orders) for `>= 5 days`.
- Confirm Shadow Sharpe and Profit Factor are within `+/- 25%` of Testnet metrics.
- Create separate Binance Mainnet API keys with:
  - **Withdrawals OFF**
  - **IP Whitelist ON** (static VPS IP only; emergency key restricted to dead-man's host IP)
  - Separate keys: `trading`, `readonly`, `emergency`.
- Run API key permission check (`safe_for_live == true`) and verify `daily_loss_limit_pct <= 2.0%`.

### Day 7 — Go-Live Gate Unlock & 14-Day 10% Ramp Monitoring
- Submit verified evidence to `/api/v1/golive/evidence`.
- Unlock gate via `/api/v1/golive/unlock` with 2FA and exact phrase:
  `I can afford to lose this capital.`
- Confirm backend enforces the **10% capital ramp cap** for the first 14 days.
- Keep `EXECUTION_MODE=MANUAL_APPROVAL` during initial live ramp. Only enable `AUTO` later with explicit 2FA once comfortable.

---

## Incident Playbooks

| Incident | Automated Response | Operator Action |
| --- | --- | --- |
| **Black-Swan Shock** | Cancels resting entries, verifies SLs, reduces exposure with reduce-only slippage guard, 30m kill switch, CRITICAL alert | Inspect positions & market liquidity before re-arming |
| **Exchange Outage / 5xx** | Pauses new entries, queries by `clientOrderId`/`clientAlgoId` before resending, does NOT close blindly | Wait for exchange recovery; verify Reconciler report is clean |
| **Clock Drift > 500ms** | Pauses all new entries automatically | Check `chrony`/`systemd-timesyncd` NTP sync on VPS |
| **Symbol p95 Slippage > 15 bps** | Auto-disables that symbol + CRITICAL alert | Review order book liquidity and POST_ONLY offset before re-enabling |
| **Database Restore / Disaster Recovery** | Entries start **PAUSED** (`entries_paused_recovery=true`) | Run Reconciler vs Binance, inspect open positions, then confirm resume with 2FA |
| **Major Config or Model Change** | Backend automatically **re-locks LIVE** Go-Live Gate | Re-run backtest, shadow comparison, and Go-Live Gate checklist |
