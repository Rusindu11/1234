"""Application runtime state wiring Engine, Security, Auth/2FA, Rate Limiting, and APK Updater."""

from __future__ import annotations

import hashlib
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

from trading_system.api.ws import WebSocketHub
from trading_system.binance.filters import ExchangeInfoCache
from trading_system.config import ConfigManager, Settings
from trading_system.engine.pipeline import TradingEngine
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
    """Central dependency container for FastAPI."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or Settings()
        self.config_manager = ConfigManager(self.settings.to_runtime_config())
        self.audit_log = AuditLog()
        self.ws_hub = WebSocketHub(heartbeat_seconds=15.0)
        self.exchange_info = _default_exchange_info()
        self.engine = TradingEngine(
            config_manager=self.config_manager,
            exchange_info=self.exchange_info,
            audit_log=self.audit_log,
            broadcast_fn=self.ws_hub.broadcast,
        )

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

        # Encrypted exchange key store (trading, readonly)
        self.encrypted_keys: dict[str, dict[str, str]] = {}

        # APK release storage
        self.apk_dir = Path(self.settings.apk_storage_dir)
        self.apk_signing_cert_sha256 = self.settings.apk_signing_cert_sha256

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
