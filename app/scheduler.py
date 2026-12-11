"""Background auto-scheduler: data refresh + daily training, forever, hands-off."""
from __future__ import annotations

import time
from datetime import datetime, timedelta

from . import config, data_engine
from .state import STATE, journal
from .trainer import run_training

RETRY_BACKOFF_S = 600  # after a failed run, wait 10 min before retrying


def next_run_time(now: datetime | None = None) -> datetime:
    now = now or datetime.now()
    nxt = now.replace(hour=config.TRAIN_HOUR, minute=config.TRAIN_MINUTE,
                      second=0, microsecond=0)
    if now >= nxt:
        nxt += timedelta(days=1)
    return nxt


def start_scheduler() -> None:
    STATE["scheduler_alive"] = True
    journal("scheduler", f"auto-scheduler online — daily training at "
                         f"{config.TRAIN_HOUR:02d}:{config.TRAIN_MINUTE:02d} · "
                         f"data refresh every new session")
    last_attempt = 0.0
    last_refresh_day = None

    while True:
        try:
            now = datetime.now()
            today = now.date().isoformat()

            # --- 1. auto data refresh on every new calendar day ---------------
            if last_refresh_day != today:
                data_engine.ensure_data()
                data_engine.invalidate_cache()
                last_refresh_day = today

            # --- 2. decide whether a training run is due ----------------------
            needs, reason = False, ""
            no_model = STATE["model_version"] == 0
            no_signals = not (STATE.get("portfolio") or {}).get("signals")
            if (no_model or no_signals) and config.BOOTSTRAP_TRAIN_ON_START \
                    and not STATE["is_training"]:
                needs, reason = True, "startup"          # bootstrap: first boot
            elif (STATE["last_training_date"] != today
                  and (now.hour * 60 + now.minute)
                  >= config.TRAIN_HOUR * 60 + config.TRAIN_MINUTE
                  and not STATE["is_training"]):
                needs, reason = True, "daily"            # the daily cadence

            if needs and (time.time() - last_attempt) > RETRY_BACKOFF_S:
                last_attempt = time.time()
                try:
                    run_training(reason)
                except Exception:                        # already journaled
                    pass

        except Exception as exc:                          # keep the loop alive
            journal("scheduler", f"scheduler error: {exc}", "error")
        time.sleep(15)
