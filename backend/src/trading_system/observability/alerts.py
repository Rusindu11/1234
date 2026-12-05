"""Deduplicated alert dispatcher for INFO / WARN / CRITICAL notifications via FCM, Telegram, and Discord."""

from __future__ import annotations

import time
import uuid
from typing import Any

import httpx

from trading_system.domain.enums import AlertSeverity
from trading_system.domain.models import AlertEvent
from trading_system.logging_setup import get_logger

logger = get_logger(__name__)


class AlertDispatcher:
    """Deduplicates alerts by key within a cooldown window and dispatches to FCM / Telegram / Discord."""

    def __init__(
        self,
        *,
        dedupe_window_sec: float = 60.0,
        fcm_server_key: str = "",
        fcm_tokens: list[str] | None = None,
        telegram_bot_token: str = "",
        telegram_chat_id: str = "",
        discord_webhook_url: str = "",
    ) -> None:
        self.dedupe_window_sec = dedupe_window_sec
        self.fcm_server_key = fcm_server_key
        self.fcm_tokens = fcm_tokens or []
        self.telegram_bot_token = telegram_bot_token
        self.telegram_chat_id = telegram_chat_id
        self.discord_webhook_url = discord_webhook_url
        self._last_sent: dict[str, float] = {}
        self.history: list[AlertEvent] = []

    @classmethod
    def from_settings(cls, settings: Any) -> AlertDispatcher:
        """Build an AlertDispatcher wired to Telegram, Discord, and FCM from runtime Settings."""
        raw_tokens = getattr(settings, "fcm_device_tokens", "") or ""
        fcm_tokens = [t.strip() for t in raw_tokens.split(",") if t.strip()]
        return cls(
            fcm_server_key=getattr(settings, "fcm_server_key", "") or "",
            fcm_tokens=fcm_tokens,
            telegram_bot_token=getattr(settings, "telegram_bot_token", "") or "",
            telegram_chat_id=getattr(settings, "telegram_chat_id", "") or "",
            discord_webhook_url=getattr(settings, "discord_webhook_url", "") or "",
        )

    async def send(
        self,
        severity: AlertSeverity,
        title: str,
        message: str,
        *,
        dedupe_key: str | None = None,
        metadata: dict[str, Any] | None = None,
        now_epoch: float | None = None,
    ) -> AlertEvent | None:
        key = dedupe_key or f"{severity.value}:{title}"
        now = now_epoch if now_epoch is not None else time.time()

        # CRITICAL alerts use a shorter 10s dedupe window so repeated emergencies still surface
        window = 10.0 if severity == AlertSeverity.CRITICAL else self.dedupe_window_sec
        last = self._last_sent.get(key)
        if last is not None and (now - last) < window:
            return None

        self._last_sent[key] = now
        event = AlertEvent(
            alert_id=f"alt_{uuid.uuid4().hex[:12]}",
            severity=severity,
            title=title,
            message=message,
            dedupe_key=key,
            metadata=metadata or {},
        )
        self.history.append(event)
        logger.info("alert_dispatched", severity=severity.value, title=title, dedupe_key=key)

        # Best-effort external webhook delivery (non-blocking if unconfigured)
        await self._deliver_external(event)
        return event

    async def _deliver_external(self, event: AlertEvent) -> None:
        text = f"[{event.severity.value}] {event.title}: {event.message}"
        async with httpx.AsyncClient(timeout=5.0) as client:
            if self.telegram_bot_token and self.telegram_chat_id:
                try:
                    await client.post(
                        f"https://api.telegram.org/bot{self.telegram_bot_token}/sendMessage",
                        json={"chat_id": self.telegram_chat_id, "text": text},
                    )
                except Exception as exc:
                    logger.warning("telegram_alert_failed", error=str(exc))

            if self.discord_webhook_url:
                try:
                    await client.post(self.discord_webhook_url, json={"content": text})
                except Exception as exc:
                    logger.warning("discord_alert_failed", error=str(exc))

            if self.fcm_server_key and self.fcm_tokens:
                try:
                    await client.post(
                        "https://fcm.googleapis.com/fcm/send",
                        headers={"Authorization": f"key={self.fcm_server_key}"},
                        json={
                            "registration_ids": self.fcm_tokens,
                            "priority": "high",
                            "notification": {"title": f"[{event.severity.value}] {event.title}", "body": event.message},
                            "data": {"alert_id": event.alert_id, "severity": event.severity.value},
                        },
                    )
                except Exception as exc:
                    logger.warning("fcm_alert_failed", error=str(exc))
