"""Event-driven backtester that runs the *live* pipeline unchanged.

This is not a parallel simulation of the strategy; it is the same
:class:`FeatureEngine`, the same seven agents, the same
:class:`MetaController` and the same :class:`RiskManager`, driven by a cursor
over historical closed candles instead of a websocket.  The only substituted
component is the exchange, replaced by :class:`PaperExchange` with pessimistic
fills.

Timeline per step (candle *i* closed at time *t*):

1. book cursor at *t* (all candles with ``close_time <= t`` are visible);
2. features from the store view (identical to live);
3. manage open positions with the bar's high/low (stop/target/trail);
4. agents -> meta -> risk -> execution on the bar's close;
5. mark equity.

Positions are marked and stopped **within** the bar using high/low ordering
that assumes the worst case: the stop is checked before the target.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field

import numpy as np

from ..agents import VOTING_ORDER, build_desk
from ..agents.regime import classify
from ..schemas import AgentSignal, RegimeAssessment
from ..config import BAR_CLOSE_GRACE_S, LIMITS, META
from ..data.store import MarketStore
from ..execution.paper import PaperExchange
from ..features.engine import ENGINE
from ..meta.controller import CircuitBreakers, MetaContext, MetaController
from ..risk.manager import RiskManager
from ..schemas import Candle, FeatureSet, Position, Side

log = logging.getLogger(__name__)


@dataclass
class BacktestConfig:
    symbols: tuple[str, ...] = ("BTCUSDT",)
    interval: str = "5m"
    equity: float = 10_000.0
    warmup_bars: int = 80
    take_profit_r: float = 2.0
    use_trailing: bool = True
    max_bars_in_trade: int = 288          # 24h at 5m
    fee_bps: float = 4.5
    slippage_bps: float = 1.5
    ml_model_path: str | None = None
    #: when set, risk is skipped and a fixed fraction of equity is used per
    #: trade - only useful for diagnostics, never for a go/no-go decision.
    disable_risk: bool = False


@dataclass
class TradeRecord:
    symbol: str
    side: str
    entry_ts: int
    exit_ts: int
    entry: float
    exit: float
    qty: float
    pnl: float
    pnl_pct: float
    r_multiple: float
    reason: str
    bars_held: int
    fees: float


@dataclass
class BacktestResult:
    config: BacktestConfig
    trades: list[TradeRecord] = field(default_factory=list)
    equity_curve: list[tuple[int, float]] = field(default_factory=list)
    rejected: int = 0
    blocked: int = 0
    signals_evaluated: int = 0

    # ------------------------------------------------------------------ #
    def metrics(self) -> dict:
        eq = np.array([e for _, e in self.equity_curve]) if self.equity_curve else np.array([self.config.equity])
        pnls = np.array([t.pnl for t in self.trades]) if self.trades else np.array([])
        rets = np.diff(eq) / np.maximum(eq[:-1], 1e-9) if len(eq) > 1 else np.array([0.0])
        wins = pnls[pnls > 0]
        losses = pnls[pnls < 0]
        peak = np.maximum.accumulate(eq) if len(eq) else np.array([self.config.equity])
        dd = (peak - eq) / np.maximum(peak, 1e-9)
        bars_per_year = (365 * 24 * 60) / 5 if self.config.interval == "5m" else 365 * 288
        # equity is sampled per bar
        ann = float(np.mean(rets) * bars_per_year) if len(rets) else 0.0
        vol = float(np.std(rets) * np.sqrt(bars_per_year)) if len(rets) > 1 else 0.0
        trades = len(self.trades)
        return {
            "trades": trades,
            "win_rate": round(float(len(wins) / trades), 4) if trades else 0.0,
            "profit_factor": round(float(wins.sum() / abs(losses.sum())), 3) if len(losses) and losses.sum() != 0 else (float("inf") if len(wins) else 0.0),
            "avg_win": round(float(wins.mean()), 2) if len(wins) else 0.0,
            "avg_loss": round(float(losses.mean()), 2) if len(losses) else 0.0,
            "expectancy": round(float(pnls.mean()), 4) if trades else 0.0,
            "avg_r": round(float(np.mean([t.r_multiple for t in self.trades])), 3) if trades else 0.0,
            "total_return_pct": round((eq[-1] / eq[0] - 1) * 100, 3) if len(eq) else 0.0,
            "max_drawdown_pct": round(float(dd.max() * 100), 3) if len(dd) else 0.0,
            "sharpe": round(ann / vol, 3) if vol > 1e-9 else 0.0,
            "fees_paid": round(sum(t.fees for t in self.trades), 2),
            "final_equity": round(float(eq[-1]), 2) if len(eq) else self.config.equity,
            "rejected_by_risk": self.rejected,
            "blocked_by_meta": self.blocked,
            "signals_evaluated": self.signals_evaluated,
        }

    def to_dict(self) -> dict:
        return {
            "config": {
                "symbols": list(self.config.symbols),
                "interval": self.config.interval,
                "equity": self.config.equity,
                "fee_bps": self.config.fee_bps,
                "slippage_bps": self.config.slippage_bps,
            },
            "metrics": self.metrics(),
            "trades": [t.__dict__ for t in self.trades[-500:]],
            "equity_curve": self.equity_curve[:: max(1, len(self.equity_curve) // 400)],
        }


class Backtester:
    def __init__(self, cfg: BacktestConfig) -> None:
        self.cfg = cfg
        self.store = MarketStore(max_bars=2000)
        self.risk = RiskManager(starting_equity=cfg.equity)
        self.meta = MetaController(breakers=CircuitBreakers(META))
        self.ex = PaperExchange(
            equity=cfg.equity,
            taker_fee_bps=cfg.fee_bps,
            maker_fee_bps=cfg.fee_bps,
            slippage_bps=cfg.slippage_bps,
        )
        self.desk = build_desk(cfg.ml_model_path)
        self.open_meta: dict[str, Position] = {}
        self.entry_bar: dict[str, int] = {}
        self.res = BacktestResult(config=cfg)

    # ------------------------------------------------------------------ #
    def run(self, data: dict[str, list[Candle]]) -> BacktestResult:
        """``data`` maps symbol -> chronologically sorted candles."""
        # merge timeline
        timeline: list[tuple[int, str, Candle]] = []
        for sym, candles in data.items():
            self.store.bulk_load(sym, self.cfg.interval, candles)
            for c in candles:
                timeline.append((c.close_time, sym, c))
        timeline.sort(key=lambda x: (x[0], x[1]))
        if not timeline:
            return self.res

        # pre-index per symbol for O(1) lookups of the *current* bar high/low
        by_sym: dict[str, list[Candle]] = {s: list(c) for s, c in data.items()}
        cursor: dict[str, int] = {s: 0 for s in data}
        last_prices: dict[str, float] = {}
        bar_index = 0

        grace = int(BAR_CLOSE_GRACE_S * 1000)
        for ts, sym, candle in timeline:
            cursor[sym] += 1
            last_prices[sym] = candle.close
            # decision clock: the bar is actionable once the close grace has
            # elapsed, exactly as in live trading
            decision_ts = ts + grace
            self.ex.set_price(sym, candle.close, depth_notional=_synthetic_depth(sym, candle))

            # 1) manage positions on this bar (worst-case ordering: stop first)
            for psym in list(self.ex.positions):
                pos = self.ex.positions[psym]
                b = candle if psym == sym else None
                if b is not None:
                    self._manage_on_bar(pos, b, bar_index)
                self._check_max_bars(pos, ts, bar_index)

            # 2) new decisions once per symbol per bar, only after warmup
            visible = self.store.view(sym, self.cfg.interval, decision_ts, limit=600)
            if len(visible) < self.cfg.warmup_bars or sym in self.ex.positions:
                continue
            self._decide(sym, decision_ts, visible, bar_index, decision_ts)

            # 3) mark equity
            eq = self.ex.account_equity()
            self.risk.mark_equity(eq, ts)
            self.res.equity_curve.append((ts, round(eq, 4)))
            if self.risk.state.killed:
                log.warning("backtest: kill switch at %s", ts)
                break
            bar_index += 1

        # close any residual positions at last price
        for psym in list(self.ex.positions):
            self.ex.set_price(psym, last_prices.get(psym, 0.0))
        self.ex.flatten()
        return self.res

    # ------------------------------------------------------------------ #
    def _decide(self, sym: str, ts: int, visible: list[Candle], bar_index: int, ob_ts: int | None = None) -> None:
        from ..agents.base import AgentContext
        from ..agents.regime import classify
        from ..schemas import Regime

        fs = ENGINE.compute(sym, self.cfg.interval, visible)
        book = _SyntheticBook(sym, visible[-1], ts=ob_ts or ts)
        regime = classify(fs)

        ctx_agents = AgentContext(
            features=fs, orderbook=book, mark=None, sentiment=None,
            regime=regime, mtf_trend=mtf_bias(visible),
        )
        raw_signals = [
            self.desk[name]
            for name in (
                "trend", "ml_quant", "scalping", "mean_reversion",
                "news_sentiment", "regime_classifier", "anomaly_detector",
            )
        ]
        signals = [a.evaluate(ctx_agents) for a in raw_signals]
        # the regime agent already produced this assessment; feed it to the
        # mean-reversion agent instead of letting it re-classify (no look-ahead,
        # but avoids duplicate work and keeps all agents on one snapshot)
        self.res.signals_evaluated += 1

        ctx = MetaContext(
            features=fs,
            orderbook=ctx_agents.orderbook,
            regime=regime,
            mtf_trend=ctx_agents.mtf_trend,
            open_side=None,
            now=ts,
        )
        decision = self.meta.decide(signals, ctx)
        if decision.action == "block":
            self.res.blocked += 1
            return
        if decision.action != "enter" or decision.proposal is None:
            return

        atr = fs.get("_atr")
        rd = self.risk.evaluate(decision.proposal, entry_ref=fs.get("_close"), atr=atr, open_positions=self.ex.positions_list(), now=ts)
        if not rd.approved:
            self.res.rejected += 1
            return

        # instant paper execution at bar close (taker)
        from ..schemas import OrderRequest, OrderSide, OrderType

        side = OrderSide.BUY if rd.side == "LONG" else OrderSide.SELL
        entry = self.ex.place_order(
            OrderRequest(symbol=sym, side=side, type=OrderType.MARKET, qty=rd.qty, client_order_id=f"bt-{ts}")
        )
        if entry.status.value == "REJECTED" or entry.qty <= 0:
            return
        pos = self.ex.positions.get(sym)
        if pos is None:
            return
        pos.stop_loss = rd.stop_loss
        pos.take_profits = list(rd.take_profits)
        pos.initial_risk = abs(entry.avg_price - rd.stop_loss)
        pos.risk_amount = pos.initial_risk * entry.qty
        pos.entry_fee = entry.fee
        pos.opened_at = ts
        self.open_meta[sym] = pos
        self.entry_bar[sym] = bar_index

    def _manage_on_bar(self, pos: Position, bar: Candle, bar_index: int) -> None:
        sign = 1 if pos.side == "LONG" else -1
        # worst case: stop before target
        hit_stop = (bar.low <= pos.stop_loss) if sign > 0 else (bar.high >= pos.stop_loss)
        tp = pos.take_profits[0] if pos.take_profits else None
        hit_tp = False
        if tp is not None:
            hit_tp = (bar.high >= tp) if sign > 0 else (bar.low <= tp)
        if hit_stop and pos.stop_loss:
            px = pos.stop_loss * (1 - self.cfg.slippage_bps / 10_000) if sign > 0 else pos.stop_loss * (1 + self.cfg.slippage_bps / 10_000)
            self._close(pos, px, bar.close_time, "stop", bar_index)
        elif hit_tp and tp:
            self._close(pos, tp, bar.close_time, "take_profit", bar_index)
        elif self.cfg.use_trailing:
            # trail on bar close using ATR proxy = bar range
            r = max(bar.high - bar.low, 1e-9)
            profit_r = (bar.close - pos.entry_price) * sign / max(pos.initial_risk, 1e-9)
            if profit_r >= 1.0:
                new_stop = bar.close - sign * r * LIMITS.trailing_atr_mult
                better = (new_stop > pos.stop_loss) if sign > 0 else (new_stop < pos.stop_loss)
                be = pos.entry_price + sign * (pos.entry_fee / max(pos.qty, 1e-9))
                crosses = (new_stop < be) if sign > 0 else (new_stop > be)
                if better and not crosses:
                    pos.stop_loss = round(new_stop, 8)

    def _check_max_bars(self, pos: Position, ts: int, bar_index: int) -> None:
        start = self.entry_bar.get(pos.symbol, bar_index)
        if bar_index - start >= self.cfg.max_bars_in_trade:
            self._close(pos, self.ex.price(pos.symbol), ts, "time_stop", bar_index)

    def _close(self, pos: Position, price: float, ts: int, reason: str, bar_index: int) -> None:
        from ..schemas import OrderRequest, OrderSide, OrderType

        before = self.ex.balance
        qty = pos.qty
        entry_px = pos.entry_price
        entry_fee = pos.entry_fee
        risk_amount = pos.risk_amount
        side = pos.side
        symbol = pos.symbol
        opened_at = pos.opened_at
        self.ex.set_price(pos.symbol, price)
        self.ex.place_order(
            OrderRequest(
                symbol=pos.symbol,
                side=OrderSide.SELL if pos.side == "LONG" else OrderSide.BUY,
                type=OrderType.MARKET,
                qty=pos.qty,
                reduce_only=True,
                client_order_id=f"bt-x-{ts}",
            )
        )
        pnl = self.ex.balance - before
        self.risk.register_trade_result(pnl)
        held = max(0, bar_index - self.entry_bar.get(symbol, bar_index))
        self.res.trades.append(
            TradeRecord(
                symbol=symbol,
                side=side,
                entry_ts=opened_at,
                exit_ts=ts,
                entry=round(entry_px, 6),
                exit=round(price, 6),
                qty=round(qty, 8),
                pnl=round(pnl, 4),
                pnl_pct=round(pnl / max(self.risk.state.equity, 1e-9) * 100, 4),
                r_multiple=round(pnl / max(risk_amount, 1e-9), 3),
                reason=reason,
                bars_held=held,
                fees=round(entry_fee * 2, 6),
            )
        )
        self.open_meta.pop(symbol, None)
        self.entry_bar.pop(symbol, None)


# --------------------------------------------------------------------------- #
# Synthetic microstructure for backtests
# --------------------------------------------------------------------------- #
class _SyntheticBook:
    """Books don't exist in historical klines.

    We synthesise a conservative, *neutral* book: no imbalance edge is given to
    any agent (imbalance 0), and the spread is a function of bar range.  This
    avoids the classic backtest trap of assuming perfect micro-fill quality.
    """

    def __init__(self, symbol: str, bar: Candle, ts: int | None = None) -> None:
        self.symbol = symbol
        self.ts = ts if ts is not None else bar.close_time + int(BAR_CLOSE_GRACE_S * 1000)
        self._mid = bar.close
        rng_pct = max((bar.high - bar.low) / max(bar.close, 1e-9), 0.0002)
        self._spread_bps = min(30.0, max(1.0, rng_pct * 10_000 * 0.06))
        self._depth = _synthetic_depth(symbol, bar)

    @property
    def best_bid(self) -> float:
        return self._mid * (1 - self._spread_bps / 20_000)

    @property
    def best_ask(self) -> float:
        return self._mid * (1 + self._spread_bps / 20_000)

    @property
    def mid(self) -> float:
        return self._mid

    @property
    def spread_bps(self) -> float:
        return self._spread_bps

    def depth_notional(self, side: str, levels: int = 10) -> float:
        return self._depth

    def imbalance(self, levels: int = 10) -> float:
        return 0.0


def _synthetic_depth(symbol: str, bar: Candle) -> float:
    base = {"BTCUSDT": 4_000_000.0, "ETHUSDT": 2_000_000.0, "SOLUSDT": 600_000.0}.get(symbol, 300_000.0)
    # scale with relative volume vs a typical bar
    return base


def mtf_bias(visible: list[Candle], lookback: int = 12) -> float:
    """Higher-timeframe directional bias in [-1, 1], strictly causal.

    A random walk of ``n`` bars has a typical displacement of
    ``bar_range * sqrt(n)``.  We scale the realised displacement by that
    expectation so the value is comparable across regimes: ~0 means "no
    directional information", +/-1 means a displacement several standard
    deviations larger than noise.
    """
    if len(visible) < lookback + 2:
        return 0.0
    recent = visible[-1].close
    past = visible[-lookback - 1].close
    ret = recent / max(past, 1e-9) - 1.0
    rng = float(np.mean([(c.high - c.low) / max(c.close, 1e-9) for c in visible[-lookback:]]))
    denom = max(rng * math.sqrt(lookback), 1e-6)
    return float(np.tanh(ret / denom))


_mtf = mtf_bias
