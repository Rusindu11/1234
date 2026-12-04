"""24/7 Standalone Trading Engine Worker (runs in Docker 'engine' service alongside 'api').

Handles:
- Boot sequence (clock sync, exchangeInfo refresh, ISOLATED margin, leverage cap, reconciler)
- Hourly exchangeInfo refresh & 60s reconciler loop
- 30s external dead-man's switch heartbeat loop
- SIGTERM/SIGINT graceful shutdown (stops new signals, finishes in-flight orders, does NOT auto-flatten)
"""

from __future__ import annotations

import asyncio
import signal

from trading_system.api.state import _default_exchange_info
from trading_system.binance.client import BinanceFuturesClient
from trading_system.binance.reconciler import ExchangeReconciler
from trading_system.config import ConfigManager, Settings
from trading_system.domain.enums import TradingMode
from trading_system.engine.pipeline import TradingEngine
from trading_system.logging_setup import configure_logging, get_logger

configure_logging()
logger = get_logger(__name__)


async def run_engine_worker() -> None:
    settings = Settings()
    cfg_mgr = ConfigManager(settings.to_runtime_config())
    cfg = cfg_mgr.current

    # Safety: engine boots in PAPER or TESTNET unless LIVE was explicitly unlocked via Go-Live Gate
    if settings.trading_mode == TradingMode.LIVE:
        logger.warning("live_boot_blocked", reason="LIVE requires Go-Live Gate unlock via API; booting in TESTNET safe mode")
        boot_mode = TradingMode.TESTNET
    else:
        boot_mode = settings.trading_mode

    exchange_info = _default_exchange_info()
    engine = TradingEngine(config_manager=cfg_mgr, exchange_info=exchange_info)
    engine.account.mode = boot_mode

    binance_client: BinanceFuturesClient | None = None
    reconciler: ExchangeReconciler | None = None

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
                    await binance_client.sync_clock()
                    if exchange_info.needs_refresh():
                        await binance_client.refresh_exchange_info(cfg.symbol_allowlist)
                    await reconciler.reconcile(engine.positions, set())
                except Exception as exc:
                    logger.error("reconciler_loop_error", error=str(exc))
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=60.0)
            except asyncio.TimeoutError:
                continue

    tasks = [
        asyncio.create_task(heartbeat_loop()),
        asyncio.create_task(reconciler_loop()),
    ]
    await stop_event.wait()
    logger.info("engine_worker_shutting_down")
    await engine.graceful_shutdown()
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    if binance_client:
        await binance_client.close()


if __name__ == "__main__":
    asyncio.run(run_engine_worker())
