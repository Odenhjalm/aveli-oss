from __future__ import annotations

import logging
from contextvars import ContextVar, Token
from typing import Any

import sentry_sdk

_log_context: ContextVar[dict[str, Any]] = ContextVar("log_context", default={})


class RequestContextFilter(logging.Filter):
    """Inject request metadata from ContextVars into every log record."""

    def filter(
        self, record: logging.LogRecord
    ) -> bool:  # pragma: no cover - formatting only
        if getattr(record, "_aveli_safe_fields_only", False):
            return True
        context = _log_context.get({})
        record.request_id = getattr(record, "request_id", None) or context.get(
            "request_id"
        )
        record.user_id = getattr(record, "user_id", None) or context.get("user_id")
        record.startup_trace_id = getattr(
            record, "startup_trace_id", None
        ) or context.get("startup_trace_id")
        record.startup_session_id = getattr(
            record, "startup_session_id", None
        ) or context.get("startup_session_id")
        record.boot_attempt_id = getattr(
            record, "boot_attempt_id", None
        ) or context.get("boot_attempt_id")
        return True


def push_request_context(
    request_id: str,
    *,
    startup_trace_id: str | None = None,
    startup_session_id: str | None = None,
    boot_attempt_id: str | None = None,
) -> Token:
    return _log_context.set(
        {
            "request_id": request_id,
            "user_id": None,
            "startup_trace_id": startup_trace_id,
            "startup_session_id": startup_session_id,
            "boot_attempt_id": boot_attempt_id,
        }
    )


def pop_request_context(token: Token) -> None:
    _log_context.reset(token)


def set_user_context(user_id: str | None) -> None:
    context = _log_context.get({})
    if context:
        context["user_id"] = user_id
    else:  # fallback when middleware is bypassed (tests)
        _log_context.set(
            {
                "request_id": None,
                "user_id": user_id,
                "startup_trace_id": None,
                "startup_session_id": None,
                "boot_attempt_id": None,
            }
        )
    sentry_sdk.set_user({"id": user_id} if user_id else None)


def get_request_context() -> dict[str, Any]:
    return dict(_log_context.get({}))


__all__ = [
    "RequestContextFilter",
    "push_request_context",
    "pop_request_context",
    "set_user_context",
    "get_request_context",
]
