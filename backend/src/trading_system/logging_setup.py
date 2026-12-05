"""Structured JSON logging with correlation IDs and automatic secret redaction."""

from __future__ import annotations

import logging
import sys
import uuid
from contextvars import ContextVar

import structlog

from trading_system.security.crypto import redact_dict

correlation_id_ctx: ContextVar[str] = ContextVar("correlation_id", default="")


def set_correlation_id(cid: str | None = None) -> str:
    val = cid or uuid.uuid4().hex[:16]
    correlation_id_ctx.set(val)
    return val


def _add_correlation_id(_logger, _method_name, event_dict: dict) -> dict:
    cid = correlation_id_ctx.get()
    if cid:
        event_dict["correlation_id"] = cid
    return event_dict


def _redact_processor(_logger, _method_name, event_dict: dict) -> dict:
    return redact_dict(event_dict)


def configure_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=getattr(logging, level.upper(), logging.INFO),
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.add_log_level,
            _add_correlation_id,
            _redact_processor,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, level.upper(), logging.INFO)
        ),
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str):
    return structlog.get_logger(name)
