"""Download real Binance USD-M klines to CSV (for honest training/backtests).

    PYTHONPATH=src python scripts/download_klines.py --symbol BTCUSDT --interval 15m --days 120
    PYTHONPATH=src python scripts/download_klines.py --symbol BTCUSDT --interval 15m --days 120 --testnet

Output columns: open_time,open,high,low,close,volume,taker_buy_volume

Notes
-----
* Public endpoint, no API key, no signing.  ~1500 bars per request.
* If the exchange is unreachable (sandboxed CI, restricted network) the script
  exits non-zero with a clear message; it never fabricates data.
* Use the CSV with::

      python -m futures_ai.cli train --csv btc_15m.csv --out runtime/models/ml_quant.joblib
      python -m futures_ai.cli backtest --csv btc_15m.csv --model runtime/models/ml_quant.joblib
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

INTERVAL_MS = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000}


async def fetch(symbol: str, interval: str, days: int, out: Path, testnet: bool) -> int:
    import httpx

    base = "https://testnet.binancefuture.com" if testnet else "https://fapi.binance.com"
    step = INTERVAL_MS[interval]
    total = days * 86_400_000 // step
    rows: list[list] = []
    end = None
    async with httpx.AsyncClient(timeout=20.0) as client:
        while len(rows) < total:
            params = {"symbol": symbol, "interval": interval, "limit": 1500}
            if end:
                params["endTime"] = end
            r = await client.get(f"{base}/fapi/v1/klines", params=params)
            r.raise_for_status()
            batch = r.json()
            if not batch:
                break
            rows = batch + rows
            end = batch[0][0] - 1
            print(f"\r  fetched {len(rows)}/{total} bars", end="", flush=True)
            if len(batch) < 2:
                break
    print()
    if not rows:
        print("no data returned", file=sys.stderr)
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["open_time", "open", "high", "low", "close", "volume", "taker_buy_volume"])
        for k in rows:
            w.writerow([k[0], k[1], k[2], k[3], k[4], k[5], k[9]])
    print(f"wrote {len(rows)} bars -> {out}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="BTCUSDT")
    ap.add_argument("--interval", default="15m", choices=list(INTERVAL_MS))
    ap.add_argument("--days", type=int, default=60)
    ap.add_argument("--out", default=None)
    ap.add_argument("--testnet", action="store_true")
    a = ap.parse_args()
    out = Path(a.out or f"data/{a.symbol}_{a.interval}_{a.days}d.csv")
    try:
        return asyncio.run(fetch(a.symbol, a.interval, a.days, out, a.testnet))
    except Exception as exc:  # noqa: BLE001
        print(f"\nFAILED: {exc}\nThe exchange endpoint is unreachable from this environment.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
