from __future__ import annotations

import logging
from contextvars import ContextVar, Token
from time import perf_counter
from typing import Any

from starlette.requests import Request

from ..logging_context import get_request_context

ENDPOINT_METHOD = "GET"
ENDPOINT_PATH = "/teacher/operations"

_ACTIVE: ContextVar[bool] = ContextVar(
    "teacher_operations_observability_active",
    default=False,
)
_SAFE_LOG_RECORD_FLAG = "_aveli_safe_fields_only"

logger = logging.getLogger(__name__)


def is_teacher_operations_request(request: Request | None) -> bool:
    if request is None:
        return False
    return (
        request.method.upper() == ENDPOINT_METHOD
        and request.url.path == ENDPOINT_PATH
    )


def activate() -> Token:
    return _ACTIVE.set(True)


def deactivate(token: Token) -> None:
    _ACTIVE.reset(token)


def active() -> bool:
    return _ACTIVE.get(False)


def start_boundary(
    boundary_id: str,
    stage: str,
    *,
    request: Request | None = None,
    active_only: bool = False,
) -> float:
    started_at = perf_counter()
    emit(
        boundary_id,
        stage,
        "started",
        request=request,
        active_only=active_only,
    )
    return started_at


def complete_boundary(
    boundary_id: str,
    stage: str,
    result: str,
    *,
    started_at: float | None = None,
    failure_class: str | None = None,
    request: Request | None = None,
    active_only: bool = False,
) -> None:
    emit(
        boundary_id,
        stage,
        result,
        elapsed_ms=_elapsed_ms(started_at),
        failure_class=failure_class,
        request=request,
        active_only=active_only,
    )


def emit(
    boundary_id: str,
    stage: str,
    result: str,
    *,
    elapsed_ms: float | None = None,
    failure_class: str | None = None,
    request: Request | None = None,
    active_only: bool = False,
) -> None:
    if active_only and not active():
        return
    request_id = _request_id(request)
    payload: dict[str, Any] = {
        "request_id": request_id,
        "backend_request_id": request_id,
        "boundary_id": boundary_id,
        "stage": stage,
        "result": result,
        "elapsed_ms": elapsed_ms,
        "failure_class": failure_class,
        _SAFE_LOG_RECORD_FLAG: True,
    }
    try:
        logger.info("teacher_operations.%s", boundary_id, extra=payload)
    except Exception:  # pragma: no cover - observability must not affect behavior
        return


def failure_class(exc: BaseException) -> str:
    name = type(exc).__name__.strip() or "unknown"
    normalized = "".join(
        character.lower() if character.isalnum() else "_"
        for character in name
    ).strip("_")
    return normalized or "unknown"


def _request_id(request: Request | None) -> str | None:
    if request is not None:
        value = getattr(request.state, "request_id", None)
        if value:
            return str(value)
    context = get_request_context()
    value = context.get("request_id")
    return str(value) if value else None


def _elapsed_ms(started_at: float | None) -> float | None:
    if started_at is None:
        return None
    return round((perf_counter() - started_at) * 1000, 3)


__all__ = [
    "activate",
    "active",
    "complete_boundary",
    "deactivate",
    "emit",
    "failure_class",
    "is_teacher_operations_request",
    "logger",
    "start_boundary",
]
