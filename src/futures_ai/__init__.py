"""Autonomous USD-M futures trading system.

The package is organised as a strict pipeline:

    data  -> features -> agents -> meta -> risk -> execution -> audit

Each stage is *pure* with respect to the exchange: only ``execution`` holds a
client that can place orders, and only ``risk`` can authorise them.
"""

from __future__ import annotations

from .config import APP_NAME, APP_VERSION

__all__ = ["APP_NAME", "APP_VERSION"]
