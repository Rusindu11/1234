"""Signed CSV and Parquet trade export with SHA-256 manifest for tax and compliance records."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pandas as pd

from trading_system.domain.models import ClosedTrade


def _trades_to_df(trades: list[ClosedTrade]) -> pd.DataFrame:
    rows = [
        {
            "trade_id": t.trade_id,
            "symbol": t.symbol,
            "side": t.side.value,
            "mode": t.mode.value,
            "opened_at": t.opened_at.isoformat(),
            "closed_at": t.closed_at.isoformat(),
            "entry_price": t.entry_price,
            "exit_price": t.exit_price,
            "quantity": t.quantity,
            "gross_pnl_usdt": t.gross_pnl_usdt,
            "fees_usdt": t.fees_usdt,
            "funding_usdt": t.funding_usdt,
            "net_pnl_usdt": t.net_pnl_usdt,
            "r_multiple": t.r_multiple,
            "mae_usdt": t.mae_usdt,
            "mfe_usdt": t.mfe_usdt,
            "slippage_bps": t.slippage_bps,
            "regime_at_entry": t.regime_at_entry.value,
            "exit_reason": t.exit_reason,
        }
        for t in trades
    ]
    return pd.DataFrame(rows)


def compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def export_trades_signed(
    trades: list[ClosedTrade],
    output_dir: Path,
    *,
    fmt: str = "csv",
    filename_stem: str = "trades_tax_export",
) -> dict[str, Any]:
    """Export trades to CSV or Parquet and write companion .sha256 checksum file."""
    output_dir.mkdir(parents=True, exist_ok=True)
    df = _trades_to_df(trades)
    fmt_clean = fmt.lower()

    if fmt_clean == "csv":
        out_path = output_dir / f"{filename_stem}.csv"
        df.to_csv(out_path, index=False)
    elif fmt_clean == "parquet":
        out_path = output_dir / f"{filename_stem}.parquet"
        df.to_parquet(out_path, index=False)
    else:
        raise ValueError(f"Unsupported export format: {fmt}. Use 'csv' or 'parquet'.")

    digest = compute_file_sha256(out_path)
    sig_path = output_dir / f"{out_path.name}.sha256"
    sig_path.write_text(f"{digest}  {out_path.name}\n", encoding="utf-8")

    return {
        "file_path": str(out_path),
        "signature_path": str(sig_path),
        "sha256": digest,
        "format": fmt_clean,
        "record_count": len(trades),
    }
