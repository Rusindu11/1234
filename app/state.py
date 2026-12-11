"""Shared in-memory state + journal (the live feed shown in the UI)."""
from __future__ import annotations

import json
import threading
from collections import deque
from datetime import datetime

from . import config

_lock = threading.Lock()
_journal: deque = deque(maxlen=400)

STATE: dict = {
    "started_at": datetime.now().isoformat(timespec="seconds"),
    "is_training": False,
    "training_started_at": None,
    "current_step": "",
    "last_training": None,            # ISO timestamp
    "last_training_date": None,       # YYYY-MM-DD
    "last_training_summary": None,    # metrics dict of the latest run
    "next_training": None,            # ISO timestamp of next 00:05 run
    "model_version": 0,               # every training increments this
    "champion_version": None,         # version of the promoted model
    "champion_auc": None,
    "scheduler_alive": False,
    "data_asof": None,
    "data_rows": 0,
    "last_data_refresh": None,
    "portfolio": None,                # filled by portfolio module
}


def journal(scope: str, msg: str, level: str = "info") -> dict:
    entry = {
        "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "scope": scope,
        "level": level,
        "msg": msg,
    }
    with _lock:
        _journal.append(entry)
    try:
        with open(config.LOG_DIR / "journal.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass
    print(f"[{entry['ts']}] [{scope}] {msg}", flush=True)
    return entry


def journal_tail(n: int = 60) -> list[dict]:
    with _lock:
        return list(_journal)[-n:]
