"""Rule-based and numeric Post-Trade Reviewer (no external LLM required)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field

from trading_system.domain.enums import Regime, SignalDirection
from trading_system.domain.models import ClosedTrade


class TradeReview(BaseModel):
    trade_id: str
    symbol: str
    side: SignalDirection
    regime_at_entry: Regime
    net_pnl_usdt: float
    r_multiple: float
    mae_usdt: float
    mfe_usdt: float
    slippage_bps: float
    fees_usdt: float
    funding_usdt: float
    cost_drag_usdt: float
    capture_efficiency: float  # net_pnl / mfe if mfe > 0
    agent_predictions: list[dict[str, Any]]
    what_went_right: list[str]
    what_went_wrong: list[str]
    summary: str
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class PostTradeReviewer:
    """Generates structured deterministic post-trade reviews after every closed trade."""

    def review(self, trade: ClosedTrade) -> TradeReview:
        cost_drag = trade.fees_usdt + max(0.0, trade.funding_usdt)
        capture_eff = (trade.net_pnl_usdt / trade.mfe_usdt) if trade.mfe_usdt > 1e-6 else 0.0

        went_right: list[str] = []
        went_wrong: list[str] = []

        if trade.net_pnl_usdt > 0:
            went_right.append(
                f"Profitable exit ({trade.exit_reason}) realizing +{trade.net_pnl_usdt:.2f} USDT ({trade.r_multiple:+.2f}R)."
            )
        else:
            went_wrong.append(
                f"Loss realized ({trade.exit_reason}) of {trade.net_pnl_usdt:.2f} USDT ({trade.r_multiple:+.2f}R)."
            )

        if trade.slippage_bps <= 5.0:
            went_right.append(f"Execution slippage stayed tight at {trade.slippage_bps:.1f} bps.")
        else:
            went_wrong.append(f"Elevated execution slippage of {trade.slippage_bps:.1f} bps eroded edge.")

        if trade.mfe_usdt > 0 and trade.net_pnl_usdt < 0 and trade.mfe_usdt > abs(trade.net_pnl_usdt) * 0.8:
            went_wrong.append(
                f"Trade reached MFE +{trade.mfe_usdt:.2f} USDT before reversing to a loss; review trailing stop/partial TP."
            )
        elif trade.mfe_usdt > 0 and capture_eff >= 0.65:
            went_right.append(f"Captured {capture_eff:.0%} of peak favorable excursion (MFE={trade.mfe_usdt:.2f} USDT).")

        if abs(trade.gross_pnl_usdt) > 0 and cost_drag > abs(trade.gross_pnl_usdt) * 0.35:
            went_wrong.append(
                f"Fees ({trade.fees_usdt:.2f}) + funding ({trade.funding_usdt:.2f}) consumed a large share of gross PnL."
            )

        if trade.regime_at_entry == Regime.VOLATILE and trade.net_pnl_usdt < 0:
            went_wrong.append("Entry occurred in VOLATILE regime; consider stricter consensus threshold.")
        elif trade.regime_at_entry == Regime.TRENDING and trade.net_pnl_usdt > 0:
            went_right.append("Direction aligned well with TRENDING regime.")

        # Evaluate per-agent prediction alignment
        preds: list[dict[str, Any]] = []
        won = trade.net_pnl_usdt > 0
        for v in trade.agent_votes:
            if v.agent_name in ("regime", "anomaly"):
                continue
            aligned = v.direction == trade.side
            accurate = (aligned and won) or ((not aligned) and (not won))
            preds.append(
                {
                    "agent": v.agent_name,
                    "voted": v.direction.value,
                    "calibrated_confidence": v.calibrated_confidence,
                    "aligned_with_trade": aligned,
                    "accurate": accurate,
                    "reason": v.reason,
                }
            )
            if aligned and won:
                went_right.append(f"Agent '{v.agent_name}' accurately called {v.direction.value} ({v.calibrated_confidence:.0%}).")
            elif aligned and not won:
                went_wrong.append(f"Agent '{v.agent_name}' signal failed ({v.reason}).")

        if not went_right:
            went_right.append("Risk limits contained loss within predefined stop-loss envelope.")
        if not went_wrong:
            went_wrong.append("No major execution or rule violations detected.")

        summary = (
            f"{trade.symbol} {trade.side.value} closed via {trade.exit_reason} "
            f"for {trade.net_pnl_usdt:+.2f} USDT ({trade.r_multiple:+.2f}R) in {trade.regime_at_entry.value} regime. "
            f"MAE={trade.mae_usdt:.2f}, MFE={trade.mfe_usdt:.2f}, Slippage={trade.slippage_bps:.1f}bps, "
            f"Fees={trade.fees_usdt:.2f}, Funding={trade.funding_usdt:.2f}."
        )

        return TradeReview(
            trade_id=trade.trade_id,
            symbol=trade.symbol,
            side=trade.side,
            regime_at_entry=trade.regime_at_entry,
            net_pnl_usdt=round(trade.net_pnl_usdt, 4),
            r_multiple=round(trade.r_multiple, 4),
            mae_usdt=round(trade.mae_usdt, 4),
            mfe_usdt=round(trade.mfe_usdt, 4),
            slippage_bps=round(trade.slippage_bps, 2),
            fees_usdt=round(trade.fees_usdt, 4),
            funding_usdt=round(trade.funding_usdt, 4),
            cost_drag_usdt=round(cost_drag, 4),
            capture_efficiency=round(capture_eff, 4),
            agent_predictions=preds,
            what_went_right=went_right,
            what_went_wrong=went_wrong,
            summary=summary,
        )
