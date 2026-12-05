"""Real-time WebSocket hub: snapshot on connect, delta/event push, 15s heartbeat, and auto-resync."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from fastapi import WebSocket


class WebSocketHub:
    """Broadcasts sequenced state snapshots, deltas, and events to authenticated APK clients."""

    def __init__(self, heartbeat_seconds: float = 15.0) -> None:
        self.heartbeat_seconds = heartbeat_seconds
        self._connections: set[WebSocket] = set()
        self._seq: int = 0
        self._lock = asyncio.Lock()

    async def connect(self, ws: WebSocket, snapshot_payload: dict[str, Any]) -> None:
        await ws.accept()
        async with self._lock:
            self._connections.add(ws)
            seq = self._seq
        await ws.send_json(
            {
                "type": "snapshot",
                "seq": seq,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "data": snapshot_payload,
            }
        )

    async def disconnect(self, ws: WebSocket) -> None:
        async with self._lock:
            self._connections.discard(ws)

    async def broadcast(self, event_type: str, payload: dict[str, Any]) -> None:
        async with self._lock:
            self._seq += 1
            seq = self._seq
            targets = list(self._connections)

        msg = {
            "type": event_type,
            "seq": seq,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": payload,
        }
        dead: list[WebSocket] = []
        for ws in targets:
            try:
                await ws.send_json(msg)
            except Exception:
                dead.append(ws)
        if dead:
            async with self._lock:
                for ws in dead:
                    self._connections.discard(ws)

    async def send_heartbeat(self, ws: WebSocket) -> None:
        await ws.send_json(
            {
                "type": "heartbeat",
                "seq": self._seq,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )

    @property
    def connection_count(self) -> int:
        return len(self._connections)
