"""Structured operational logging with request correlation and persistent file output."""

from __future__ import annotations

import json
import logging
import sys
from contextvars import ContextVar, Token
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from app.config import Settings

_request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")

OPERATIONAL_FIELDS = (
    "event",
    "method",
    "path",
    "status_code",
    "duration_ms",
    "client_ip",
    "event_id",
    "service_name",
    "event_type",
    "event_status",
    "db_path",
    "log_file",
    "total_requests",
    "uptime_seconds",
    "error",
)


def set_request_id(request_id: str) -> Token[str]:
    """Bind a correlation request ID to the current execution context."""
    return _request_id_ctx.set(request_id)


def reset_request_id(token: Token[str]) -> None:
    """Restore the previous correlation request ID token."""
    _request_id_ctx.reset(token)


def get_request_id() -> str:
    """Return the active correlation request ID for this execution context."""
    return _request_id_ctx.get()


class StructuredJsonFormatter(logging.Formatter):
    """Formats log records as single-line structured JSON for container & CI inspection."""

    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self._service = settings.app_name
        self._version = settings.app_version
        self._environment = settings.app_env

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "service": self._service,
            "version": self._version,
            "environment": self._environment,
            "request_id": get_request_id(),
            "message": record.getMessage(),
        }

        for field in OPERATIONAL_FIELDS:
            if hasattr(record, field):
                payload[field] = getattr(record, field)

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(payload, default=str)


def _build_formatter(settings: Settings) -> logging.Formatter:
    if settings.log_format == "text":
        return logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s - %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%SZ",
        )
    return StructuredJsonFormatter(settings)


def configure_logging(
    settings: Settings, *, enable_file: bool = True
) -> tuple[logging.Logger, bool]:
    """Configure root & operational loggers with stdout and optional rotating file handlers.

    Returns a tuple of (operational_logger, file_logging_enabled).
    """
    formatter = _build_formatter(settings)
    level = getattr(logging, settings.log_level.upper(), logging.INFO)

    app_logger = logging.getLogger("app")
    app_logger.setLevel(level)
    app_logger.propagate = False

    for handler in list(app_logger.handlers):
        app_logger.removeHandler(handler)
        handler.close()

    stdout_handler = logging.StreamHandler(sys.stdout)
    stdout_handler.setLevel(level)
    stdout_handler.setFormatter(formatter)
    app_logger.addHandler(stdout_handler)

    file_enabled = False
    if enable_file and settings.log_file:
        try:
            log_path = Path(settings.log_file)
            log_path.parent.mkdir(parents=True, exist_ok=True)
            file_handler = RotatingFileHandler(
                log_path,
                maxBytes=settings.log_max_bytes,
                backupCount=settings.log_backup_count,
                encoding="utf-8",
            )
            file_handler.setLevel(level)
            file_handler.setFormatter(formatter)
            app_logger.addHandler(file_handler)
            file_enabled = True
        except OSError as exc:
            app_logger.warning(
                "Unable to initialize file logging handler; continuing with stdout only",
                extra={
                    "event": "log_file_init_failed",
                    "log_file": settings.log_file,
                    "error": str(exc),
                },
            )

    return app_logger, file_enabled
