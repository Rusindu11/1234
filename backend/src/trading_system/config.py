"""System configuration with Section 0 conservative defaults, hard safety caps, and audited history."""

from __future__ import annotations

import copy
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from trading_system.domain.enums import ExecutionMode, Language, PositionMode, TradingMode

# Hard safety caps that neither AI nor runtime config can bypass
HARD_MAX_LEVERAGE = 5
HARD_MAX_RISK_PER_TRADE_PCT = 1.0
HARD_MAX_LIVE_DAILY_LOSS_PCT = 2.0
HARD_MAX_RECV_WINDOW_MS = 5000
HARD_MAX_CLOCK_DRIFT_MS = 500
HARD_MAX_MARGIN_RATIO = 0.60


class RiskAndTradingConfig(BaseModel):
    """Editable runtime configuration (all changes audited and rollback-capable)."""

    intended_capital_usdt: float = Field(
        default=100.0,
        gt=0.0,
        description="Conservative default because <<AMOUNT>> was unspecified; never guessed upward.",
    )
    symbol_allowlist: list[str] = Field(default_factory=lambda: ["BTCUSDT", "ETHUSDT", "SOLUSDT"])
    leverage_cap: int = Field(default=3, ge=1, le=HARD_MAX_LEVERAGE)
    risk_per_trade_pct: float = Field(default=0.5, gt=0.0, le=HARD_MAX_RISK_PER_TRADE_PCT)
    daily_loss_limit_pct: float = Field(default=2.0, gt=0.0, le=5.0)
    max_drawdown_pct: float = Field(default=10.0, gt=0.0, le=25.0)
    execution_mode: ExecutionMode = ExecutionMode.MANUAL_APPROVAL
    approval_timeout_seconds: int = Field(default=60, ge=10, le=300)
    default_language: Language = Language.EN
    position_mode: PositionMode = PositionMode.ONE_WAY
    max_open_positions: int = Field(default=3, ge=1, le=10)
    max_net_exposure_pct: float = Field(default=150.0, gt=0.0, le=300.0)
    correlation_cluster_cap_pct: float = Field(default=100.0, gt=0.0, le=200.0)
    atr_stop_multiplier: float = Field(default=2.0, ge=0.5, le=5.0)
    atr_trail_multiplier: float = Field(default=1.5, ge=0.5, le=5.0)
    cost_edge_multiplier: float = Field(default=2.0, ge=1.5, le=10.0)
    p95_slippage_disable_bps: float = Field(default=15.0, ge=5.0, le=100.0)
    margin_ratio_block_threshold: float = Field(default=HARD_MAX_MARGIN_RATIO, gt=0.1, le=HARD_MAX_MARGIN_RATIO)
    recv_window_ms: int = Field(default=5000, ge=500, le=HARD_MAX_RECV_WINDOW_MS)

    @field_validator("symbol_allowlist")
    @classmethod
    def validate_symbols(cls, v: list[str]) -> list[str]:
        cleaned = [s.strip().upper() for s in v if s.strip()]
        if not cleaned:
            raise ValueError("symbol_allowlist must contain at least one symbol")
        return list(dict.fromkeys(cleaned))


class ConfigRevision(BaseModel):
    version: int
    changed_at: datetime
    changed_by: str
    reason: str
    config: RiskAndTradingConfig
    is_major_change: bool = False


class ConfigManager:
    """Manages versioned editable configuration with rollback and major-change detection."""

    MAJOR_FIELDS = {
        "intended_capital_usdt",
        "leverage_cap",
        "risk_per_trade_pct",
        "daily_loss_limit_pct",
        "max_drawdown_pct",
        "symbol_allowlist",
        "atr_stop_multiplier",
        "cost_edge_multiplier",
    }

    def __init__(self, initial: RiskAndTradingConfig | None = None) -> None:
        cfg = initial or RiskAndTradingConfig()
        self._history: list[ConfigRevision] = [
            ConfigRevision(
                version=1,
                changed_at=datetime.now(timezone.utc),
                changed_by="system",
                reason="Initial conservative defaults",
                config=cfg,
                is_major_change=False,
            )
        ]

    @property
    def current(self) -> RiskAndTradingConfig:
        return copy.deepcopy(self._history[-1].config)

    @property
    def version(self) -> int:
        return self._history[-1].version

    @property
    def history(self) -> list[ConfigRevision]:
        return list(self._history)

    def update(
        self,
        updates: dict[str, Any],
        *,
        changed_by: str,
        reason: str,
        trading_mode: TradingMode = TradingMode.PAPER,
    ) -> ConfigRevision:
        current_data = self._history[-1].config.model_dump()
        merged = {**current_data, **updates}
        new_cfg = RiskAndTradingConfig(**merged)

        if trading_mode == TradingMode.LIVE and new_cfg.daily_loss_limit_pct > HARD_MAX_LIVE_DAILY_LOSS_PCT:
            raise ValueError(
                f"In LIVE mode, daily_loss_limit_pct cannot exceed {HARD_MAX_LIVE_DAILY_LOSS_PCT}%"
            )

        changed_fields = {k for k, v in updates.items() if current_data.get(k) != v}
        is_major = bool(changed_fields & self.MAJOR_FIELDS)

        rev = ConfigRevision(
            version=self.version + 1,
            changed_at=datetime.now(timezone.utc),
            changed_by=changed_by,
            reason=reason,
            config=new_cfg,
            is_major_change=is_major,
        )
        self._history.append(rev)
        return rev

    def rollback(self, target_version: int, *, changed_by: str, reason: str = "Rollback") -> ConfigRevision:
        target = next((r for r in self._history if r.version == target_version), None)
        if target is None:
            raise ValueError(f"Config version {target_version} not found")
        rev = ConfigRevision(
            version=self.version + 1,
            changed_at=datetime.now(timezone.utc),
            changed_by=changed_by,
            reason=f"{reason} (to v{target_version})",
            config=copy.deepcopy(target.config),
            is_major_change=True,
        )
        self._history.append(rev)
        return rev


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    trading_mode: TradingMode = TradingMode.PAPER
    execution_mode: ExecutionMode = ExecutionMode.MANUAL_APPROVAL
    intended_capital_usdt: float = 100.0
    symbol_allowlist: str = "BTCUSDT,ETHUSDT,SOLUSDT"
    leverage_cap: int = 3
    risk_per_trade_pct: float = 0.5
    daily_loss_limit_pct: float = 2.0
    max_drawdown_pct: float = 10.0
    approval_timeout_seconds: int = 60
    default_language: Language = Language.EN
    position_mode: PositionMode = PositionMode.ONE_WAY

    database_url: str = "sqlite+aiosqlite:///./trading_dev.db"
    redis_url: str = "redis://localhost:6379/0"

    master_encryption_key: str = ""
    jwt_secret_key: str = "dev-only-change-in-production-min-32-bytes!!"
    jwt_access_ttl_minutes: int = 15
    jwt_refresh_ttl_days: int = 7
    admin_username: str = "operator"
    admin_password_hash: str = ""
    admin_totp_secret: str = ""
    require_https: bool = False
    allowed_origins: str = "https://localhost"

    binance_testnet_base_url: str = "https://testnet.binancefuture.com"
    binance_testnet_ws_url: str = "wss://stream.binancefuture.com"
    binance_testnet_api_key: str = ""
    binance_testnet_api_secret: str = ""

    binance_live_base_url: str = "https://fapi.binance.com"
    binance_live_ws_url: str = "wss://fstream.binance.com"
    binance_trading_api_key_enc: str = ""
    binance_trading_api_secret_enc: str = ""
    binance_readonly_api_key_enc: str = ""
    binance_readonly_api_secret_enc: str = ""

    deadman_enabled: bool = False
    deadman_heartbeat_url: str = ""
    deadman_auth_token: str = ""
    deadman_heartbeat_interval_sec: int = 30
    deadman_max_misses: int = 3

    fcm_server_key: str = ""
    fcm_device_tokens: str = ""
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    discord_webhook_url: str = ""

    apk_storage_dir: str = "./apk_releases"
    apk_signing_cert_sha256: str = ""

    news_poll_enabled: bool = False
    news_poll_interval_seconds: int = 120
    news_rss_feeds: str = "https://www.coindesk.com/arc/outboundfeeds/rss/,https://cointelegraph.com/rss"
    cryptopanic_api_token: str = ""

    def to_runtime_config(self) -> RiskAndTradingConfig:
        symbols = [s.strip().upper() for s in self.symbol_allowlist.split(",") if s.strip()]
        return RiskAndTradingConfig(
            intended_capital_usdt=self.intended_capital_usdt,
            symbol_allowlist=symbols,
            leverage_cap=min(self.leverage_cap, HARD_MAX_LEVERAGE),
            risk_per_trade_pct=min(self.risk_per_trade_pct, HARD_MAX_RISK_PER_TRADE_PCT),
            daily_loss_limit_pct=self.daily_loss_limit_pct,
            max_drawdown_pct=self.max_drawdown_pct,
            execution_mode=self.execution_mode,
            approval_timeout_seconds=self.approval_timeout_seconds,
            default_language=self.default_language,
            position_mode=self.position_mode,
        )
