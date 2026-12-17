from __future__ import annotations

import logging

import pytest

from app.logging_context import (
    RequestContextFilter,
    pop_request_context,
    push_request_context,
)
from app.middleware.request_context import _safe_observability_header


def test_request_context_filter_injects_startup_trace_identity() -> None:
    token = push_request_context(
        "request-1",
        startup_trace_id="trace_test",
        startup_session_id="session_test",
        boot_attempt_id="attempt_test",
    )
    try:
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="hello",
            args=(),
            exc_info=None,
        )

        assert RequestContextFilter().filter(record) is True

        assert record.request_id == "request-1"
        assert record.startup_trace_id == "trace_test"
        assert record.startup_session_id == "session_test"
        assert record.boot_attempt_id == "attempt_test"
    finally:
        pop_request_context(token)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("trace_abc-123.456", "trace_abc-123.456"),
        (" trace_abc ", "trace_abc"),
        ("", None),
        ("bad header", None),
        ("bad/header", None),
        ("x" * 129, None),
    ],
)
def test_startup_trace_header_sanitizer(raw: str, expected: str | None) -> None:
    assert _safe_observability_header(raw) == expected
