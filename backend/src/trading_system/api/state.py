"""Application runtime state wiring Engine, Isolated PAPER/TESTNET/LIVE Executors, Security, Auth/2FA, and APK Updater."""

from __future__ import annotations

import hashlib
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

import httpx

from trading_system.api.ws import WebSocketHub
from trading_system.binance.client import BinanceFuturesClient
from trading_system.binance.filters import ExchangeInfoCache
from trading_system.config import ConfigManager, Settings
from trading_system.db.repository import PersistenceRepository
from trading_system.domain.enums import TradingMode
from trading_system.domain.models import AccountState, Position
from trading_system.engine.autonomous import AutonomousTrader
from trading_system.engine.pipeline import TradingEngine
from trading_system.execution.binance_executor import BinanceExecutor
from trading_system.execution.simulated_executor import SimulatedExecutor
from trading_system.observability.alerts import AlertDispatcher
from trading_system.security.audit import AuditLog
from trading_system.security.auth import TokenManager, generate_totp_secret, hash_password
from trading_system.security.crypto import SecretBox, generate_master_key, redact_secret


def _default_exchange_info() -> ExchangeInfoCache:
    """Seed standard Binance USD-M filters for BTC/ETH/SOL so PAPER mode works immediately before Testnet fetch."""
    cache = ExchangeInfoCache()
    cache.load_from_exchange_info(
        {
            "symbols": [
                {
                    "symbol": "BTCUSDT",
                    "contractType": "PERPETUAL",
                    "status": "TRADING",
                    "pricePrecision": 2,
                    "quantityPrecision": 3,
                    "filters": [
                        {"filterType": "PRICE_FILTER", "minPrice": "556.8", "maxPrice": "4529764", "tickSize": "0.1"},
                        {"filterType": "LOT_SIZE", "minQty": "0.001", "maxQty": "1000", "stepSize": "0.001"},
                        {"filterType": "MARKET_LOT_SIZE", "minQty": "0.001", "maxQty": "120", "stepSize": "0.001"},
                        {"filterType": "MIN_NOTIONAL", "notional": "100"},
                    ],
                },
                {
                    "symbol": "ETHUSDT",
                    "contractType": "PERPETUAL",
                    "status": "TRADING",
                    "pricePrecision": 2,
                    "quantityPrecision": 3,
                    "filters": [
                        {"filterType": "PRICE_FILTER", "minPrice": "39.86", "maxPrice": "306177", "tickSize": "0.01"},
                        {"filterType": "LOT_SIZE", "minQty": "0.001", "maxQty": "10000", "stepSize": "0.001"},
                        {"filterType": "MARKET_LOT_SIZE", "minQty": "0.001", "maxQty": "2000", "stepSize": "0.001"},
                        {"filterType": "MIN_NOTIONAL", "notional": "20"},
                    ],
                },
                {
                    "symbol": "SOLUSDT",
                    "contractType": "PERPETUAL",
                    "status": "TRADING",
                    "pricePrecision": 3,
                    "quantityPrecision": 1,
                    "filters": [
                        {"filterType": "PRICE_FILTER", "minPrice": "1.0", "maxPrice": "10000", "tickSize": "0.01"},
                        {"filterType": "LOT_SIZE", "minQty": "0.1", "maxQty": "100000", "stepSize": "0.1"},
                        {"filterType": "MARKET_LOT_SIZE", "minQty": "0.1", "maxQty": "5000", "stepSize": "0.1"},
                        {"filterType": "MIN_NOTIONAL", "notional": "5"},
                    ],
                },
            ]
        }
    )
    return cache


class InMemoryRateLimiter:
    """Sliding-window API rate limiter per client IP."""

    def __init__(self, max_requests: int = 120, window_seconds: float = 60.0) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, client_key: str) -> bool:
        now = time.time()
        q = self._hits[client_key]
        while q and (now - q[0]) > self.window_seconds:
            q.popleft()
        if len(q) >= self.max_requests:
            return False
        q.append(now)
        return True


class AppState:
    """Central dependency container supporting isolated PAPER, TESTNET, and LIVE (Real) executors."""

    def __init__(self, settings: Settings | None = None, http_client: httpx.AsyncClient | None = None) -> None:
        self.settings = settings or Settings()
        self.config_manager = ConfigManager(self.settings.to_runtime_config())
        self.audit_log = AuditLog()
        self.ws_hub = WebSocketHub(heartbeat_seconds=15.0)
        self.exchange_info = _default_exchange_info()
        self._http_client = http_client

        # Security / Auth
        master_key = self.settings.master_encryption_key or generate_master_key()
        self.secret_box = SecretBox(master_key)
        self.token_manager = TokenManager(
            secret_key=self.settings.jwt_secret_key,
            access_ttl_minutes=self.settings.jwt_access_ttl_minutes,
            refresh_ttl_days=self.settings.jwt_refresh_ttl_days,
        )
        self.admin_username = self.settings.admin_username
        self.admin_password_hash = self.settings.admin_password_hash or hash_password("ChangeMeStrongPass!2026")
        self.admin_totp_secret = self.settings.admin_totp_secret or generate_totp_secret()
        self.rate_limiter = InMemoryRateLimiter(max_requests=240, window_seconds=60.0)

        # Encrypted exchange key store (trading, readonly, testnet)
        self.encrypted_keys: dict[str, dict[str, str]] = {}
        self._seed_env_keys()

        # Isolated account states & executors per mode so Paper and Real (Live) never contaminate each other
        cfg = self.config_manager.current
        paper_eq = max(1000.0, cfg.intended_capital_usdt)
        self.mode_accounts: dict[TradingMode, AccountState] = {
            TradingMode.PAPER: AccountState(
                equity_usdt=paper_eq,
                available_balance_usdt=paper_eq,
                day_start_equity_usdt=paper_eq,
                peak_equity_usdt=paper_eq,
                mode=TradingMode.PAPER,
                execution_mode=cfg.execution_mode,
            ),
            TradingMode.TESTNET: AccountState(
                equity_usdt=paper_eq,
                available_balance_usdt=paper_eq,
                day_start_equity_usdt=paper_eq,
                peak_equity_usdt=paper_eq,
                mode=TradingMode.TESTNET,
                execution_mode=cfg.execution_mode,
            ),
            TradingMode.LIVE: AccountState(
                equity_usdt=cfg.intended_capital_usdt,
                available_balance_usdt=cfg.intended_capital_usdt,
                day_start_equity_usdt=cfg.intended_capital_usdt,
                peak_equity_usdt=cfg.intended_capital_usdt,
                mode=TradingMode.LIVE,
                execution_mode=cfg.execution_mode,
            ),
        }
        self.paper_executor = SimulatedExecutor(
            account=self.mode_accounts[TradingMode.PAPER],
            mode=TradingMode.PAPER,
        )
        self.mode_positions: dict[TradingMode, dict[str, Position]] = {
            TradingMode.PAPER: self.paper_executor.positions,
            TradingMode.TESTNET: {},
            TradingMode.LIVE: {},
        }
        self.active_binance_client: BinanceFuturesClient | None = None

        self.engine = TradingEngine(
            config_manager=self.config_manager,
            exchange_info=self.exchange_info,
            account=self.mode_accounts[TradingMode.PAPER],
            executor=self.paper_executor,
            alert_dispatcher=AlertDispatcher.from_settings(self.settings),
            audit_log=self.audit_log,
            broadcast_fn=self.ws_hub.broadcast,
        )

        # Configure News & Macro Feed Aggregator from Settings
        rss_list = [u.strip() for u in self.settings.news_rss_feeds.split(",") if u.strip()]
        news_agg = self.engine.meta_controller.news_agent.aggregator
        news_agg.rss_feeds = rss_list
        news_agg.cryptopanic_token = self.settings.cryptopanic_api_token

        # Async DB Persistence Repository (PostgreSQL in Docker, SQLite in dev)
        self.repo = PersistenceRepository(self.settings.database_url)

        # Autonomous 24/7 AI Trading Orchestrator (auto history bootstrap, auto ML train, continuous auto loop)
        self.autonomous = AutonomousTrader(self.engine)

        # APK release storage
        self.apk_dir = Path(self.settings.apk_storage_dir)
        self.apk_signing_cert_sha256 = self.settings.apk_signing_cert_sha256

    def _seed_env_keys(self) -> None:
        if self.settings.binance_testnet_api_key and self.settings.binance_testnet_api_secret:
            self.encrypted_keys["testnet"] = {
                "api_key_enc": self.secret_box.encrypt(self.settings.binance_testnet_api_key),
                "api_secret_enc": self.secret_box.encrypt(self.settings.binance_testnet_api_secret),
                "api_key_redacted": redact_secret(self.settings.binance_testnet_api_key),
            }
        if self.settings.binance_trading_api_key_enc and self.settings.binance_trading_api_secret_enc:
            self.encrypted_keys["trading"] = {
                "api_key_enc": self.settings.binance_trading_api_key_enc,
                "api_secret_enc": self.settings.binance_trading_api_secret_enc,
                "api_key_redacted": "<encrypted-env>",
            }

    def store_encrypted_key(self, role: str, api_key: str, api_secret: str, actor: str) -> dict[str, str]:
        if role not in ("trading", "readonly", "testnet"):
            raise ValueError("role must be trading, readonly, or testnet")
        self.encrypted_keys[role] = {
            "api_key_enc": self.secret_box.encrypt(api_key),
            "api_secret_enc": self.secret_box.encrypt(api_secret),
            "api_key_redacted": redact_secret(api_key),
        }
        self.audit_log.append(
            actor,
            "KEY_ROTATED",
            f"binance:{role}",
            {"api_key_redacted": redact_secret(api_key)},
        )
        return {"role": role, "api_key_redacted": redact_secret(api_key)}

    def _decrypt_key_pair(self, role: str) -> tuple[str, str]:
        rec = self.encrypted_keys.get(role)
        if not rec:
            raise ValueError(f"No Binance '{role}' API key configured. Rotate/upload key first.")
        return (
            self.secret_box.decrypt(rec["api_key_enc"]),
            self.secret_box.decrypt(rec["api_secret_enc"]),
        )

    async def switch_trading_mode(
        self,
        target_mode: TradingMode,
        *,
        verify_live_permissions: bool = True,
    ) -> dict[str, Any]:
        """Swap between PAPER (SimulatedExecutor), TESTNET (BinanceExecutor), and LIVE (BinanceExecutor).

        Refuses switching while positions are open in the current mode so positions are never orphaned.
        For LIVE, verifies Binance API key permissions (withdrawals OFF, IP whitelist ON, futures ON).
        """
        current_mode = self.engine.account.mode
        if target_mode == current_mode:
            return {"mode": target_mode.value, "executor": type(self.engine.executor).__name__}

        if len(self.engine.positions) > 0:
            raise ValueError(
                f"Cannot switch from {current_mode.value} to {target_mode.value} while "
                f"{len(self.engine.positions)} position(s) are open. Close/flatten first."
            )

        prev_exec_mode = self.engine.account.execution_mode

        if target_mode == TradingMode.PAPER:
            self.active_binance_client = None
            acct = self.mode_accounts[TradingMode.PAPER]
            acct.execution_mode = prev_exec_mode
            self.engine.account = acct
            self.engine.executor = self.paper_executor
            return {"mode": TradingMode.PAPER.value, "executor": "SimulatedExecutor"}

        role = "testnet" if target_mode == TradingMode.TESTNET else "trading"
        api_key, api_secret = self._decrypt_key_pair(role)
        base_url = (
            self.settings.binance_testnet_base_url
            if target_mode == TradingMode.TESTNET
            else self.settings.binance_live_base_url
        )

        client = BinanceFuturesClient(
            base_url=base_url,
            api_key=api_key,
            api_secret=api_secret,
            mode=target_mode,
            recv_window_ms=self.config_manager.current.recv_window_ms,
            exchange_info=self.exchange_info,
            http_client=self._http_client,
        )

        if target_mode == TradingMode.LIVE and verify_live_permissions:
            perms = await client.check_api_key_permissions()
            if not perms.get("safe_for_live"):
                await client.close()
                raise PermissionError(
                    f"Binance LIVE API key rejected: enableWithdrawals={perms.get('enableWithdrawals')}, "
                    f"ipRestrict={perms.get('ipRestrict')}, enableFutures={perms.get('enableFutures')}"
                )
            self.engine.golive_gate.update_evidence({"api_key_check_passed": True})

        self.active_binance_client = client
        acct = self.mode_accounts[target_mode]
        acct.execution_mode = prev_exec_mode
        self.engine.account = acct
        self.engine.executor = BinanceExecutor(
            client=client,
            config_manager=self.config_manager,
            positions=self.mode_positions[target_mode],
        )
        return {
            "mode": target_mode.value,
            "executor": "BinanceExecutor",
            "base_url": base_url,
        }

    def get_apk_manifest(self) -> dict[str, Any]:
        self.apk_dir.mkdir(parents=True, exist_ok=True)
        apks = sorted(self.apk_dir.glob("*.apk"))
        if not apks:
            return {
                "available": False,
                "version": "1.0.0",
                "filename": None,
                "sha256": None,
                "signing_cert_sha256": self.apk_signing_cert_sha256,
            }
        latest = apks[-1]
        h = hashlib.sha256(latest.read_bytes()).hexdigest()
        return {
            "available": True,
            "version": latest.stem.split("-")[-1] if "-" in latest.stem else "1.0.0",
            "filename": latest.name,
            "size_bytes": latest.stat().st_size,
            "sha256": h,
            "signing_cert_sha256": self.apk_signing_cert_sha256,
            "download_path": f"/api/v1/apk/download/{latest.name}",
        }
