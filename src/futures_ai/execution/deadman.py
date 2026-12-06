"""Dead-man switch.

The heartbeat is the brain's pulse.  If the trading loop, the data feed, or the
process dies, nothing will place the exit orders that protect open risk.  The
dead-man switch closes that hole: after N missed heartbeats it flattens every
position and latches the kill switch.

Implemented as a plain asyncio task so it can be unit-tested with a fake clock
(no wall-clock sleeps in tests: pass ``now_fn``).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from ..config import EXEC
from ..schemas import now_ms

log = logging.getLogger(__name__)

FlattenFn = Callable[[str], Awaitable[list]]


class DeadManSwitch:
    def __init__(
        self,
        flatten: FlattenFn,
        on_dead: Callable[[str], None] | None = None,
        heartbeat_s: int = EXEC.deadman_heartbeat_s,
        miss_limit: int = EXEC.deadman_miss_limit,
        now_fn: Callable[[], int] = now_ms,
    ) -> None:
        self.flatten = flatten
        self.on_dead = on_dead
        self.heartbeat_s = heartbeat_s
        self.miss_limit = miss_limit
        self.now_fn = now_fn
        self.last_beat = now_fn()
        self.misses = 0
        self.fired = False
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    # ------------------------------------------------------------------ #
    def beat(self) -> None:
        self.last_beat = self.now_fn()
        self.misses = 0

    def age_ms(self) -> int:
        return self.now_fn() - self.last_beat

    def check(self) -> bool:
        """Returns True if the switch fired on this check."""
        age = self.age_ms()
        if age < self.heartbeat_s * 1000:
            self.misses = 0
            return False
        self.misses = age // (self.heartbeat_s * 1000)
        return self.misses >= self.miss_limit

    async def trigger(self, reason: str) -> list:
        self.fired = True
        log.critical("DEAD-MAN SWITCH FIRED: %s", reason)
        if self.on_dead:
            try:
                self.on_dead(reason)
            except Exception as exc:  # noqa: BLE001
                log.error("on_dead callback failed: %s", exc)
        try:
            return await self.flatten(reason)
        except Exception as exc:  # noqa: BLE001
            log.critical("dead-man flatten failed: %s", exc)
            return []

    async def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop.clear()
            self._task = asyncio.create_task(self._loop(), name="deadman")

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._task = None

    async def _loop(self) -> None:
        interval = max(1.0, self.heartbeat_s / 3)
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=interval)
                return
            except asyncio.TimeoutError:
                pass
            if self.fired:
                continue
            if self.check():
                await self.trigger(f"no heartbeat for {self.age_ms() // 1000}s")

    def status(self) -> dict:
        return {
            "last_beat_ms": self.last_beat,
            "age_ms": self.age_ms(),
            "misses": self.misses,
            "fired": self.fired,
            "heartbeat_s": self.heartbeat_s,
            "miss_limit": self.miss_limit,
        }
