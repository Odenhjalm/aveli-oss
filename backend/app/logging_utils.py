from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from datetime import date, datetime, time
from logging.config import dictConfig
from typing import Any, Dict

from .observability import get_event_buffer_handler
from .observability.log_buffer import redact_invitation_path_tokens, redact_invitation_path_values


class InvitationPathLogFilter(logging.Filter):
    """Redact before any uvicorn access handler, preserving AccessFormatter args."""

    def filter(self, record: logging.LogRecord) -> bool:
        # Uvicorn's AccessFormatter unpacks its five positional args. Clearing
        # args after getMessage() would break that formatter; retain the shape.
        record.msg = redact_invitation_path_values(record.msg)
        record.args = redact_invitation_path_values(record.args)
        return True


# Deeper than any structured extra the code writes; a cycle stops here.
_JSON_SAFE_MAX_DEPTH = 32


def _json_default(value: Any) -> Any:
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, (set, frozenset)):
        return redact_invitation_path_values(list(value))
    try:
        text = str(value)
    except Exception:
        return f"<unserializable {type(value).__name__}>"
    return redact_invitation_path_tokens(text)


def _json_safe(value: Any, depth: int = 0) -> Any:
    """The fallback when `default` is not enough: a non-string key or a cycle.

    Every string it returns is redacted: it also walks what the first pass
    leaves alone, a set or a mapping that is not a dict."""
    if isinstance(value, str):
        return redact_invitation_path_tokens(value)
    if value is None or isinstance(value, (int, float, bool)):
        return value
    if depth >= _JSON_SAFE_MAX_DEPTH:
        return _json_default(repr(value))
    if isinstance(value, Mapping):
        return {
            (key if isinstance(key, str) else str(_json_default(key))): _json_safe(
                item, depth + 1
            )
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_json_safe(item, depth + 1) for item in value]
    return _json_default(value)


class JSONFormatter(logging.Formatter):
    """
    Render log records as JSON strings, preserving structured extras.
    """

    def format(self, record: logging.LogRecord) -> str:  # pragma: no cover - formatting only
        data = {
            "level": record.levelname,
            "message": redact_invitation_path_tokens(record.getMessage()),
            "logger": record.name,
            "timestamp": self.formatTime(record, self.datefmt),
        }
        if record.exc_info:
            data["exc_info"] = redact_invitation_path_tokens(self.formatException(record.exc_info))

        extras = {
            key: value
            for key, value in record.__dict__.items()
            if key
            not in {
                "name",
                "msg",
                "args",
                "levelname",
                "levelno",
                "pathname",
                "filename",
                "module",
                "exc_info",
                "exc_text",
                "stack_info",
                "lineno",
                "funcName",
                "created",
                "msecs",
                "relativeCreated",
                "thread",
                "threadName",
                "processName",
                "process",
                "_aveli_safe_fields_only",
            }
        }
        if extras:
            try:
                data["context"] = redact_invitation_path_values(extras)
            except RecursionError:
                data["context"] = redact_invitation_path_values(_json_safe(extras))
        try:
            return json.dumps(data, ensure_ascii=False, default=_json_default)
        except (TypeError, ValueError, RecursionError):
            return json.dumps(_json_safe(data), ensure_ascii=False, default=_json_default)


def setup_logging() -> None:
    """
    Configure global logging to emit JSON lines with INFO level by default.
    Safe to call multiple times.
    """

    config: Dict[str, Any] = {
        "version": 1,
        "disable_existing_loggers": False,
        "filters": {
            "request_context": {
                "()": "app.logging_context.RequestContextFilter",
            }
        },
        "formatters": {
            "json": {
                "()": "app.logging_utils.JSONFormatter",
                "datefmt": "%Y-%m-%dT%H:%M:%S%z",
            }
        },
        "handlers": {
            "default": {
                "class": "logging.StreamHandler",
                "formatter": "json",
                "filters": ["request_context"],
                "level": "INFO",
            },
            "observability": {
                "()": "app.observability.log_buffer.get_event_buffer_handler",
                "filters": ["request_context"],
                "level": "INFO",
            },
        },
        "root": {
            "handlers": ["default", "observability"],
            "level": "INFO",
        },
    }
    get_event_buffer_handler()
    dictConfig(config)
    # A logger filter runs before every direct handler, also when uvicorn's
    # own access logger has propagate=False. No handler replacement is needed.
    access_logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(item, InvitationPathLogFilter) for item in access_logger.filters):
        access_logger.addFilter(InvitationPathLogFilter())
