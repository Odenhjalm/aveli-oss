from __future__ import annotations

import inspect
import logging

import pytest

from app import metrics
from app.services import lesson_access_authority_observability as observability


USER_ID = "11111111-1111-1111-1111-111111111111"
COURSE_ID = "22222222-2222-2222-2222-222222222222"
LESSON_ID = "33333333-3333-3333-3333-333333333333"


class _MetricRecorder:
    def __init__(self, label_values: tuple[str, ...] = ()) -> None:
        self.label_values = label_values
        self.increments: list[tuple[tuple[str, ...], int]] = []

    def labels(self, *label_values: str):
        child = _MetricRecorder(tuple(label_values))
        child.increments = self.increments
        return child

    def inc(self, amount: int = 1):
        self.increments.append((self.label_values, amount))
        return self


@pytest.fixture(autouse=True)
def _reset_observability_state():
    observability.reset_for_tests()
    yield
    observability.reset_for_tests()


def test_lesson_access_authority_match_is_counted(monkeypatch):
    recorder = _MetricRecorder()
    monkeypatch.setattr(
        observability.metrics,
        "lesson_access_authority_comparison_total",
        recorder,
    )

    observability.record_comparison(
        surface="canonical_lesson_access",
        user_id=USER_ID,
        course_id=COURSE_ID,
        lesson_id=LESSON_ID,
        ordinal_result=True,
        identity_result=True,
    )

    assert recorder.increments == [
        (("canonical_lesson_access", "match", "true", "true"), 1)
    ]
    assert observability.get_snapshot()["matches"] == 1
    assert observability.get_snapshot()["mismatches"] == 0


def test_lesson_access_authority_mismatch_is_counted_and_logged(
    monkeypatch,
    caplog,
):
    recorder = _MetricRecorder()
    monkeypatch.setattr(
        observability.metrics,
        "lesson_access_authority_comparison_total",
        recorder,
    )
    caplog.set_level(logging.WARNING, logger=observability.logger.name)

    observability.record_comparison(
        surface="lesson_view_surface",
        user_id=USER_ID,
        course_id=COURSE_ID,
        lesson_id=LESSON_ID,
        ordinal_result=True,
        identity_result=False,
        request_id="request-123",
    )

    assert recorder.increments == [
        (("lesson_view_surface", "mismatch", "true", "false"), 1)
    ]
    snapshot = observability.get_snapshot()
    assert snapshot["mismatches"] == 1
    assert snapshot["mismatch_rate"] == 1.0
    assert snapshot["recent_mismatches"] == [
        {
            "surface": "lesson_view_surface",
            "user_id": USER_ID,
            "course_id": COURSE_ID,
            "lesson_id": LESSON_ID,
            "ordinal_result": True,
            "identity_result": False,
            "request_id": "request-123",
        }
    ]
    record = next(
        item
        for item in caplog.records
        if item.message == "LESSON_ACCESS_AUTHORITY_MISMATCH"
    )
    assert record.user_id == USER_ID
    assert record.course_id == COURSE_ID
    assert record.lesson_id == LESSON_ID
    assert record.request_id == "request-123"


def test_lesson_access_authority_comparison_errors_are_counted(monkeypatch):
    recorder = _MetricRecorder()
    monkeypatch.setattr(
        observability.metrics,
        "lesson_access_authority_comparison_error_total",
        recorder,
    )

    observability.record_comparison_error(
        surface="canonical_lesson_access",
        reason="identity_read_failed",
    )

    assert recorder.increments == [
        (("canonical_lesson_access", "identity_read_failed"), 1)
    ]
    assert observability.get_snapshot()["errors"] == {
        "canonical_lesson_access:identity_read_failed": 1
    }


def test_lesson_access_authority_metrics_are_low_cardinality():
    source = inspect.getsource(metrics)
    comparison_source = source[
        source.index("lesson_access_authority_comparison_total") :
    ]

    assert '["surface", "result", "ordinal_result", "identity_result"]' in source
    assert '["surface", "reason"]' in source
    for forbidden_label in (
        '"user_id"',
        '"course_id"',
        '"lesson_id"',
        '"request_id"',
    ):
        assert forbidden_label not in comparison_source
