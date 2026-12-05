"""24/7 Standalone Trading Engine Worker (runs in Docker 'engine' service alongside 'api').

Handles:
- Boot sequence (DB restore, clock sync, exchangeInfo refresh, ISOLATED margin, leverage cap, reconciler)
- Live Binance WebSocket market stream (closed klines, aggTrade, depth20, markPrice) & user data stream (ALGO_UPDATE)
- Background News RSS/CryptoPanic auto-poll loop with critical-shock alerting
- 5s Manual Approval expiry sweep + periodic DB persistence flush (PostgreSQL / SQLite)
- Hourly exchangeInfo refresh & 60s reconciler loop
- 30s external dead-man's switch heartbeat loop
- SIGTERM/SIGINT graceful shutdown (stops new signals, finishes in-flight orders, flushes DB, does NOT auto-flatten)
"""

from __future__ import annotations

import asyncio
import signal
from datetime import datetime, timezone
from typing import Any

from trading_system.api.state import _default_exchange_info
from trading_system.binance.client import BinanceFuturesClient
from trading_system.binance.reconciler import ExchangeReconciler
from trading_system.binance.streams import BinanceStreamManager
from trading_system.config import ConfigManager, Settings
from trading_system.db.repository import PersistenceRepository
from trading_system.domain.enums import AlertSeverity, TradingMode
from trading_system.domain.models import AggTrade, Candle, MarketContext, OrderBookSnapshot
from trading_system.engine.autonomous import AutonomousTrader
from trading_system.engine.pipeline import TradingEngine
from trading_system.execution.binance_executor import BinanceExecutor
from trading_system.logging_setup import configure_logging, get_logger
from trading_system.observability.alerts import AlertDispatcher

configure_logging()
logger = get_logger(__name__)


def _get_or_create_context(engine: TradingEngine, symbol: str) -> MarketContext:
    sym = symbol.upper()
    ctx = engine.latest_contexts.get(sym)
    if ctx is None:
        ctx = MarketContext(symbol=sym, mark_price=0.0)
        engine.latest_contexts[sym] = ctx
    return ctx


async def handle_market_ws_event(engine: TradingEngine, data: dict[str, Any]) -> dict[str, Any] | None:
    """Route Binance USD-M Futures combined WebSocket market events into TradingEngine.

    Strictly processes CLOSED candles only (`k['x'] == True`) to guarantee zero look-ahead bias.
    """
    ev_type = str(data.get("e", ""))
    sym = str(data.get("s", "")).upper()
    if not sym:
        return None

    ctx = _get_or_create_context(engine, sym)

    if ev_type == "markPriceUpdate":
        try:
            ctx.mark_price = float(data.get("p", ctx.mark_price))
            if "i" in data and data["i"] is not None:
                ctx.index_price = float(data["i"])
            ctx.funding_rate = float(data.get("r", ctx.funding_rate))
            ctx.timestamp = datetime.now(timezone.utc)
        except (TypeError, ValueError):
            pass
        return {"handled": "markPriceUpdate", "symbol": sym}

    if ev_type == "aggTrade":
        try:
            trade = AggTrade(
                symbol=sym,
                price=float(data["p"]),
                quantity=float(data["q"]),
                is_buyer_maker=bool(data["m"]),
                timestamp_ms=int(data["T"]),
            )
            ctx.recent_trades.append(trade)
            if len(ctx.recent_trades) > 200:
                del ctx.recent_trades[:-200]
            ctx.timestamp = datetime.now(timezone.utc)
        except (KeyError, TypeError, ValueError):
            pass
        return {"handled": "aggTrade", "symbol": sym}

    if ev_type in ("depthUpdate", "depth"):
        try:
            raw_bids = data.get("b") or data.get("bids") or []
            raw_asks = data.get("a") or data.get("asks") or []
            bids = [(float(p), float(q)) for p, q in raw_bids if float(q) > 0][:20]
            asks = [(float(p), float(q)) for p, q in raw_asks if float(q) > 0][:20]
            if bids and asks:
                best_bid, best_ask = bids[0][0], asks[0][0]
                mid = (best_bid + best_ask) / 2.0
                spread_bps = ((best_ask - best_bid) / mid * 10_000.0) if mid > 0 else ctx.spread_bps
                ctx.order_book = OrderBookSnapshot(
                    symbol=sym,
                    bids=bids,
                    asks=asks,
                    timestamp_ms=int(data.get("E", int(datetime.now(timezone.utc).timestamp() * 1000))),
                )
                ctx.spread_bps = round(max(0.0, spread_bps), 4)
                ctx.timestamp = datetime.now(timezone.utc)
        except (TypeError, ValueError):
            pass
        return {"handled": "depthUpdate", "symbol": sym}

    if ev_type == "kline":
        k = data.get("k") or {}
        if not bool(k.get("x", False)):
            return {"handled": "kline_open_ignored", "symbol": sym}
        try:
            candle = Candle(
                symbol=sym,
                interval=str(k["i"]),
                open_time=int(k["t"]),
                close_time=int(k["T"]),
                open=float(k["o"]),
                high=float(k["h"]),
                low=float(k["l"]),
                close=float(k["c"]),
                volume=float(k["v"]),
                is_closed=True,
            )
        except (KeyError, TypeError, ValueError):
            return None
        return await engine.process_candle(candle, market_context=ctx)

    return None


async def handle_user_ws_event(engine: TradingEngine, data: dict[str, Any]) -> dict[str, Any] | None:
    """Handle Binance User Data Stream events including 2025-12-09 ALGO_UPDATE conditional orders."""
    ev_type = str(data.get("e", ""))
    if ev_type == "ALGO_UPDATE":
        o = data.get("o") or {}
        status = str(o.get("X", ""))
        sym = str(o.get("s", "")).upper()
        logger.info("user_ws_algo_update", symbol=sym, status=status, client_algo_id=o.get("caid"))
        if status in ("REJECTED", "EXPIRED"):
            await engine.alerts.send(
                AlertSeverity.WARN,
                f"Conditional Algo Order {status}: {sym}",
                f"Algo order {o.get('caid')} status={status}",
            )
        return {"handled": "ALGO_UPDATE", "symbol": sym, "status": status}

    if ev_type == "ORDER_TRADE_UPDATE":
        o = data.get("o") or {}
        sym = str(o.get("s", "")).upper()
        status = str(o.get("X", ""))
        logger.info("user_ws_order_update", symbol=sym, status=status, client_order_id=o.get("c"))
        sync_res = None
        if isinstance(engine.executor, BinanceExecutor):
            sync_res = await engine.executor.on_order_trade_update(o)
        return {"handled": "ORDER_TRADE_UPDATE", "symbol": sym, "status": status, "sync": sync_res}

    if ev_type == "ACCOUNT_UPDATE":
        logger.info("user_ws_account_update")
        return {"handled": "ACCOUNT_UPDATE"}

    return None


async def poll_derivatives_metrics(
    engine: TradingEngine,
    binance_client: BinanceFuturesClient,
    symbols: list[str],
) -> dict[str, dict[str, float]]:
    """Fetch live Open Interest, Long/Short Ratio, and Premium Index (Mark/Index Basis & Funding) per symbol."""
    updated: dict[str, dict[str, float]] = {}
    for sym in symbols:
        s = sym.upper()
        ctx = _get_or_create_context(engine, s)
        try:
            oi_resp = await binance_client.get_open_interest(s)
            new_oi = float(oi_resp.get("openInterest", 0.0) or 0.0)
            if new_oi > 0:
                ctx.open_interest_prev = ctx.open_interest if ctx.open_interest > 0 else new_oi
                ctx.open_interest = new_oi
        except Exception as exc:
            logger.warning("oi_poll_failed", symbol=s, error=str(exc))

        try:
            prem = await binance_client.get_premium_index(s)
            mp = float(prem.get("markPrice", 0.0) or 0.0)
            ip = float(prem.get("indexPrice", 0.0) or 0.0)
            fr = float(prem.get("lastFundingRate", ctx.funding_rate) or ctx.funding_rate)
            if mp > 0:
                ctx.mark_price = mp
            if ip > 0:
                ctx.index_price = ip
            ctx.funding_rate = fr
        except Exception as exc:
            logger.warning("premium_index_poll_failed", symbol=s, error=str(exc))

        try:
            ls_list = await binance_client.get_long_short_ratio(s)
            if ls_list and isinstance(ls_list, list):
                ctx.long_short_ratio = float(ls_list[0].get("longShortRatio", ctx.long_short_ratio) or ctx.long_short_ratio)
        except Exception as exc:
            logger.warning("ls_ratio_poll_failed", symbol=s, error=str(exc))

        ctx.timestamp = datetime.now(timezone.utc)
        basis_bps = ((ctx.mark_price - ctx.index_price) / ctx.index_price * 10_000.0) if ctx.index_price > 0 else 0.0
        updated[s] = {
            "open_interest": ctx.open_interest,
            "funding_rate": ctx.funding_rate,
            "basis_bps": round(basis_bps, 4),
            "long_short_ratio": ctx.long_short_ratio,
        }
    return updated


async def run_engine_worker() -> None:
    settings = Settings()
    cfg_mgr = ConfigManager(settings.to_runtime_config())

    # Safety: engine boots in PAPER or TESTNET unless LIVE was explicitly unlocked via Go-Live Gate
    if settings.trading_mode == TradingMode.LIVE:
        logger.warning("live_boot_blocked", reason="LIVE requires Go-Live Gate unlock via API; booting in TESTNET safe mode")
        boot_mode = TradingMode.TESTNET
    else:
        boot_mode = settings.trading_mode

    exchange_info = _default_exchange_info()
    engine = TradingEngine(
        config_manager=cfg_mgr,
        exchange_info=exchange_info,
        alert_dispatcher=AlertDispatcher.from_settings(settings),
    )
    engine.account.mode = boot_mode

    # Configure News & Macro Feed Aggregator from Settings
    rss_list = [u.strip() for u in settings.news_rss_feeds.split(",") if u.strip()]
    news_agg = engine.meta_controller.news_agent.aggregator
    news_agg.rss_feeds = rss_list
    news_agg.cryptopanic_token = settings.cryptopanic_api_token

    # Initialize restart-safe DB persistence (PostgreSQL in Docker, SQLite in dev)
    repo = PersistenceRepository(settings.database_url)
    await repo.init()
    restored = await repo.restore_runtime_state(
        config_manager=cfg_mgr,
        audit_log=engine.audit_log,
        closed_trades=engine.closed_trades,
    )
    logger.info("engine_worker_db_restored", **restored)

    cfg = cfg_mgr.current
    binance_client: BinanceFuturesClient | None = None
    reconciler: ExchangeReconciler | None = None
    stream_mgr: BinanceStreamManager | None = None

    if boot_mode == TradingMode.TESTNET and settings.binance_testnet_api_key and settings.binance_testnet_api_secret:
        binance_client = BinanceFuturesClient(
            base_url=settings.binance_testnet_base_url,
            api_key=settings.binance_testnet_api_key,
            api_secret=settings.binance_testnet_api_secret,
            mode=TradingMode.TESTNET,
            exchange_info=exchange_info,
        )
        await binance_client.bootstrap_symbols(cfg.symbol_allowlist, cfg.leverage_cap, cfg.position_mode)
        reconciler = ExchangeReconciler(
            client=binance_client,
            allowlist=cfg.symbol_allowlist,
            position_mode=cfg.position_mode,
        )
        await reconciler.reconcile(engine.positions, set())

        async def _on_reconnect() -> None:
            if reconciler:
                await reconciler.reconcile(engine.positions, set())
            await engine.set_ws_disconnected(False)

        async def _on_disconnect(reason: str) -> None:
            await engine.set_ws_disconnected(True, reason)

        stream_mgr = BinanceStreamManager(
            ws_base_url=settings.binance_testnet_ws_url,
            client=binance_client,
            symbols=cfg.symbol_allowlist,
            on_market_event=lambda ev: handle_market_ws_event(engine, ev),
            on_user_event=lambda ev: handle_user_ws_event(engine, ev),
            on_reconnected=_on_reconnect,
            on_disconnected=_on_disconnect,
        )
        await stream_mgr.start()

    # Start 100% Autonomous AI Trading (auto history bootstrap + auto ML training + AUTO execution)
    autonomous = AutonomousTrader(engine)
    auto_status = await autonomous.start(
        binance_client=binance_client,
        run_paper_loop=(boot_mode == TradingMode.PAPER),
    )
    logger.info("engine_worker_autonomous_ready", **auto_status)

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop_event.set)

    logger.info("engine_worker_started", mode=boot_mode.value, symbols=cfg.symbol_allowlist)

    async def heartbeat_loop() -> None:
        while not stop_event.is_set():
            if settings.deadman_enabled and settings.deadman_heartbeat_url:
                await engine.send_deadman_heartbeat(settings.deadman_heartbeat_url, settings.deadman_auth_token)
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=settings.deadman_heartbeat_interval_sec)
            except asyncio.TimeoutError:
                continue

    async def reconciler_loop() -> None:
        while not stop_event.is_set():
            if binance_client and reconciler:
                try:
                    drift_ms = await binance_client.sync_clock()
                    await engine.record_clock_drift(drift_ms)
                    if exchange_info.needs_refresh():
                        await binance_client.refresh_exchange_info(cfg_mgr.current.symbol_allowlist)
                    await poll_derivatives_metrics(engine, binance_client, cfg_mgr.current.symbol_allowlist)
                    await reconciler.reconcile(engine.positions, set())
                except Exception as exc:
                    logger.error("reconciler_loop_error", error=str(exc))
                    await engine.alerts.send(
                        AlertSeverity.WARN,
                        "Reconciler / Clock Sync Error",
                        str(exc),
                        dedupe_key="reconciler_loop_error",
                    )
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=60.0)
            except asyncio.TimeoutError:
                continue

    async def news_poll_loop() -> None:
        while not stop_event.is_set():
            if settings.news_poll_enabled:
                try:
                    res = await news_agg.poll_external_feeds()
                    logger.info("news_poll_completed", fetched=res["fetched"], stored=res["total_stored"])
                    for sym in cfg_mgr.current.symbol_allowlist:
                        snap = news_agg.snapshot_for_symbol(sym)
                        if snap.critical_risk_sources >= 2:
                            await engine.alerts.send(
                                AlertSeverity.CRITICAL,
                                f"Critical News Shock ({sym})",
                                " | ".join(snap.critical_headlines[:2]),
                                dedupe_key=f"news_crit_{sym}",
                            )
                except Exception as exc:
                    logger.error("news_poll_loop_error", error=str(exc))
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=max(30, settings.news_poll_interval_seconds))
            except asyncio.TimeoutError:
                continue

    async def approval_and_persist_loop() -> None:
        tick = 0
        while not stop_event.is_set():
            expired = engine.approval_queue.sweep_expired()
            if expired:
                logger.info("approvals_expired", count=len(expired))
            tick += 1
            if tick % 12 == 0:  # Every ~60 seconds flush state to DB
                try:
                    await repo.flush_runtime_state(
                        config_manager=cfg_mgr,
                        audit_log=engine.audit_log,
                        closed_trades=engine.closed_trades,
                    )
                except Exception as exc:
                    logger.error("db_periodic_flush_failed", error=str(exc))
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=5.0)
            except asyncio.TimeoutError:
                continue

    tasks = [
        asyncio.create_task(heartbeat_loop(), name="deadman-heartbeat"),
        asyncio.create_task(reconciler_loop(), name="exchange-reconciler"),
        asyncio.create_task(news_poll_loop(), name="news-feed-poll"),
        asyncio.create_task(approval_and_persist_loop(), name="approval-sweep-persist"),
    ]
    await stop_event.wait()
    logger.info("engine_worker_shutting_down")
    await autonomous.stop()
    await engine.graceful_shutdown()
    if stream_mgr:
        await stream_mgr.stop()
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    await repo.flush_runtime_state(
        config_manager=cfg_mgr,
        audit_log=engine.audit_log,
        closed_trades=engine.closed_trades,
    )
    await repo.close()
    if binance_client:
        await binance_client.close()


if __name__ == "__main__":
    asyncio.run(run_engine_worker())
