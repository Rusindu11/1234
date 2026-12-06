"""Central configuration.

Every hard limit that protects capital lives here so that the risk manager can
import it without circular imports and so that the live/testnet gate can assert
on a single source of truth.

Nothing in this module performs network or filesystem side effects.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Literal

APP_NAME = "futures-ai"
APP_VERSION = "0.1.0"

Mode = Literal["paper", "testnet", "live"]
Symbol = str

# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #
ROOT_DIR = Path(os.environ.get("FUTURES_AI_HOME", Path.cwd()))
DATA_DIR = Path(os.environ.get("FUTURES_AI_DATA", ROOT_DIR / "runtime"))
MODEL_DIR = DATA_DIR / "models"
AUDIT_DIR = DATA_DIR / "audit"
LOG_DIR = DATA_DIR / "logs"


def ensure_dirs() -> None:
    for d in (DATA_DIR, MODEL_DIR, AUDIT_DIR, LOG_DIR):
        d.mkdir(parents=True, exist_ok=True)


# --------------------------------------------------------------------------- #
# Market / universe
# --------------------------------------------------------------------------- #
DEFAULT_SYMBOLS: tuple[Symbol, ...] = ("BTCUSDT", "ETHUSDT", "SOLUSDT")
BAR_INTERVALS: tuple[str, ...] = ("1m", "5m", "15m", "1h", "4h")
#: Decision timeframe.  15m is the smallest timeframe where a 0.5 %-risk,
#: taker-fee-paying strategy can clear its round-trip cost (see the cost filter
#: in the meta-controller); 5m/1m remain available for the scalping agent and
#: for microstructure context only.
PRIMARY_INTERVAL = "15m"
FAST_INTERVAL = "5m"
SLOW_INTERVAL = "1h"

# Bars are only considered "closed" once this grace period (seconds) has
# elapsed past the bar boundary.  Protects against exchange clock skew.
BAR_CLOSE_GRACE_S = 2.0


# --------------------------------------------------------------------------- #
# Hard risk limits (cannot be overridden by the meta-controller)
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class RiskLimits:
    """Immutable risk envelope.  Any proposed change requires a code review."""

    max_leverage: float = 3.0                      # "3x-5x leverage cap"
    absolute_max_leverage: float = 5.0             # hard ceiling, never exceeded
    risk_per_trade: float = 0.005                  # 0.5 % of equity at risk
    max_daily_loss: float = 0.02                   # 2 % daily loss => stop
    max_drawdown: float = 0.10                     # 10 % peak-to-trough => kill
    max_portfolio_heat: float = 0.02               # sum of open risk <= 2 %
    max_position_notional_pct: float = 0.60        # notional <= 60 % of equity * lev
    max_open_positions: int = 3
    max_symbol_exposure_pct: float = 0.35          # per-symbol notional share
    stop_loss_atr_mult: float = 1.6
    take_profit_r: float = 2.0                     # first target in R multiples
    trailing_atr_mult: float = 2.2
    min_stop_distance_pct: float = 0.0025          # avoid zero-width stops
    max_stop_distance_pct: float = 0.05
    liquidation_buffer_pct: float = 0.25           # stop must be inside liq buffer
    daily_loss_cooldown_s: int = 3600              # cool-off after daily stop
    kill_switch_flatten: bool = True
    consecutive_loss_limit: int = 5                # -> burst breaker


LIMITS = RiskLimits()


# --------------------------------------------------------------------------- #
# Meta-controller
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class MetaConfig:
    min_net_score: float = 0.22          # weighted consensus threshold
    strong_net_score: float = 0.45       # size-up threshold (still risk-capped)
    max_disagreement: float = 0.72       # 1 - normalised agreement
    #: consensus quality gates: a proposal needs enough *participating* weight
    min_effective_weight: float = 0.25
    min_voters: int = 2
    mtf_veto_enabled: bool = True
    mtf_veto_penalty: float = 0.35
    cost_multiplier: float = 2.0         # expected edge must beat 2x round-trip
    min_expected_edge_bps: float = 6.0
    news_blackout_before_s: int = 900    # 15 min before high-impact event
    news_blackout_after_s: int = 600     # 10 min after
    regime_blocked: tuple[str, ...] = ("chaos",)
    circuit_breaker_vol_z: float = 3.5   # abnormal vol z-score
    circuit_breaker_spread_bps: float = 35.0
    #: hard liquidity gate: no new entries when the quoted spread exceeds this
    max_spread_bps: float = 12.0
    circuit_breaker_cooldown_s: int = 180
    stale_quote_ms: int = 5000
    # base agent weights; the anomaly detector is a pure veto, not a voter
    weights: dict[str, float] = field(
        default_factory=lambda: {
            "trend": 0.22,
            "ml_quant": 0.26,
            "scalping": 0.12,
            "mean_reversion": 0.14,
            "news_sentiment": 0.10,
            "regime_classifier": 0.16,
            "anomaly_detector": 0.0,
        }
    )


META = MetaConfig()


# --------------------------------------------------------------------------- #
# Execution / exchange
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class ExecutionConfig:
    exchange: str = "binance"
    market: str = "usdm"
    base_url_live: str = "https://fapi.binance.com"
    base_url_testnet: str = "https://testnet.binancefuture.com"
    ws_url_live: str = "wss://fstream.binance.com"
    ws_url_testnet: str = "wss://stream.binancefuture.com"
    recv_window_ms: int = 5000
    maker_fee_bps: float = 2.0            # taker 4 bps / maker 2 bps (VIP0-ish)
    taker_fee_bps: float = 4.5
    slippage_bps: float = 1.5
    funding_interval_h: int = 8
    order_type_entry: str = "MARKET"       # entries are taker, exits algo
    algo_sl_tp_working_type: str = "MARK_PRICE"
    reconcile_interval_s: int = 20
    deadman_heartbeat_s: int = 45
    deadman_miss_limit: int = 3
    client_order_prefix: str = "FAI"


EXEC = ExecutionConfig()


# --------------------------------------------------------------------------- #
# Runtime settings (env-driven)
# --------------------------------------------------------------------------- #
def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    mode: Mode = field(default_factory=lambda: os.environ.get("FAI_MODE", "paper"))  # type: ignore[assignment]
    symbols: tuple[Symbol, ...] = DEFAULT_SYMBOLS
    primary_interval: str = PRIMARY_INTERVAL
    api_username: str = field(default_factory=lambda: os.environ.get("FAI_USERNAME", "operator"))
    api_password_hash: str = field(
        default_factory=lambda: os.environ.get("FAI_PASSWORD_HASH", "")
    )
    jwt_secret: str = field(default_factory=lambda: os.environ.get("FAI_JWT_SECRET", ""))
    jwt_ttl_min: int = 60
    require_2fa: bool = field(default_factory=lambda: _env_bool("FAI_REQUIRE_2FA", True))
    totp_secret: str = field(default_factory=lambda: os.environ.get("FAI_TOTP_SECRET", ""))
    binance_key: str = field(default_factory=lambda: os.environ.get("BINANCE_API_KEY", ""))
    binance_secret: str = field(
        default_factory=lambda: os.environ.get("BINANCE_API_SECRET", "")
    )
    allow_live: bool = field(default_factory=lambda: _env_bool("FAI_ALLOW_LIVE", False))
    db_url: str = field(default_factory=lambda: os.environ.get("FAI_DB_URL", ""))
    news_feeds: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            f.strip()
            for f in os.environ.get(
                "FAI_NEWS_FEEDS",
                "https://www.coindesk.com/arc/outboundfeeds/rss/,"
                "https://cointelegraph.com/rss,"
                "https://decrypt.co/feed",
            ).split(",")
            if f.strip()
        )
    )
    cors_origins: tuple[str, ...] = ("*",)

    @property
    def is_live(self) -> bool:
        return self.mode == "live"

    @property
    def base_url(self) -> str:
        return EXEC.base_url_live if self.mode == "live" else EXEC.base_url_testnet

    @property
    def ws_url(self) -> str:
        return EXEC.ws_url_live if self.mode == "live" else EXEC.ws_url_testnet


_SETTINGS: Settings | None = None


def get_settings() -> Settings:
    global _SETTINGS
    if _SETTINGS is None:
        _SETTINGS = Settings()
        if _SETTINGS.mode not in ("paper", "testnet", "live"):
            raise ValueError(f"invalid FAI_MODE {_SETTINGS.mode!r}")
    return _SETTINGS


def override_settings(settings: Settings) -> None:
    """Test helper: inject settings."""
    global _SETTINGS
    _SETTINGS = settings


def money(x: float | Decimal) -> Decimal:
    """Quantise exchange prices/quantities to a sane tick."""
    return Decimal(str(x)).quantize(Decimal("0.00000001"))
