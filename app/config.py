"""Central configuration for the AladdinAI demo platform."""
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
MODEL_DIR = BASE_DIR / "models"
LOG_DIR = BASE_DIR / "logs"
STATIC_DIR = BASE_DIR / "static"

for _d in (DATA_DIR, MODEL_DIR, LOG_DIR, STATIC_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# --- data engine ---
HISTORY_START = "2021-01-04"          # synthetic history begins here
BASE_SEED = 1337                      # deterministic market simulation

# --- automatic daily training ---
TRAIN_HOUR = 0                        # local time
TRAIN_MINUTE = 5                      # every day at 00:05 the model retrains
BOOTSTRAP_TRAIN_ON_START = True       # train immediately when no model exists

# --- portfolio / risk ---
INITIAL_CAPITAL = 10_000_000.0        # USD
RISK_LIMIT_10D = -0.08                # 10-day stress loss limit (-8%)
REBALANCE_INTERVAL_DAYS = 5           # AI portfolio rebalances every 5 trading days
DRIFT_THRESHOLD = 0.06                # extra rebalance trigger: 6% weight drift
TRADING_DAYS_PER_YEAR = 252
RISK_FREE_DAILY = 0.042 / TRADING_DAYS_PER_YEAR

# --- serving ---
DASHBOARD_CACHE_TTL = 10.0            # seconds
