"""Structured JSON logging with per-request correlation IDs."""

from __future__ import annotations

import contextvars
import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any

request_id_ctx: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")
org_id_ctx: contextvars.ContextVar[str] = contextvars.ContextVar("org_id", default="-")


_SENSITIVE_KEYS: frozenset[str] = frozenset(
    {"authorization", "password", "token", "secret", "api_key", "cookie", "set_cookie"}
)


def sanitize_log_dict(data: dict[str, Any]) -> dict[str, Any]:
    """Return a shallow copy of a log metadata dict with sensitive keys redacted."""
    return {
        k: ("[REDACTED]" if k.lower() in _SENSITIVE_KEYS else v)
        for k, v in data.items()
    }


class JsonLogFormatter(logging.Formatter):
    """Formats log records as single-line JSON without leaking sensitive values."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": request_id_ctx.get(),
            "organization_id": org_id_ctx.get(),
        }
        extra_meta = getattr(record, "meta", None)
        if isinstance(extra_meta, dict):
            payload["meta"] = sanitize_log_dict(extra_meta)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Configure root logger for structured JSON output."""
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLogFormatter())
    root.handlers.clear()
    root.addHandler(handler)
