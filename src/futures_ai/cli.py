"""Command line entry point.

    python -m futures_ai.cli hash-password         # create FAI_PASSWORD_HASH
    python -m futures_ai.cli totp-secret           # create FAI_TOTP_SECRET
    python -m futures_ai.cli serve [--port 8000]   # run API + console
    python -m futures_ai.cli train [--symbol BTCUSDT] [--csv path]
    python -m futures_ai.cli backtest [--symbol] [--csv]
    python -m futures_ai.cli gate                  # print go-live gate
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import getpass
import json
import os
import secrets
import sys
from pathlib import Path


def _cmd_hash_password(_: argparse.Namespace) -> int:
    from .api.auth import hash_password

    pw = getpass.getpass("password: ")
    if len(pw) < 8:
        print("password must be at least 8 characters", file=sys.stderr)
        return 1
    if getpass.getpass("confirm: ") != pw:
        print("passwords do not match", file=sys.stderr)
        return 1
    print("\nexport FAI_PASSWORD_HASH='" + hash_password(pw) + "'")
    return 0


def _cmd_totp_secret(_: argparse.Namespace) -> int:
    secret = base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")
    username = os.environ.get("FAI_USERNAME", "operator")
    from .api.auth import totp_uri

    print("\nexport FAI_TOTP_SECRET='" + secret + "'")
    print("\nAdd this to your authenticator app:\n  " + totp_uri(secret, username))
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    os.environ.setdefault("FAI_MODE", args.mode)
    uvicorn.run(
        "futures_ai.api.app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level="info",
        proxy_headers=True,
        forwarded_allow_ips="*",
    )
    return 0


def _load_candles(args) -> dict:
    from .backtest.synth import SynthConfig, synthetic_candles

    if args.csv:
        import pandas as pd

        from .schemas import Candle

        df = pd.read_csv(args.csv)
        tf = 900_000
        out = []
        for i, row in df.reset_index(drop=True).iterrows():
            ot = int(row["open_time"]) if "open_time" in row else i * tf
            out.append(
                Candle(
                    symbol=args.symbol, interval=args.interval,
                    open_time=ot, close_time=ot + tf - 1,
                    open=float(row["open"]), high=float(row["high"]),
                    low=float(row["low"]), close=float(row["close"]),
                    volume=float(row.get("volume", 0)), closed=True,
                )
            )
        return {args.symbol: out}
    return {
        args.symbol: synthetic_candles(
            SynthConfig(symbol=args.symbol, bars=args.bars, seed=args.seed, interval=args.interval)
        )
    }


def _cmd_train(args: argparse.Namespace) -> int:
    from .backtest.ml_train import save_model, train

    data = _load_candles(args)
    candles = data[args.symbol]
    res = train(candles, horizon=args.horizon, folds=4)
    path = save_model(res, args.out or None)
    print(res.summary())
    print("model:", path)
    print("top features:", list(res.feature_importance.items())[:6])
    print("folds:", json.dumps(res.folds, indent=1))
    return 0


def _cmd_backtest(args: argparse.Namespace) -> int:
    from .backtest.engine import BacktestConfig, Backtester
    from .backtest.ml_train import save_model, train

    data = _load_candles(args)
    ml_path = args.model
    if args.train_model:
        res = train(data[args.symbol], horizon=3, folds=4)
        ml_path = save_model(res, Path("./runtime/models/cli_ml.joblib"))
        print("ml:", res.summary())
    cfg = BacktestConfig(symbols=(args.symbol,), interval=args.interval, ml_model_path=ml_path)
    out = Backtester(cfg).run(data).to_dict()
    print(json.dumps(out["metrics"], indent=2))
    if args.out:
        Path(args.out).write_text(json.dumps(out, indent=1))
        print("written:", args.out)
    return 0


def _cmd_gate(args: argparse.Namespace) -> int:
    from .audit.log import GoLiveGate, JsonlAuditLog
    from .config import get_settings
    from .risk.manager import RiskManager

    gate = GoLiveGate(get_settings(), RiskManager(), JsonlAuditLog(), ml_ready=False)
    res = gate.evaluate()
    for c in res.checks:
        print(("PASS " if c.passed else "FAIL ") + f"{c.code:22s} {c.detail}")
    print("\nGATE:", "PASS" if res.passed else "BLOCKED")
    return 0 if res.passed else 2


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="futures-ai", description="AI USD-M futures desk")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("hash-password").set_defaults(fn=_cmd_hash_password)
    sub.add_parser("totp-secret").set_defaults(fn=_cmd_totp_secret)

    s = sub.add_parser("serve")
    s.add_argument("--host", default="0.0.0.0")
    s.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8000)))
    s.add_argument("--mode", default=os.environ.get("FAI_MODE", "paper"), choices=["paper", "testnet", "live"])
    s.add_argument("--reload", action="store_true")
    s.set_defaults(fn=_cmd_serve)

    for name, fn in (("train", _cmd_train), ("backtest", _cmd_backtest)):
        b = sub.add_parser(name)
        b.add_argument("--symbol", default="BTCUSDT")
        b.add_argument("--interval", default="15m")
        b.add_argument("--bars", type=int, default=2000)
        b.add_argument("--seed", type=int, default=11)
        b.add_argument("--csv", default=None)
        b.add_argument("--horizon", type=int, default=3)
        b.add_argument("--out", default=None)
        b.add_argument("--model", default=None)
        b.add_argument("--train-model", action="store_true", default=True)
        b.set_defaults(fn=fn)

    sub.add_parser("gate").set_defaults(fn=_cmd_gate)

    args = p.parse_args(argv)
    return int(args.fn(args))


if __name__ == "__main__":
    raise SystemExit(main())
