"""Structured JSON logging with correlation ID propagation and secret redaction."""

from __future__ import annotations

import logging
import re
import sys
from contextvars import ContextVar
from typing import Any

import structlog

_correlation_id_ctx: ContextVar[str] = ContextVar("correlation_id", default="")
_tenant_id_ctx: ContextVar[str] = ContextVar("tenant_id", default="")
_user_id_ctx: ContextVar[str] = ContextVar("user_id", default="")

SENSITIVE_KEYS = {
    "password",
    "password_hash",
    "secret",
    "token",
    "access_token",
    "refresh_token",
    "api_key",
    "authorization",
    "credentials",
    "private_key",
}

SECRET_VALUE_PATTERN = re.compile(
    r"(sk-[A-Za-z0-9]{16,}|Bearer\s+[A-Za-z0-9._-]+|eyJ[A-Za-z0-9_-]+\.eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)"
)


def set_log_context(
    *,
    correlation_id: str | None = None,
    tenant_id: str | None = None,
    user_id: str | None = None,
) -> None:
    if correlation_id is not None:
        _correlation_id_ctx.set(correlation_id)
    if tenant_id is not None:
        _tenant_id_ctx.set(tenant_id)
    if user_id is not None:
        _user_id_ctx.set(user_id)


def get_correlation_id() -> str:
    return _correlation_id_ctx.get()


def _redact_value(value: Any) -> Any:
    if isinstance(value, str):
        return SECRET_VALUE_PATTERN.sub("[REDACTED]", value)
    if isinstance(value, dict):
        return {
            k: ("[REDACTED]" if k.lower() in SENSITIVE_KEYS else _redact_value(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    return value


def _add_context_and_redact(
    _logger: Any, _method_name: str, event_dict: dict[str, Any]
) -> dict[str, Any]:
    event_dict.setdefault("correlation_id", _correlation_id_ctx.get() or None)
    event_dict.setdefault("tenant_id", _tenant_id_ctx.get() or None)
    event_dict.setdefault("user_id", _user_id_ctx.get() or None)
    event_dict.setdefault("service", "multiagentflow-backend")
    return _redact_value(event_dict)


def configure_logging(log_level: str = "INFO", log_format: str = "json") -> None:
    """Configure structlog and stdlib logging."""
    level = getattr(logging, log_level.upper(), logging.INFO)
    logging.basicConfig(format="%(message)s", stream=sys.stdout, level=level)

    renderer: Any = (
        structlog.processors.JSONRenderer()
        if log_format == "json"
        else structlog.dev.ConsoleRenderer()
    )

    structlog.configure(
        processors=[
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.add_log_level,
            _add_context_and_redact,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str = "app") -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)
