# AI USD-M Futures Trading System + Android Control APK

A production-grade 24/7 AI trading system for **Binance USD-M Futures** built with **safety and correctness before profit**. Everything runs first in **PAPER** and **TESTNET** modes with **MANUAL_APPROVAL** enabled by default. **LIVE** mode is strictly locked server-side behind the **Go-Live Gate** (Section 9) and never touches real funds until every check passes and you explicitly unlock it with 2FA.

> **Disclaimer:** This system never promises profit. Futures trading carries substantial risk of loss. Only trade capital you can afford to lose.

---

## Conservative Section 0 Defaults Applied

| Parameter | Default | Hard Cap | Notes |
| --- | --- | --- | --- |
| Intended Capital (`INTENDED_CAPITAL_USDT`) | **100.0 USDT** | — | Conservative default because `<<AMOUNT>>` was unspecified (never guessed upward) |
| Symbol Allowlist | `BTCUSDT, ETHUSDT, SOLUSDT` | PERPETUAL + TRADING only | Editable in app (audited) |
| Leverage Cap | `3x` | **Hard max `5x`** | Enforced in config + client + risk manager |
| Risk per Trade | `0.5%` of equity | **Hard max `1.0%`** | `Size = risk$ / (k × ATR)` |
| Daily Loss Limit | `2.0%` | `<= 2.0%` required for LIVE | Triggers daily kill switch |
| Max Drawdown | `10.0%` | — | Full stop; requires manual 2FA re-arm |
| Execution Mode | `MANUAL_APPROVAL` | — | 60s configurable expiry; `AUTO` requires Go-Live Gate + 2FA |
| Trading Mode | `PAPER` | — | `PAPER` / `TESTNET` / `LIVE` (server-side) |
| Language Default | `en` (English) | — | Full Sinhala (`si` / සිංහල) + English toggle in Android APK |

---

## Key Binance USD-M Futures API Compliance (Verified Dec 2025/2026)

Effective **2025-12-09**, Binance USD-M Futures migrated conditional orders (`STOP_MARKET`, `TAKE_PROFIT_MARKET`, `STOP`, `TAKE_PROFIT`, `TRAILING_STOP_MARKET`) from `/fapi/v1/order` (which now returns `-4120 STOP_ORDER_SWITCH_ALGO`) to the **Algo Order API**:

- Regular `LIMIT` / `MARKET`: `POST/PUT/DELETE/GET /fapi/v1/order`, `GET /fapi/v1/openOrders`, `DELETE /fapi/v1/allOpenOrders`
- Conditional SL / TP: `POST/DELETE/GET /fapi/v1/algoOrder` (`algoType=CONDITIONAL`, `triggerPrice`, `clientAlgoId`, `closePosition=true`), `GET /fapi/v1/openAlgoOrders`, `DELETE /fapi/v1/algoOpenOrders`
- User Data Stream handles `ORDER_TRADE_UPDATE`, `ACCOUNT_UPDATE`, and `ALGO_UPDATE`
- Fees fetched from `/fapi/v1/commissionRate` (NOT spot)
- Safe SL replacement: **places the new stop FIRST, then cancels the old stop**

---

## Architecture

```
[Binance USD-M Testnet/Live] <--REST+WS--> [Engine Pipeline (Docker)] <--> [PostgreSQL + Redis]
                                                    |
                                           [FastAPI + WS Hub + Nginx TLS]
                                                    |
                                    (JWT + Refresh Rotation + 2FA + Cert Pinning)
                                                    |
                                          [Android APK (Kotlin/Compose)]
                                          (NEVER holds Binance keys)

[External Dead-Man's Switch (Separate Host)] <--30s Heartbeat-- [Engine]
```

Engine pipeline:
`data ingestion & validation -> shared causal features -> AI Agents (Trend, Scalping, Mean-Reversion, Regime, Anomaly) -> Meta-Controller -> Hard Risk Manager -> Manual Approval Queue / Executor -> Reconciler -> Post-Trade Reviewer`

Backtest and live share the **exact same code path**; only the Executor is swapped (`SimulatedExecutor` vs `BinanceExecutor`).

---

## Quick Start (Local Development & Tests)

```bash
# 1. Create virtualenv & install dependencies
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

# 2. Run the full test suite across all 9 phases (unit, Hypothesis property precision, backtest, chaos, Android i18n)
pytest -v

# 3. Copy environment template (never commit real secrets)
cp .env.example .env

# 4. Run API locally in PAPER + MANUAL_APPROVAL mode
PYTHONPATH=backend/src uvicorn trading_system.api.main:app --host 0.0.0.0 --port 8000
```

## Docker Deployment (VPS)

```bash
cp .env.example .env
# Edit .env with generated AES-256-GCM master key, JWT secret, TOTP secret, and Testnet keys first
docker compose up -d --build
```

---

## Documentation Index

- [API Documentation (`docs/API.md`)](docs/API.md)
- [7-Day Operator Runbook (`docs/OPERATOR_RUNBOOK.md`)](docs/OPERATOR_RUNBOOK.md)
- [VPS Setup & Security Guide (`docs/VPS_SETUP.md`)](docs/VPS_SETUP.md)
- [Android APK Build, Signing & Sideload Guide (`docs/APK_BUILD_AND_SIGNING.md`)](docs/APK_BUILD_AND_SIGNING.md)
