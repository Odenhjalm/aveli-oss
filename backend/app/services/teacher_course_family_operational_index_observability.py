from __future__ import annotations

from dataclasses import dataclass
import logging
from time import perf_counter
from typing import Any, Mapping
from uuid import uuid4

from starlette.requests import Request

from ..logging_context import get_request_context


ENDPOINT_METHOD = "GET"
ENDPOINT_PATH = "/studio/course-family-operational-index"
_SAFE_LOG_RECORD_FLAG = "_aveli_safe_fields_only"
_SAFE_EVIDENCE_FIELDS = frozenset(
    {
        "status_code",
        "source_row_count",
        "expected_owned_family_count",
        "returned_item_count",
        "unique_identity_count",
        "state_a_count",
        "state_b_count",
        "state_c_count",
        "current_candidate_zero_count",
        "current_candidate_one_count",
        "current_candidate_multiple_count",
        "draft_current_count",
        "teacher_access_denial_count",
        "participant_hard_deny_count",
        "activation_unavailable_count",
        "local_conflict_count",
        "unsafe_conflict_count",
        "open_action_count",
        "activate_action_count",
        "no_action_count",
        "ordering_valid",
        "completeness_valid",
        "truncation_present",
        "continuation_present",
        "payload_size_bytes",
        "failure_boundary",
        "failure_code",
    }
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ProjectionAttempt:
    attempt_id: str
    started_at: float
    request_id: str | None


def is_operational_index_request(request: Request | None) -> bool:
    if request is None:
        return False
    return (
        request.method.upper() == ENDPOINT_METHOD
        and request.url.path == ENDPOINT_PATH
    )


def start_boundary(
    boundary_id: str,
    stage: str,
    *,
    request: Request | None = None,
) -> float:
    started_at = perf_counter()
    emit(
        boundary_id,
        stage,
        "started",
        request=request,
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
    fields: Mapping[str, Any] | None = None,
) -> None:
    emit(
        boundary_id,
        stage,
        result,
        elapsed_ms=_elapsed_ms(started_at),
        failure_class=failure_class,
        request=request,
        fields=fields,
    )


def start_projection() -> ProjectionAttempt:
    attempt = ProjectionAttempt(
        attempt_id=uuid4().hex,
        started_at=perf_counter(),
        request_id=_request_id(None),
    )
    emit(
        "projection_started",
        "backend_projection",
        "started",
        projection_attempt_id=attempt.attempt_id,
        request_id=attempt.request_id,
    )
    return attempt


def complete_projection(
    attempt: ProjectionAttempt,
    *,
    fields: Mapping[str, Any],
) -> None:
    emit(
        "projection_completed",
        "backend_projection",
        "completed",
        projection_attempt_id=attempt.attempt_id,
        request_id=attempt.request_id,
        elapsed_ms=_elapsed_ms(attempt.started_at),
        fields=fields,
    )


def fail_projection(
    attempt: ProjectionAttempt,
    *,
    failure_boundary: str,
    failure_code: str,
    fields: Mapping[str, Any] | None = None,
) -> None:
    failure_fields = dict(fields or {})
    failure_fields.update(
        {
            "failure_boundary": failure_boundary,
            "failure_code": failure_code,
        }
    )
    emit(
        "projection_failed",
        "backend_projection",
        "failed",
        projection_attempt_id=attempt.attempt_id,
        request_id=attempt.request_id,
        elapsed_ms=_elapsed_ms(attempt.started_at),
        failure_class=failure_code,
        fields=failure_fields,
    )


def emit(
    boundary_id: str,
    stage: str,
    result: str,
    *,
    elapsed_ms: float | None = None,
    failure_class: str | None = None,
    projection_attempt_id: str | None = None,
    request: Request | None = None,
    request_id: str | None = None,
    fields: Mapping[str, Any] | None = None,
) -> None:
    correlation_id = request_id if request_id is not None else _request_id(request)
    payload: dict[str, Any] = {
        "request_id": correlation_id,
        "backend_request_id": correlation_id,
        "projection_attempt_id": projection_attempt_id,
        "boundary_id": boundary_id,
        "stage": stage,
        "result": result,
        "elapsed_ms": elapsed_ms,
        "failure_class": failure_class,
        _SAFE_LOG_RECORD_FLAG: True,
    }
    if fields:
        payload.update(
            {
                key: value
                for key, value in fields.items()
                if key in _SAFE_EVIDENCE_FIELDS
            }
        )
    try:
        logger.info(
            "teacher_course_family_operational_index.%s",
            boundary_id,
            extra=payload,
        )
    except Exception:  # pragma: no cover - evidence must not change behavior
        return


def safe_exception_class(exc: BaseException) -> str:
    name = type(exc).__name__.strip() or "unknown"
    normalized = "".join(
        character.lower() if character.isalnum() else "_" for character in name
    ).strip("_")
    return normalized or "unknown"


def _request_id(request: Request | None) -> str | None:
    if request is not None:
        value = getattr(request.state, "request_id", None)
        if value:
            return str(value)
    value = get_request_context().get("request_id")
    return str(value) if value else None


def _elapsed_ms(started_at: float | None) -> float | None:
    if started_at is None:
        return None
    return round((perf_counter() - started_at) * 1000, 3)


__all__ = [
    "ENDPOINT_METHOD",
    "ENDPOINT_PATH",
    "ProjectionAttempt",
    "complete_boundary",
    "complete_projection",
    "emit",
    "fail_projection",
    "is_operational_index_request",
    "logger",
    "safe_exception_class",
    "start_boundary",
    "start_projection",
]
