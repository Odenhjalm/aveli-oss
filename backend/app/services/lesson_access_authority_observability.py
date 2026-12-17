from __future__ import annotations

import logging
from collections import defaultdict, deque
from threading import Lock
from typing import Any

from .. import metrics

logger = logging.getLogger(__name__)

_KNOWN_SURFACES = frozenset({"canonical_lesson_access", "lesson_view_surface"})
_KNOWN_RESULTS = frozenset({"match", "mismatch"})
_KNOWN_ERROR_REASONS = frozenset({"identity_read_failed"})
_MAX_MISMATCH_SNAPSHOTS = 25

_lock = Lock()
_totals: dict[str, int] = defaultdict(int)
_surface_totals: dict[tuple[str, str], int] = defaultdict(int)
_error_totals: dict[tuple[str, str], int] = defaultdict(int)
_mismatch_snapshots: deque[dict[str, Any]] = deque(maxlen=_MAX_MISMATCH_SNAPSHOTS)


def _surface_label(surface: str) -> str:
    normalized = str(surface or "").strip()
    return normalized if normalized in _KNOWN_SURFACES else "unknown"


def _result_label(result: str) -> str:
    normalized = str(result or "").strip()
    return normalized if normalized in _KNOWN_RESULTS else "unknown"


def _error_reason_label(reason: str) -> str:
    normalized = str(reason or "").strip()
    return normalized if normalized in _KNOWN_ERROR_REASONS else "unknown"


def _bool_label(value: object) -> str:
    return "true" if bool(value) else "false"


def _metric_inc(metric: Any, *label_values: str) -> None:
    try:
        if label_values:
            metric.labels(*label_values).inc()
        else:
            metric.inc()
    except Exception:
        return


def record_comparison(
    *,
    surface: str,
    user_id: str,
    course_id: str,
    lesson_id: str,
    ordinal_result: bool,
    identity_result: bool,
    request_id: str | None = None,
) -> None:
    surface_label = _surface_label(surface)
    ordinal_label = _bool_label(ordinal_result)
    identity_label = _bool_label(identity_result)
    result = "match" if bool(ordinal_result) == bool(identity_result) else "mismatch"
    result_label = _result_label(result)

    _metric_inc(
        metrics.lesson_access_authority_comparison_total,
        surface_label,
        result_label,
        ordinal_label,
        identity_label,
    )
    with _lock:
        _totals["total"] += 1
        _totals[result_label] += 1
        _surface_totals[(surface_label, result_label)] += 1
        if result_label == "mismatch":
            _mismatch_snapshots.append(
                {
                    "surface": surface_label,
                    "user_id": str(user_id),
                    "course_id": str(course_id),
                    "lesson_id": str(lesson_id),
                    "ordinal_result": bool(ordinal_result),
                    "identity_result": bool(identity_result),
                    "request_id": request_id,
                }
            )

    if result_label == "mismatch":
        logger.warning(
            "LESSON_ACCESS_AUTHORITY_MISMATCH",
            extra={
                "surface": surface_label,
                "user_id": str(user_id),
                "course_id": str(course_id),
                "lesson_id": str(lesson_id),
                "ordinal_result": bool(ordinal_result),
                "identity_result": bool(identity_result),
                "request_id": request_id,
            },
        )


def record_comparison_error(
    *,
    surface: str,
    reason: str,
) -> None:
    surface_label = _surface_label(surface)
    reason_label = _error_reason_label(reason)
    _metric_inc(
        metrics.lesson_access_authority_comparison_error_total,
        surface_label,
        reason_label,
    )
    with _lock:
        _error_totals[(surface_label, reason_label)] += 1


def get_snapshot() -> dict[str, Any]:
    with _lock:
        total = int(_totals.get("total", 0))
        mismatches = int(_totals.get("mismatch", 0))
        return {
            "total": total,
            "matches": int(_totals.get("match", 0)),
            "mismatches": mismatches,
            "mismatch_rate": (mismatches / total) if total else 0.0,
            "by_surface": {
                f"{surface}:{result}": count
                for (surface, result), count in _surface_totals.items()
            },
            "errors": {
                f"{surface}:{reason}": count
                for (surface, reason), count in _error_totals.items()
            },
            "recent_mismatches": list(_mismatch_snapshots),
        }


def reset_for_tests() -> None:
    with _lock:
        _totals.clear()
        _surface_totals.clear()
        _error_totals.clear()
        _mismatch_snapshots.clear()


__all__ = [
    "record_comparison",
    "record_comparison_error",
    "get_snapshot",
    "reset_for_tests",
]
