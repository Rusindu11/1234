# Trading data — the third domain of the merged model

This directory holds the trading corpus. Nothing here is scraped from a live
exchange: this environment has no route to `api.binance.com`, so the market
tables are generated and labelled as such.

```
data/trading/
  sources/            verbatim inputs (git-ignored; regenerate or re-export)
    cse_audit_report.txt        Google Drive export: CSE 2019-2026 review
    binance_bot_guide.txt       Google Drive export: Binance bot build guide
    neuraltrader_docs.txt       neuraltrader_ai README + architecture docs
    trader_ui_signals.txt       BUY/SELL/HOLD signal text from the trading UI
  corpus.txt          2.9 MB: documents + licensed repos + market tables
  manifest.json       every source with bytes and licence
```

## What is in the corpus

| kind | detail |
| --- | --- |
| Your documents | 4 files, ~51 KB, verbatim (ASPI closes, turnover, market cap, sector moves, indicator and risk rationale) |
| Trading repositories | 10 permissively licensed GitHub repos (Apache-2.0 / MIT), ~2.3 MB of Python and docs — `zipline`, `FinRL`, `qlib`, `TradingAgents`, `Vibe-Trading`, `QuantDinger`, `daily_stock_analysis`, … |
| Market tables | 30 OHLCV CSVs (BTC/ETH/BNB/SOL/XRP × 1m/5m/15m/1h/4h/1d) with `rsi14`, `ema20`, `ema50`, `atr14` columns; 120 closed trades as CSV **and** JSONL; a risk-event log |

The tables are a seeded random walk. They exist so the model learns the
*format* — `timestamp,open,high,low,close,volume,…`, trade rows with side, entry,
exit, fee, pnl, exit reason — not because the numbers mean anything.

## Rebuild

```bash
python scripts/fetch_trading.py                           # documents + tables
python scripts/fetch_trading.py --repos --target-mb 2.5    # + licensed repos
python scripts/merge_corpora.py                            # + Shakespeare + code
```

If a `sources/*.txt` file is missing, `fetch_trading.py` skips it and the rest of
the corpus still builds. To add your own material, drop a UTF-8 file in
`sources/` and pass it with `--local`.
