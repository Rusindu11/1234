# AI USD-M Futures Trading System — 24/7 Workflow

An autonomous **USD-M perpetual futures** desk for Binance, built as a strict, auditable
pipeline:

```
live data ─▶ causal features ─▶ 7 AI agents ─▶ meta-controller ─▶ hard risk manager ─▶ execution ─▶ audit chain
```

The system is designed around one non-negotiable rule: **no agent, model, or API call can
size or place a trade.** Agents only emit bounded opinions; a deterministic risk manager is
the sole author of order sizes and the only component that can veto.

---

## 1. What is implemented

| Layer | Module | Highlights |
|---|---|---|
| 1. Data & news | `data/`, `runtime/feeds.py` | Binance kline/depth/aggTrade/markPrice over WS + REST backfill, RSS news ingestion, FOMC/CPI/NFP calendar, synthetic & replay feeds for offline demos |
| 2. Feature engine | `features/engine.py` | **18 causal features**, closed candles only, one code path for live and backtest |
| 3. Seven agents | `agents/` | Trend, ML Quant (HistGBDT), Scalping, Mean-Reversion, News Sentiment, Regime, Anomaly (veto) |
| 4. Meta-controller | `meta/controller.py` | conviction-weighted consensus, MTF veto, **2× cost filter**, news/macro blackout, spread gate, circuit breakers |
| 5. Hard risk manager | `risk/manager.py` | 3× leverage cap (5× hard ceiling), 0.5 %/trade, 2 % daily stop, 10 % max DD, portfolio heat, kill switch, trailing stops |
| 6a. Web console | `console/` | live desk, positions, **60 s approval queue**, audit viewer, go-live gate, backtest runner — **English + සිංහල** |
| 6b. Execution & safety | `execution/` | bracketed entries (algo SL/TP in `closePosition` mode), reconciliation, dead-man switch, panic flatten |
| Audit | `audit/log.py` | SHA-256 hash-chained append-only log, tamper/deletion/reorder detection, 16-point go-live gate |
| Research | `backtest/` | walk-forward ML training with purged labels, event-driven backtester that runs the **same** agents/meta/risk code |
| API | `api/` | FastAPI + WebSocket, JWT + TOTP 2FA, audited control endpoints |

All numbers below are enforced in code and covered by tests (`tests/test_risk.py`).

---

## 2. Quick start (paper mode, no keys, no network)

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt

# 1) create operator credentials
python -m futures_ai.cli hash-password     # -> FAI_PASSWORD_HASH
python -m futures_ai.cli totp-secret       # -> FAI_TOTP_SECRET + otpauth:// URI
export FAI_PASSWORD_HASH='...' FAI_TOTP_SECRET='...' FAI_JWT_SECRET="$(python -c 'import secrets;print(secrets.token_urlsafe(48))')"

# 2) run the desk + console
PYTHONPATH=src python -m futures_ai.cli serve --port 8000
#    open http://localhost:8000  -> sign in -> watch the desk work
```

Paper mode uses the **synthetic feed** (accelerated clock, 1 bar / 3 s) so the full pipeline is
observable with zero connectivity. It auto-trains the ML agent on the backfilled bars on first
start. Click **Go-Live Gate** to see the 16 checks; click **Audit** to verify the hash chain.

On first start the desk auto-trains the ML agent on the backfilled bars. The
backtest tab returns numbers such as `win_rate 0.64 / profit_factor 2.14` — **ignore them**:
that is a fixed random seed over structured noise. What matters there is
`hit_after_cost` in the ML panel (out-of-sample, after fees) which hovers around 0.49 —
i.e. no edge, exactly as it should be on data with no edge.

```bash
# research / CI without a server
PYTHONPATH=src python scripts/demo_flow.py                 # gate -> decision -> 60s approval -> kill switch
PYTHONPATH=src python scripts/calibrate_desk.py            # gate-by-gate desk diagnostics
PYTHONPATH=src python scripts/download_klines.py --days 120 # real candles (needs exchange access)
PYTHONPATH=src python -m futures_ai.cli train              # walk-forward ML + metrics
PYTHONPATH=src python -m futures_ai.cli backtest           # metrics JSON
PYTHONPATH=src python -m futures_ai.cli gate               # 16-point readiness
python -m pytest -q                                        # 172 tests
```

---

## 3. From paper to live (the only supported path)

1. **Paper ≥ 4 weeks.** On synthetic and replay data. No exceptions.
2. **Testnet ≥ 2 weeks.** `FAI_MODE=testnet` + testnet keys. Compare fills, fees, funding and
   slippage against the paper model; a systematic gap means the simulator is lying to you.
3. **Train on real candles**, then verify out-of-sample economics — not accuracy:
   ```bash
   PYTHONPATH=src python -m futures_ai.cli train --csv btc_15m.csv --out runtime/models/ml_quant.joblib
   ```
   The report prints `hit_after_cost` (out-of-sample directional hit-rate *after* fees and
   slippage). If that is not clearly > 0.5, **do not go live**; the desk has no edge.
4. **Read the gate.** `GET /api/gate` must return `passed: true` (16/16). It blocks on missing
   credentials, missing 2FA, unlatched kill-switch state, stale feeds, clock skew > 1 s, a
   missing model artefact, a broken audit chain, or an unsafe risk envelope.
5. **Arm explicitly.** `POST /api/control/arm` (operator JWT). Until armed, live mode executes
   nothing. Arming is audited with the full gate snapshot.

> The risk envelope lives in `config.py::RiskLimits` — it is deliberately **not** an env var.
> Changing it requires a code change and a review.

---

## 4. How the decision actually works

**Consensus.** Each voting agent returns `direction ∈ [-1,1]` and `confidence ∈ [0,1]`.
The meta-controller computes a conviction-weighted consensus over the agents that voted:

```
net = Σ (w_i · dir_i · conf_i) / Σ w_i        over participating agents only
net *= conviction(weighted directional agreement)   ∈ [0.6, 1.25]
```

Silent agents do not dilute the mean (otherwise the desk could only trade when all seven
agree, which never happens), but **participation is gated**: ≥ 2 voters and ≥ 25 % of desk
weight. Directional agreement is a separate gate, not a multiplier — at `|mean| ≈ 0.3` with
split voters, agreement ≈ 0.7 while the mean is still a legitimate edge.

**Gates, in order** (each is recorded in the audit trail):

| Gate | Rule |
|---|---|
| Anomaly | anomaly agent veto ⇒ block (thin book, spread spike, volume shock, funding blow-off) |
| MTF veto | higher-timeframe bias opposes the trade ⇒ penalise; block if strong and unconvincing |
| Regime | `chaos` blocks and latches a breaker; `range` halves the scalping weight |
| Participation | ≥ 2 voters, ≥ 25 % effective weight |
| Thresholds | `|net| ≥ 0.22`, agreement ≥ 0.28 |
| Liquidity | quoted spread ≤ 12 bps |
| **Cost filter (2×)** | bracket expectancy must beat **2× round-trip cost** (2 fees + 2 slippages + full spread) |
| Blackout | no new entries 15 min before / 10 min after high-impact events |
| Breakers | vol spike, spread spike, stale quote, funding settlement window ⇒ latched cooldown |

**Bracket expectancy.** For a stop at `1.6×ATR` and a target at `2R`,
`EV = (1+R)·p − 1` in R units, with `p` estimated conservatively from consensus strength
(0.44 → 0.60). `EV` is converted to bps via the ATR stop distance and compared against costs.
This is why the desk abstains on tight-volatility chop: 1R is simply too small to pay for a
round trip.

**Risk manager (R1–R12).** kill switch → daily loss → drawdown → loss streak → position slots →
no pyramiding → portfolio heat 2 % → per-symbol exposure → leverage clamp (3×, hard 5×) → stop
sanity band (0.25 %–5 %) → liquidation buffer → 0.5 % risk sizing. Quantity is floored to
1e-6 so rounding can *never* push realised risk above the authorised 0.5 %.

---

## 5. Safety architecture

- **Causality.** Every feature at bar *i* is a pure function of bars `≤ i`; the store exposes
  only candles closed for > 2 s. Tests assert prefix stability and that appending future bars
  cannot change any earlier feature row.
- **One pipeline.** The backtester constructs the same `FeatureEngine`, agents, `MetaController`
  and `RiskManager` used live. There is no second implementation to drift.
- **Brackets are mandatory.** After an entry fill the OMS places `STOP_MARKET` +
  `TAKE_PROFIT_MARKET` with `closePosition=true`. If bracket placement fails, the position is
  **immediately flattened** — a naked position is treated as a bug.
- **Dead-man switch.** The trading loop beats a heartbeat; after 3 missed beats (135 s) the
  switch flattens everything and latches the kill switch. A process crash therefore cannot
  leave unprotected risk.
- **Kill switch flattens at the exchange, not just locally**, then reconciles.
- **Audit chain.** `hash = sha256(prev_hash ‖ canonical_json)`; verification detects edits,
  deletions and reordering. In Postgres a trigger makes UPDATE/DELETE impossible.
- **Console auth.** Password → 6-digit TOTP → JWT. Kill/flatten/close additionally require
  re-typed confirmation words **and** a fresh TOTP code.
- **60-second manual approval (live default).** An entry that passed meta + risk is queued as a
  fully specified order (qty, stop, targets, leverage) with a hard 60 s TTL. Approving re-runs
  the risk manager at the *current* price, so a stale intent can never execute; expired intents
  are discarded and audited. `FAI_MANUAL_APPROVAL=0` disables this for testnet/paper.

## 6. Known limitations (read before trusting anything)

- **Backtest results on synthetic data prove plumbing, not profit.** The synthetic generator
  is volatility-clustered but has no exploitable structure; the desk correctly trades very
  little on it. Real tuning must happen on real exchange candles with walk-forward folds.
- **Fill model is optimistic on entries** (taker at mid ± configured slippage). Testnet
  comparison is mandatory before live.
- **News sentiment is a lexicon, not an LLM.** Deterministic and cheap by design; it nudges
  direction, never dominates it, and abstains below 2 relevant items.
- **No ML model ships in the repo.** You must train your own; the go-live gate enforces it.
- The macro calendar ships 2026 FOMC/CPI/NFP dates as static data — update yearly.

## 7. Repository layout

```
src/futures_ai/
  config.py         all limits, symbols, fees, intervals
  schemas.py        pydantic domain models (the only data contract)
  data/             binance REST/WS parsers, store, news
  features/         causal feature engine (18 features)
  agents/           the seven agents + base contracts
  meta/             meta-controller, circuit breakers
  risk/             hard risk manager, sizing, trailing
  execution/        binance client, paper exchange, OMS, dead-man
  audit/            hash chain, go-live gate
  runtime/          engine (single cycle), feeds, event bus
  backtest/         event-driven backtester, walk-forward ML trainer, synthetic data
  api/              FastAPI app, auth (JWT + TOTP)
  console/          no-build web console (EN / සිංහල)
tests/              172 tests: features, agents, meta, risk, execution, audit, approvals, API, console
sql/                Postgres audit + ledger schema
scripts/            calibrate_desk.py
```

## 8. License

GPL-3.0-or-later (see `LICENSE`).

## 9. Risk disclaimer

Futures trading with leverage can lose more than your initial margin. This repository is
engineering work, not investment advice; the default limits are conservative but they are not
a guarantee against loss. Trade only capital you can afford to lose entirely, and use the
testnet path above.
