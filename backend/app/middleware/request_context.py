from __future__ import annotations

import uuid
from time import perf_counter

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response
import sentry_sdk

from ..config import settings
from ..db import TEST_SESSION_HEADER, reset_test_session_id, set_test_session_id
from ..logging_context import pop_request_context, push_request_context
from ..services import home_entry_view_observability
from ..services import teacher_course_family_operational_index_observability
from ..services import teacher_operations_observability

STARTUP_TRACE_HEADER = "X-Aveli-Startup-Trace-ID"
STARTUP_SESSION_HEADER = "X-Aveli-Startup-Session-ID"
BOOT_ATTEMPT_HEADER = "X-Aveli-Boot-Attempt-ID"
BACKEND_DURATION_HEADER = "X-Aveli-Backend-Duration-Ms"
PAYLOAD_BYTES_HEADER = "X-Aveli-Payload-Bytes"


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Populate ContextVars with request metadata for structured logging."""

    async def dispatch(self, request: Request, call_next):
        started_at = perf_counter()
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        startup_trace_id = _safe_observability_header(
            request.headers.get(STARTUP_TRACE_HEADER)
        )
        startup_session_id = _safe_observability_header(
            request.headers.get(STARTUP_SESSION_HEADER)
        )
        boot_attempt_id = _safe_observability_header(
            request.headers.get(BOOT_ATTEMPT_HEADER)
        )
        token = push_request_context(
            request_id,
            startup_trace_id=startup_trace_id,
            startup_session_id=startup_session_id,
            boot_attempt_id=boot_attempt_id,
        )
        test_session_token = None
        request.state.request_id = request_id
        request.state.startup_trace_id = startup_trace_id
        request.state.startup_session_id = startup_session_id
        request.state.boot_attempt_id = boot_attempt_id
        is_home_entry_view_request = (
            request.method.upper() == "GET"
            and request.url.path == "/home/entry-view"
        )
        is_teacher_operations_request = (
            teacher_operations_observability.is_teacher_operations_request(request)
        )
        is_operational_index_request = (
            teacher_course_family_operational_index_observability
            .is_operational_index_request(request)
        )
        with sentry_sdk.configure_scope() as scope:  # pragma: no cover - tracing glue
            scope.set_tag("request_id", request_id)
            if startup_trace_id:
                scope.set_tag("startup_trace_id", startup_trace_id)
        if settings.enable_test_session_headers:
            test_session_token = set_test_session_id(
                request.headers.get(TEST_SESSION_HEADER)
            )
        try:
            if is_home_entry_view_request:
                home_entry_view_observability.emit("home.entry_view.request_received")
            if is_teacher_operations_request:
                teacher_operations_observability.emit(
                    "request_entered",
                    "request_entered",
                    "entered",
                    request=request,
                )
            if is_operational_index_request:
                teacher_course_family_operational_index_observability.emit(
                    "request_entered",
                    "request_entry",
                    "entered",
                    request=request,
                )
            response: Response = await call_next(request)
            if is_home_entry_view_request:
                home_entry_view_observability.emit(
                    "home.entry_view.response_sent",
                    duration_ms_value=(perf_counter() - started_at) * 1000,
                )
            if (
                is_teacher_operations_request
                and getattr(
                    request.state,
                    "teacher_operations_response_serialization_started",
                    False,
                )
            ):
                teacher_operations_observability.complete_boundary(
                    "response_serialization_completed",
                    "response_serialization",
                    "completed",
                    started_at=getattr(
                        request.state,
                        "teacher_operations_response_serialization_started_at",
                        None,
                    ),
                    request=request,
                )
            if (
                is_operational_index_request
                and getattr(
                    request.state,
                    "teacher_course_family_index_serialization_started",
                    False,
                )
            ):
                teacher_course_family_operational_index_observability.complete_boundary(
                    "response_serialization_completed",
                    "response_serialization",
                    "completed",
                    started_at=getattr(
                        request.state,
                        "teacher_course_family_index_serialization_started_at",
                        None,
                    ),
                    request=request,
                )
        except Exception as exc:
            if (
                is_teacher_operations_request
                and getattr(
                    request.state,
                    "teacher_operations_response_serialization_started",
                    False,
                )
            ):
                teacher_operations_observability.complete_boundary(
                    "response_serialization_completed",
                    "response_serialization",
                    "failed",
                    started_at=getattr(
                        request.state,
                        "teacher_operations_response_serialization_started_at",
                        None,
                    ),
                    failure_class=teacher_operations_observability.failure_class(exc),
                    request=request,
                )
            if (
                is_operational_index_request
                and getattr(
                    request.state,
                    "teacher_course_family_index_serialization_started",
                    False,
                )
            ):
                teacher_course_family_operational_index_observability.complete_boundary(
                    "response_serialization_completed",
                    "response_serialization",
                    "failed",
                    started_at=getattr(
                        request.state,
                        "teacher_course_family_index_serialization_started_at",
                        None,
                    ),
                    failure_class=(
                        teacher_course_family_operational_index_observability
                        .safe_exception_class(exc)
                    ),
                    request=request,
                )
            raise
        finally:
            if test_session_token is not None:
                reset_test_session_id(test_session_token)
            pop_request_context(token)
        response.headers.setdefault("X-Request-ID", request_id)
        response.headers.setdefault(
            BACKEND_DURATION_HEADER,
            f"{(perf_counter() - started_at) * 1000:.3f}",
        )
        if startup_trace_id:
            response.headers.setdefault(STARTUP_TRACE_HEADER, startup_trace_id)
        if is_teacher_operations_request:
            teacher_operations_observability.emit(
                "http_response_committed",
                "http_response",
                "committed",
                elapsed_ms=round((perf_counter() - started_at) * 1000, 3),
                request=request,
            )
        if is_operational_index_request:
            failure_class = None
            if response.status_code == 401:
                failure_class = "authentication_denied"
            elif response.status_code == 403:
                failure_class = "entry_or_teacher_authorization_denied"
            teacher_course_family_operational_index_observability.emit(
                "http_response_committed",
                "http_response",
                "committed" if response.status_code < 400 else "failed",
                elapsed_ms=round((perf_counter() - started_at) * 1000, 3),
                failure_class=failure_class,
                request=request,
                fields={"status_code": response.status_code},
            )
        return response


def _safe_observability_header(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    if not normalized or len(normalized) > 128:
        return None
    allowed = set(
        "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_."
    )
    if any(character not in allowed for character in normalized):
        return None
    return normalized
