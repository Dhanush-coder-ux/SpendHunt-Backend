"""Structured JSON logging with request/correlation IDs and sensitive data redaction."""

import contextvars
import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Any

from opentelemetry import trace

from app.core.constants import SENSITIVE_LOG_KEYS

request_id_ctx: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "request_id", default=None
)
correlation_id_ctx: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "correlation_id", default=None
)
user_id_ctx: contextvars.ContextVar[str | None] = contextvars.ContextVar("user_id", default=None)

_BEARER_PATTERN = re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE)
_STANDARD_RECORD_ATTRS = frozenset(logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys())


def redact_sensitive_data(value: Any) -> Any:
    """Recursively mask sensitive keys and authorization tokens before logging."""
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for k, v in value.items():
            key_lower = str(k).lower()
            if key_lower in SENSITIVE_LOG_KEYS or any(
                token in key_lower for token in ("password", "secret", "token", "cvv", "api_key")
            ):
                sanitized[str(k)] = "[REDACTED]"
            else:
                sanitized[str(k)] = redact_sensitive_data(v)
        return sanitized
    if isinstance(value, list | tuple):
        return [redact_sensitive_data(item) for item in value]
    if isinstance(value, str):
        return _BEARER_PATTERN.sub(r"\1[REDACTED]", value)
    return value


class StructuredJSONFormatter(logging.Formatter):
    """Formats log records as single-line structured JSON with tracing context."""

    def format(self, record: logging.LogRecord) -> str:
        log_payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_sensitive_data(record.getMessage()),
            "request_id": request_id_ctx.get(),
            "correlation_id": correlation_id_ctx.get(),
            "user_id": user_id_ctx.get(),
        }

        span = trace.get_current_span()
        span_context = span.get_span_context() if span else None
        if span_context and span_context.is_valid:
            log_payload["trace_id"] = format(span_context.trace_id, "032x")
            log_payload["span_id"] = format(span_context.span_id, "016x")

        extra_fields: dict[str, Any] = {}
        for key, val in record.__dict__.items():
            if key not in _STANDARD_RECORD_ATTRS and key != "taskName":
                extra_fields[key] = val

        if extra_fields:
            log_payload["extra"] = redact_sensitive_data(extra_fields)

        if record.exc_info:
            log_payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(log_payload, default=str)


def configure_logging(*, level: str = "INFO", json_logs: bool = True) -> None:
    """Configure root and framework loggers cleanly."""
    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, level.upper(), logging.INFO))

    handler = logging.StreamHandler(sys.stdout)
    if json_logs:
        handler.setFormatter(StructuredJSONFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))

    root_logger.handlers.clear()
    root_logger.addHandler(handler)

    for noisy_logger in ("uvicorn.access", "sqlalchemy.engine"):
        logging.getLogger(noisy_logger).propagate = True


def get_logger(name: str) -> logging.Logger:
    """Return module logger instance."""
    return logging.getLogger(name)
