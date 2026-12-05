# REST & WebSocket API Documentation

Base URL (production): `https://trader.yourdomain.com`  
All authenticated endpoints require `Authorization: Bearer <access_token>`.  
High-risk endpoints additionally require a valid **TOTP 2FA** code (`totp_code`).

---

## 1. Health & Observability

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/health` | None | Liveness probe returning current `mode`, `execution_mode`, and `ws_connections`. |
| `GET` | `/metrics` | Internal | Prometheus metrics (`trader_equity_usdt`, `trader_daily_pnl_usdt`, `trader_kill_switch_active`, `trader_clock_drift_ms`, `trader_orders_total`, `trader_rejections_total`, `trader_execution_slippage_bps`). |

## 2. Authentication & 2FA

| Method | Path | Body | Description |
| --- | --- | --- | --- |
| `POST` | `/api/v1/auth/login` | `{username, password, totp_code}` | Returns short-lived JWT `access_token` (15m) + single-use rotating `refresh_token` (7d). |
| `POST` | `/api/v1/auth/refresh` | `{refresh_token}` | Rotates refresh token. Replay of a previously used token immediately revokes the entire token family. |
| `GET` | `/api/v1/auth/totp-uri` | Bearer | Returns `otpauth://` URI for authenticator apps. |

## 3. Dashboard & Trading Mode

| Method | Path | Auth / 2FA | Description |
| --- | --- | --- | --- |
| `GET` | `/api/v1/dashboard` | Bearer | Full snapshot: account equity, daily PnL, open positions (SL/TP), pending approvals, kill switch, Go-Live Gate status, config version, clock drift. |
| `POST` | `/api/v1/mode` | Bearer + **2FA** (for `LIVE` or `AUTO`) | Switch `PAPER`/`TESTNET`/`LIVE` or `MANUAL_APPROVAL`/`AUTO`. Backend rejects `LIVE` or `AUTO` unless Go-Live Gate is unlocked and API key permissions pass. |

## 4. Manual Approvals (Default Execution Mode)

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/api/v1/approvals` | Lists pending signals (with `expires_at`), decision history, and approval-vs-outcome override statistics. |
| `POST` | `/api/v1/approvals/{approval_id}/approve` | Approves pending signal and **re-runs ALL Risk Manager checks** before execution. |
| `POST` | `/api/v1/approvals/{approval_id}/reject` | Rejects signal with optional `note`. Unactioned signals auto-expire after `approval_timeout_seconds` (default 60s). |

## 5. Trades, Post-Trade Reviews, Weekly Reports & Tax Export

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/api/v1/trades` | Closed trade history and rule-based structured post-trade reviews (MAE/MFE, slippage, fees, funding, regime, what went right/wrong). |
| `GET` | `/api/v1/reports/weekly?period_days=7` | On-demand/weekly report: PnL, Sharpe, drawdown, win rate, profit factor, per-agent stats, losing patterns, rejection summary, advisory parameter suggestions (never auto-applied). |
| `POST` | `/api/v1/trades/export?fmt=csv\|parquet` | Exports trades to CSV or Parquet with companion `.sha256` signature for tax records. |

## 6. AI Agents, Market Microstructure & Backtest Runner

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/api/v1/agents` | Agent health, rolling win rate, effective weight, circuit-breaker status, and Champion-Challenger shadow stats. |
| `POST` | `/api/v1/agents/{agent_name}/override` | Operator suspend/resume or weight boost (`0.1` to `2.0`), audited. |
| `GET` | `/api/v1/ml/status` | Loaded `ml_quant` (HistGBDT) Champion & Challenger versions, SHA-256, OOS walk-forward metrics, shadow agreement, and `model_changed_since_gate`. |
| `POST` | `/api/v1/ml/train` | Trains a calibrated Histogram-GBDT model using Triple-Barrier Labeling + Purged K-Fold (blocked in `LIVE` mode). Registers as `CHALLENGER` by default. |
| `POST` | `/api/v1/ml/promote` | **2FA** — Promotes a registered ML model version to `CHAMPION`, hot-loads into `ml_quant`, and re-locks Go-Live Gate. |
| `POST` | `/api/v1/ml/rollback` | **2FA** — Rolls back `ml_quant` to a prior version and re-locks Go-Live Gate. |
| `GET` | `/api/v1/news` | Per-symbol news sentiment snapshots, critical risk alerts, and scheduled macro blackout events (FOMC/CPI/NFP). |
| `POST` | `/api/v1/news/ingest` | Ingest and deterministically score a news headline (broadcasts WebSocket alert if critical shock detected). |
| `POST` | `/api/v1/news/macro-events` | Schedule a high-impact macro blackout window (default ±15m around release). |
| `POST` | `/api/v1/news/poll` | Trigger an on-demand poll of configured RSS feeds and optional CryptoPanic API. |
| `GET` | `/api/v1/market` | Latest microstructure & derivatives metrics per symbol (OBI, aggTrade flow, VPIN, spread bps, funding z-score, OI delta, futures basis bps). |
| `POST` | `/api/v1/backtest/run` | Runs the shared backtest engine on `{symbol, bars, initial_equity}` with maker/taker fees, slippage, and funding. |
| `POST` | `/api/v1/backtest/walk-forward` | Runs rolling out-of-sample Walk-Forward backtesting (trains ML strictly on past train fold, evaluates OOS with real fees, funding & slippage). |
| `POST` | `/api/v1/backtest/compare-strategies` | Benchmarks single-agent strategies (`trend_only`, `pattern_only`, `scalping_only`, `mean_reversion_only`) vs `full_multi_agent_ensemble` on identical costs. |
| `POST` | `/api/v1/backtest/stress-and-monte-carlo` | Runs Market Crash Simulation (`-15%` flash crash, `+50bps` funding spike, 10-bar exchange gap) + 500-iteration Block-Bootstrap Monte Carlo (`P5 > 85%`). |
| `GET` | `/api/v1/ai/performance` | AI Performance & Drift Monitor: per-agent win rate, PnL, circuit breakers, shadow agreement, and retrain advisory. |
| `GET` | `/api/v1/risk/portfolio-monitor` | Portfolio Risk Monitor: gross/net exposure, continuous liquidation proximity (`SAFE`/`CAUTION`/`DANGER`), and cross-symbol Pearson correlation matrix. |
| `GET` | `/api/v1/auto-trading/status` | Returns autonomous 24/7 AI trading status (running state, ML champion readiness, ticks processed, auto-opened trades). |
| `POST` | `/api/v1/auto-trading/start` | Starts 100% automatic AI trading (bootstraps history, auto-trains MLQuantAgent, sets `AUTO` mode; LIVE still requires Go-Live Gate + 2FA). |
| `POST` | `/api/v1/auto-trading/stop` | Pauses autonomous trading loops and switches execution back to `MANUAL_APPROVAL`. |
| `POST` | `/api/v1/system/backup` | **2FA** — Creates an AES-256-GCM encrypted backup snapshot with SHA-256 checksum and immediately verifies restore integrity. |

## 7. Audited Config, Key Rotation & Logs

| Method | Path | Auth / 2FA | Description |
| --- | --- | --- | --- |
| `GET` | `/api/v1/config` | Bearer | Current config and versioned revision history. |
| `POST` | `/api/v1/config` | Bearer + **2FA** | Updates config within hard caps; major changes automatically re-lock Go-Live Gate. |
| `POST` | `/api/v1/config/rollback` | Bearer + **2FA** | Rolls back to a prior `target_version` and re-locks Go-Live Gate. |
| `POST` | `/api/v1/keys/rotate` | Bearer + **2FA** | Encrypts Binance API key/secret with AES-256-GCM at rest; logs only redacted first 6 / last 4 chars. |
| `GET` | `/api/v1/logs` | Bearer | Rejection logs, alerts, and SHA-256 hash-chained audit entries with chain verification status. |

## 8. Emergency Panel (All Require 2FA + Biometric/5s Hold in APK)

| Method | Path | Description |
| --- | --- | --- |
| `POST` | `/api/v1/emergency/cancel-all` | Cancels all regular (`/fapi/v1/allOpenOrders`) AND conditional algo (`/fapi/v1/algoOpenOrders`) orders. |
| `POST` | `/api/v1/emergency/flatten-all` | Closes all open positions via reduce-only orders and cancels all orders. |
| `POST` | `/api/v1/emergency/kill-switch` | Activates manual kill switch (requires manual 2FA re-arm) and cancels resting orders. |
| `POST` | `/api/v1/emergency/rearm` | Manually disengages kill switch and clears post-recovery entry pause. |

## 9. Go-Live Gate & Signed APK Updates

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/api/v1/golive/status` | Shows all 16 gate criteria, failed checks, and 14-day 10% ramp cap status. |
| `POST` | `/api/v1/golive/evidence` | Updates recorded gate evidence (testnet/shadow/backtest/drills). |
| `POST` | `/api/v1/golive/unlock` | Requires 2FA + exact phrase `"I can afford to lose this capital."` + all checks passing. |
| `GET` | `/api/v1/apk/latest` | Returns latest release APK version, SHA-256 checksum, and release signing certificate SHA-256. |
| `GET` | `/api/v1/apk/download/{filename}` | Streams signed APK over HTTPS for verified in-app sideload update. |

## 10. Real-Time WebSocket (`/ws/stream?token=<access_token>`)

- On connect: server sends `{"type": "snapshot", "seq": N, "data": <DashboardSnapshot>}`.
- Every `15s` idle: server sends `{"type": "heartbeat", "seq": N}`; client replies `{"type": "pong"}`.
- On events (`approval_pending`, `position_opened`, `trade_closed`, `emergency`, `config_updated`): server pushes sequenced delta/event frames.
- Auto-resync: client sends `{"type": "resync"}` whenever a sequence gap or reconnect occurs and receives a fresh full snapshot.
