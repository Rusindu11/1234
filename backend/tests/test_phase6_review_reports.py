"""Phase 6 tests: Rule-based Post-Trade Reviewer, Weekly Reports (never auto-applied), Signed CSV/Parquet Tax Export."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from trading_system.domain.enums import Regime, RejectionCode, SignalDirection, TradingMode
from trading_system.domain.models import AgentVote, ClosedTrade, RejectionLogEntry
from trading_system.review.post_trade import PostTradeReviewer
from trading_system.review.tax_export import compute_file_sha256, export_trades_signed
from trading_system.review.weekly_report import WeeklyReportGenerator


def _sample_trades(now: datetime) -> list[ClosedTrade]:
    return [
        ClosedTrade(
            trade_id="t1",
            symbol="BTCUSDT",
            side=SignalDirection.LONG,
            entry_price=60000.0,
            exit_price=61800.0,
            quantity=0.05,
            gross_pnl_usdt=90.0,
            fees_usdt=3.0,
            funding_usdt=0.5,
            net_pnl_usdt=86.5,
            r_multiple=1.9,
            mae_usdt=-12.0,
            mfe_usdt=105.0,
            slippage_bps=2.1,
            regime_at_entry=Regime.TRENDING,
            agent_votes=[
                AgentVote(agent_name="trend", direction=SignalDirection.LONG, confidence=0.8, calibrated_confidence=0.8, reason="Strong EMA trend"),
                AgentVote(agent_name="scalping", direction=SignalDirection.LONG, confidence=0.7, calibrated_confidence=0.7, reason="Bullish OBI"),
            ],
            opened_at=now - timedelta(days=2, hours=3),
            closed_at=now - timedelta(days=2),
            exit_reason="TAKE_PROFIT",
            mode=TradingMode.TESTNET,
        ),
        ClosedTrade(
            trade_id="t2",
            symbol="SOLUSDT",
            side=SignalDirection.SHORT,
            entry_price=150.0,
            exit_price=154.0,
            quantity=10.0,
            gross_pnl_usdt=-40.0,
            fees_usdt=1.5,
            funding_usdt=0.2,
            net_pnl_usdt=-41.7,
            r_multiple=-1.05,
            mae_usdt=-42.0,
            mfe_usdt=38.0,
            slippage_bps=12.5,
            regime_at_entry=Regime.VOLATILE,
            agent_votes=[
                AgentVote(agent_name="mean_reversion", direction=SignalDirection.SHORT, confidence=0.72, calibrated_confidence=0.72, reason="Funding stretched"),
            ],
            opened_at=now - timedelta(days=1, hours=2),
            closed_at=now - timedelta(days=1),
            exit_reason="STOP_LOSS",
            mode=TradingMode.TESTNET,
        ),
    ]


def test_post_trade_review_and_weekly_report() -> None:
    now = datetime.now(timezone.utc)
    trades = _sample_trades(now)
    reviewer = PostTradeReviewer()

    rev1 = reviewer.review(trades[0])
    assert rev1.net_pnl_usdt > 0
    assert rev1.capture_efficiency > 0.75
    assert any("Profitable exit" in s for s in rev1.what_went_right)
    assert len(rev1.agent_predictions) == 2

    rev2 = reviewer.review(trades[1])
    assert rev2.net_pnl_usdt < 0
    assert any("slippage" in s.lower() for s in rev2.what_went_wrong)
    assert any("MFE" in s for s in rev2.what_went_wrong)

    rejs = [
        RejectionLogEntry(timestamp=now - timedelta(hours=5), symbol="ETHUSDT", code=RejectionCode.INSUFFICIENT_EDGE, reason="Too costly"),
        RejectionLogEntry(timestamp=now - timedelta(hours=4), symbol="ETHUSDT", code=RejectionCode.MTF_CONFLICT, reason="Macro vs scalp"),
    ]
    gen = WeeklyReportGenerator()
    report = gen.generate(trades, rejs, starting_equity=10_000.0, period_days=7, now=now)
    assert report.trade_count == 2
    assert report.net_pnl_usdt == 44.8
    assert report.profit_factor > 2.0
    assert report.auto_applied is False
    assert report.rejection_summary["INSUFFICIENT_EDGE"] == 1
    assert len(report.biggest_losing_patterns) == 1
    assert len(report.parameter_review_suggestions) >= 1


def test_signed_csv_and_parquet_tax_exports(tmp_path: Path) -> None:
    now = datetime.now(timezone.utc)
    trades = _sample_trades(now)

    csv_meta = export_trades_signed(trades, tmp_path, fmt="csv")
    csv_path = Path(csv_meta["file_path"])
    assert csv_path.exists()
    assert compute_file_sha256(csv_path) == csv_meta["sha256"]
    assert csv_meta["sha256"] in Path(csv_meta["signature_path"]).read_text(encoding="utf-8")

    pq_meta = export_trades_signed(trades, tmp_path, fmt="parquet")
    pq_path = Path(pq_meta["file_path"])
    assert pq_path.exists()
    assert compute_file_sha256(pq_path) == pq_meta["sha256"]
    df_pq = pd.read_parquet(pq_path)
    assert len(df_pq) == 2
    assert set(df_pq["trade_id"]) == {"t1", "t2"}
