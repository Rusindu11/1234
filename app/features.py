"""Feature engineering: wide market history -> supervised panel dataset."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .data_engine import ASSETS

FEATURES = [
    # cross-sectional / price features
    "ret1", "ret5", "ret20", "vol5", "vol20", "mom60", "dd250", "cs_rank",
    # macro / regime features
    "mkt_ret5", "mkt_vol20", "vix", "d_vix", "oas", "d_oas", "yld", "d_yld",
    # instrument identity
    "asset_idx",
]

_MARKET_COLS = ["SPX", "EAFE", "EM", "HYG", "REIT"]


def build_panel(df: pd.DataFrame) -> pd.DataFrame:
    """Return one row per (date, asset) with features + next-day labels."""
    # ---- market-wide series -------------------------------------------------
    mret = df[_MARKET_COLS].mean(axis=1)
    glob = pd.DataFrame({
        "date": df["date"],
        "mkt_ret5": mret.rolling(5).sum(),
        "mkt_vol20": mret.rolling(20).std(),
        "vix": df["vix"],
        "d_vix": df["vix"].diff(),
        "oas": df["oas"],
        "d_oas": df["oas"].diff(),
        "yld": df["yld"],
        "d_yld": df["yld"].diff(),
    })

    # ---- per-asset features -------------------------------------------------
    frames = []
    for idx, (sym, _name, _cls, _load, _idio) in enumerate(ASSETS):
        r = df[sym].astype(float)
        price = (1.0 + r).cumprod()
        frames.append(pd.DataFrame({
            "date": df["date"],
            "symbol": sym,
            "asset_idx": idx,
            "ret1": r,
            "ret5": r.rolling(5).sum(),
            "ret20": r.rolling(20).sum(),
            "vol5": r.rolling(5).std(),
            "vol20": r.rolling(20).std(),
            "mom60": r.rolling(60).sum(),
            "dd250": price / price.rolling(250).max() - 1.0,
        }))

    panel = pd.concat(frames, ignore_index=True)
    panel = panel.merge(glob, on="date", how="left")
    panel["cs_rank"] = panel.groupby("date")["ret20"].rank(pct=True)
    panel = panel.sort_values(["symbol", "date"]).reset_index(drop=True)

    # ---- labels: next trading day ------------------------------------------
    panel["next_ret"] = panel.groupby("symbol")["ret1"].shift(-1)
    panel["y_dir"] = (panel["next_ret"] > 0).astype("int8")
    panel["y_vol"] = np.log1p(panel["next_ret"].abs() * 100.0)

    panel = panel.dropna(subset=FEATURES + ["next_ret"]).reset_index(drop=True)
    return panel
